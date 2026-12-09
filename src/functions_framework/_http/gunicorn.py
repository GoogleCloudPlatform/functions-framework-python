# Copyright 2024 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import multiprocessing
import os
import signal
import threading
import time

import gunicorn.app.base
import gunicorn.sock

from gunicorn.workers.gthread import ThreadWorker

from ..request_timeout import ThreadingTimeout

# global for use in our custom gthread worker; the gunicorn arbiter spawns these
# and it's not possible to inject (and self.timeout means something different to
# async workers!)
# set/managed in gunicorn application init for test-friendliness
TIMEOUT_SECONDS = None


def _disable_control_socket(cfg):
    """Disable Gunicorn's control socket thread when supported (Gunicorn >= 25.1)."""
    if "control_socket_disable" in cfg.settings:
        cfg.set("control_socket_disable", True)


def _spawn_worker_process(
    ff_config,
    host,
    port,
    debug,
    options,
    raw_sockets,
    heartbeat,
):
    """Entrypoint for spawned Gunicorn worker processes."""
    target, source, signature_type = ff_config
    from functions_framework import create_app

    app = create_app(target, source, signature_type)
    gunicorn_app = GunicornApplication(app, host, port, debug, **options)
    log = gunicorn_app.cfg.logger_class(gunicorn_app.cfg)
    fds = [s.detach() for s in raw_sockets]
    listeners = gunicorn.sock.create_sockets(gunicorn_app.cfg, log, fds=fds)
    gunicorn_app._run_single_worker(listeners=listeners, heartbeat=heartbeat)


class GunicornApplication(gunicorn.app.base.BaseApplication):
    def __init__(self, app, host, port, debug, **options):
        threads = int(os.environ.get("THREADS", (os.cpu_count() or 1) * 4))

        global TIMEOUT_SECONDS
        TIMEOUT_SECONDS = int(os.environ.get("CLOUD_RUN_TIMEOUT_SECONDS", 0))

        self.options = {
            "bind": "%s:%s" % (host, port),
            "workers": int(os.environ.get("WORKERS", 1)),
            "threads": threads,
            "loglevel": os.environ.get("GUNICORN_LOG_LEVEL", "error"),
            "limit_request_line": 0,
        }

        if (
            TIMEOUT_SECONDS > 0
            and threads > 1
            and (os.environ.get("THREADED_TIMEOUT_ENABLED", "False").lower() == "true")
        ):  # pragma: no cover
            self.options["worker_class"] = (
                "functions_framework._http.gunicorn.GThreadWorkerWithTimeoutSupport"
            )
        else:
            self.options["timeout"] = TIMEOUT_SECONDS

        self.options.update(options)
        self.app = app
        self.host = host
        self.port = port
        self.debug = debug
        self._user_options = dict(options)

        super().__init__()

    def load_config(self):
        _disable_control_socket(self.cfg)
        for key, value in self.options.items():
            self.cfg.set(key, value)

    def load(self):
        return self.app

    def _run_single_worker(self, listeners=None, heartbeat=None):
        """Run a single Gunicorn worker in-process without calling os.fork()."""
        log = self.cfg.logger_class(self.cfg)
        owns_listeners = listeners is None
        if owns_listeners:
            listeners = gunicorn.sock.create_sockets(self.cfg, log)

        if heartbeat is not None:
            orig_pre_request = self.cfg.pre_request

            def _pre_request(worker, req):
                heartbeat.value = time.monotonic()
                orig_pre_request(worker, req)

            self.cfg.set("pre_request", _pre_request)

        worker = self.cfg.worker_class(
            1,
            os.getppid(),
            listeners,
            self,
            self.cfg.timeout / 2.0,
            self.cfg,
            log,
        )
        worker.pid = os.getpid()
        worker.is_parent_alive = lambda: True

        if heartbeat is not None:
            orig_notify = worker.notify

            def _notify():
                heartbeat.value = time.monotonic()
                orig_notify()

            worker.notify = _notify

        try:
            worker.init_process()
        finally:
            try:
                signal.set_wakeup_fd(-1)
            except (ValueError, OSError):
                pass
            worker.tmp.close()
            for fd in getattr(worker, "PIPE", ()):
                try:
                    os.close(fd)
                except OSError:
                    pass
            if owns_listeners:
                for s in listeners:
                    s.close()

    def _run_spawn_workers(self, ff_config, sync_timeout):
        """Supervise worker processes created with multiprocessing 'spawn'."""
        multiprocessing.allow_connection_pickling()
        ctx = multiprocessing.get_context("spawn")
        log = self.cfg.logger_class(self.cfg)
        listeners = gunicorn.sock.create_sockets(self.cfg, log)
        raw_sockets = [s.sock for s in listeners]

        shutting_down = False

        def _handle_shutdown(_signum, _frame):
            nonlocal shutting_down
            shutting_down = True

        prev_handlers = {}
        if threading.current_thread() is threading.main_thread():
            prev_handlers[signal.SIGTERM] = signal.signal(
                signal.SIGTERM, _handle_shutdown
            )
            prev_handlers[signal.SIGINT] = signal.signal(
                signal.SIGINT, _handle_shutdown
            )

        def _start_worker():
            heartbeat = ctx.Value("d", time.monotonic()) if sync_timeout else None
            proc = ctx.Process(
                target=_spawn_worker_process,
                args=(
                    ff_config,
                    self.host,
                    self.port,
                    self.debug,
                    self._user_options,
                    raw_sockets,
                    heartbeat,
                ),
            )
            proc.start()
            return proc, heartbeat

        workers = [_start_worker() for _ in range(self.cfg.workers)]
        try:
            while not shutting_down:
                for idx, (proc, heartbeat) in enumerate(workers):
                    if not proc.is_alive():
                        proc.join()
                        if not shutting_down:
                            workers[idx] = _start_worker()
                    elif (
                        sync_timeout
                        and (time.monotonic() - heartbeat.value) > self.cfg.timeout
                    ):
                        os.kill(proc.pid, signal.SIGABRT)
                        proc.join(timeout=max(self.cfg.graceful_timeout, 1))
                        if proc.is_alive():
                            proc.kill()
                            proc.join()
                        if not shutting_down:
                            workers[idx] = _start_worker()
                if not shutting_down:
                    time.sleep(0.1)
        finally:
            shutting_down = True
            for proc, _ in workers:
                if proc.is_alive():
                    proc.terminate()
            for proc, _ in workers:
                proc.join()
            for s in listeners:
                s.close()
            for sig, handler in prev_handlers.items():
                signal.signal(sig, handler)

    def run(self):
        sync_timeout = self.cfg.threads == 1 and self.cfg.timeout > 0
        if self.cfg.workers == 1 and not sync_timeout:
            self._run_single_worker()
            return

        ff_config = getattr(self.app, "_ff_config", None)
        if ff_config is not None:
            self._run_spawn_workers(ff_config, sync_timeout)
        else:
            super().run()


class GThreadWorkerWithTimeoutSupport(ThreadWorker):  # pragma: no cover
    def handle_request(self, req, conn):
        with ThreadingTimeout(TIMEOUT_SECONDS):
            super(GThreadWorkerWithTimeoutSupport, self).handle_request(req, conn)


class UvicornApplication(gunicorn.app.base.BaseApplication):
    """Gunicorn application for ASGI apps using Uvicorn workers."""

    def __init__(self, app, host, port, debug, **options):
        self.options = {
            "bind": "%s:%s" % (host, port),
            "workers": int(os.environ.get("WORKERS", 1)),
            "worker_class": "uvicorn_worker.UvicornWorker",
            "timeout": int(os.environ.get("CLOUD_RUN_TIMEOUT_SECONDS", 0)),
            "loglevel": os.environ.get("GUNICORN_LOG_LEVEL", "error"),
            "limit_request_line": 0,
        }
        self.options.update(options)
        self.app = app
        self.host = host
        self.port = port
        self.debug = debug

        super().__init__()

    def load_config(self):
        _disable_control_socket(self.cfg)
        for key, value in self.options.items():
            self.cfg.set(key, value)

    def load(self):
        return self.app

    def run(self):
        try:
            import uvicorn
        except ImportError:
            super().run()
            return

        log_level = str(self.cfg.loglevel).lower()
        if self.cfg.workers == 1:
            uvicorn.run(
                self.app,
                host=self.host,
                port=int(self.port),
                log_level=log_level,
            )
            return

        ff_config = getattr(self.app, "_ff_config", None)
        if ff_config is not None:
            target, source, signature_type = ff_config
            prev_env = {
                key: os.environ.get(key)
                for key in (
                    "FUNCTION_TARGET",
                    "FUNCTION_SOURCE",
                    "FUNCTION_SIGNATURE_TYPE",
                )
            }
            os.environ["FUNCTION_TARGET"] = str(target)
            os.environ["FUNCTION_SOURCE"] = str(source)
            os.environ["FUNCTION_SIGNATURE_TYPE"] = str(signature_type)
            try:
                uvicorn.run(
                    "functions_framework.aio:app",
                    host=self.host,
                    port=int(self.port),
                    workers=self.cfg.workers,
                    log_level=log_level,
                )
            finally:
                for key, val in prev_env.items():
                    if val is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = val
            return

        super().run()
