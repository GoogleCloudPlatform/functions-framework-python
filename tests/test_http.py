# Copyright 2020 Google LLC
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

import os
import platform
import sys

import flask
import pretend
import pytest

import functions_framework._http


@pytest.mark.parametrize("debug", [True, False])
def test_create_server(monkeypatch, debug):
    server_stub = pretend.stub()
    httpserver = pretend.call_recorder(lambda *a, **kw: server_stub)
    monkeypatch.setattr(functions_framework._http, "HTTPServer", httpserver)
    wsgi_app = pretend.stub()
    options = {"a": pretend.stub(), "b": pretend.stub()}

    functions_framework._http.create_server(wsgi_app, debug, **options)

    assert httpserver.calls == [pretend.call(wsgi_app, debug, **options)]


@pytest.mark.parametrize(
    "debug, gunicorn_missing, expected",
    [
        (True, False, "flask"),
        (False, False, "flask" if platform.system() == "Windows" else "gunicorn"),
        (True, True, "flask"),
        (False, True, "flask"),
    ],
)
def test_httpserver(monkeypatch, debug, gunicorn_missing, expected):
    app = flask.Flask("test")
    http_server = pretend.stub(run=pretend.call_recorder(lambda: None))
    server_classes = {
        "flask": pretend.call_recorder(lambda *a, **kw: http_server),
        "gunicorn": pretend.call_recorder(lambda *a, **kw: http_server),
    }
    options = {"a": pretend.stub(), "b": pretend.stub()}

    monkeypatch.setattr(
        functions_framework._http, "FlaskApplication", server_classes["flask"]
    )
    if gunicorn_missing or platform.system() == "Windows":
        monkeypatch.setitem(sys.modules, "functions_framework._http.gunicorn", None)
    else:
        from functions_framework._http import gunicorn

        monkeypatch.setattr(gunicorn, "GunicornApplication", server_classes["gunicorn"])

    wrapper = functions_framework._http.HTTPServer(app, debug, **options)

    assert wrapper.app == app
    assert wrapper.server_class == server_classes[expected]
    assert wrapper.options == options

    host = pretend.stub()
    port = pretend.stub()

    wrapper.run(host, port)

    assert wrapper.server_class.calls == [
        pretend.call(app, host, port, debug, **options)
    ]
    assert http_server.run.calls == [pretend.call()]


@pytest.mark.skipif("platform.system() == 'Windows'")
@pytest.mark.parametrize("debug", [True, False])
def test_gunicorn_application(debug):
    app = pretend.stub()
    host = "1.2.3.4"
    port = "1234"
    options = {}

    import functions_framework._http.gunicorn

    gunicorn_app = functions_framework._http.gunicorn.GunicornApplication(
        app, host, port, debug, **options
    )

    assert gunicorn_app.app == app
    assert gunicorn_app.options == {
        "bind": "%s:%s" % (host, port),
        "workers": 1,
        "threads": os.cpu_count() * 4,
        "timeout": 0,
        "loglevel": "error",
        "limit_request_line": 0,
    }

    assert gunicorn_app.cfg.bind == ["1.2.3.4:1234"]
    assert gunicorn_app.cfg.workers == 1
    assert gunicorn_app.cfg.threads == os.cpu_count() * 4
    assert gunicorn_app.cfg.timeout == 0
    assert gunicorn_app.load() == app


@pytest.mark.parametrize("debug", [True, False])
def test_flask_application(debug):
    app = pretend.stub(run=pretend.call_recorder(lambda *a, **kw: None))
    host = pretend.stub()
    port = pretend.stub()
    options = {"a": pretend.stub(), "b": pretend.stub()}

    flask_app = functions_framework._http.flask.FlaskApplication(
        app, host, port, debug, **options
    )

    assert flask_app.app == app
    assert flask_app.host == host
    assert flask_app.port == port
    assert flask_app.debug == debug
    assert flask_app.options == options

    flask_app.run()

    assert app.run.calls == [
        pretend.call(host, port, debug=debug, a=options["a"], b=options["b"]),
    ]


@pytest.mark.parametrize(
    "debug, uvicorn_missing, expected",
    [
        (True, False, "starlette"),
        (False, False, "uvicorn" if platform.system() != "Windows" else "starlette"),
        (True, True, "starlette"),
        (False, True, "starlette"),
    ],
)
def test_httpserver_asgi(monkeypatch, debug, uvicorn_missing, expected):
    app = pretend.stub()
    http_server = pretend.stub(run=pretend.call_recorder(lambda: None))
    server_classes = {
        "starlette": pretend.call_recorder(lambda *a, **kw: http_server),
        "uvicorn": pretend.call_recorder(lambda *a, **kw: http_server),
    }
    options = {"a": pretend.stub(), "b": pretend.stub()}

    from functions_framework._http import asgi

    monkeypatch.setattr(asgi, "StarletteApplication", server_classes["starlette"])

    if uvicorn_missing or platform.system() == "Windows":
        monkeypatch.setitem(sys.modules, "functions_framework._http.gunicorn", None)
    else:
        from functions_framework._http import gunicorn

        monkeypatch.setattr(gunicorn, "UvicornApplication", server_classes["uvicorn"])

    wrapper = functions_framework._http.HTTPServer(app, debug, **options)

    assert wrapper.app == app
    assert wrapper.server_class == server_classes[expected]
    assert wrapper.options == options

    host = pretend.stub()
    port = pretend.stub()

    wrapper.run(host, port)

    assert wrapper.server_class.calls == [
        pretend.call(app, host, port, debug, **options)
    ]
    assert http_server.run.calls == [pretend.call()]


@pytest.mark.skipif("platform.system() == 'Windows'")
def test_uvicorn_application():
    app = pretend.stub()
    host = "1.2.3.4"
    port = "1234"
    options = {}

    import functions_framework._http.gunicorn

    uvicorn_app = functions_framework._http.gunicorn.UvicornApplication(
        app, host, port, debug=False, **options
    )

    assert uvicorn_app.app == app
    assert uvicorn_app.options == {
        "bind": "%s:%s" % (host, port),
        "workers": 1,
        "timeout": 0,
        "loglevel": "error",
        "limit_request_line": 0,
        "worker_class": "uvicorn_worker.UvicornWorker",
    }

    assert uvicorn_app.cfg.bind == ["1.2.3.4:1234"]
    assert uvicorn_app.cfg.workers == 1
    assert uvicorn_app.cfg.timeout == 0
    assert uvicorn_app.load() == app


@pytest.mark.parametrize("debug", [True, False])
def test_starlette_application(monkeypatch, debug):
    uvicorn_run = pretend.call_recorder(lambda *a, **kw: None)
    uvicorn_stub = pretend.stub(run=uvicorn_run)
    monkeypatch.setitem(sys.modules, "uvicorn", uvicorn_stub)

    # Clear and re-import to get fresh module with mocked uvicorn
    if "functions_framework._http.asgi" in sys.modules:
        del sys.modules["functions_framework._http.asgi"]

    from functions_framework._http.asgi import StarletteApplication

    app = pretend.stub()
    host = "1.2.3.4"
    port = "5678"
    options = {"custom": "value"}

    starlette_app = StarletteApplication(app, host, port, debug, **options)

    assert starlette_app.app == app
    assert starlette_app.host == host
    assert starlette_app.port == port
    assert starlette_app.debug == debug
    assert starlette_app.options == {
        "log_level": "debug" if debug else "error",
        "custom": "value",
    }

    starlette_app.run()

    assert uvicorn_run.calls == [
        pretend.call(
            app,
            host=host,
            port=int(port),
            log_level="debug" if debug else "error",
            custom="value",
        )
    ]


@pytest.mark.skipif("platform.system() == 'Windows'")
def test_disable_control_socket():
    from functions_framework._http import gunicorn as ff_gunicorn

    cfg_with_ctl = pretend.stub(
        settings={"control_socket_disable": True},
        set=pretend.call_recorder(lambda k, v: None),
    )
    ff_gunicorn._disable_control_socket(cfg_with_ctl)
    assert cfg_with_ctl.set.calls == [pretend.call("control_socket_disable", True)]

    cfg_without_ctl = pretend.stub(
        settings={},
        set=pretend.call_recorder(lambda k, v: None),
    )
    ff_gunicorn._disable_control_socket(cfg_without_ctl)
    assert cfg_without_ctl.set.calls == []


@pytest.mark.skipif("platform.system() == 'Windows'")
def test_gunicorn_application_run_single_worker(monkeypatch):
    from functions_framework._http import gunicorn as ff_gunicorn

    app = pretend.stub()
    gunicorn_app = ff_gunicorn.GunicornApplication(app, "127.0.0.1", "8080", False)

    calls = []
    monkeypatch.setattr(
        gunicorn_app, "_run_single_worker", lambda: calls.append("single")
    )
    monkeypatch.setattr(
        ff_gunicorn.gunicorn.app.base.BaseApplication,
        "run",
        lambda self: calls.append("base"),
    )

    gunicorn_app.run()
    assert calls == ["single"]


@pytest.mark.skipif("platform.system() == 'Windows'")
def test_gunicorn_application_run_multi_worker_or_fallback(monkeypatch):
    from functions_framework._http import gunicorn as ff_gunicorn

    calls = []
    monkeypatch.setattr(
        ff_gunicorn.gunicorn.app.base.BaseApplication,
        "run",
        lambda self: calls.append("base"),
    )

    # Multi-worker with _ff_config uses spawn supervisor
    app_with_cfg = pretend.stub(_ff_config=("fn", "main.py", "http"))
    gunicorn_app = ff_gunicorn.GunicornApplication(
        app_with_cfg, "127.0.0.1", "8080", False, workers=2
    )
    monkeypatch.setattr(
        gunicorn_app,
        "_run_spawn_workers",
        lambda cfg, sync_timeout: calls.append(("spawn", cfg, sync_timeout)),
    )
    gunicorn_app.run()
    assert calls == [("spawn", ("fn", "main.py", "http"), False)]

    # Sync worker with timeout also uses spawn supervisor when _ff_config is present
    calls.clear()
    sync_app = ff_gunicorn.GunicornApplication(
        app_with_cfg, "127.0.0.1", "8080", False, workers=1, threads=1, timeout=5
    )
    monkeypatch.setattr(
        sync_app,
        "_run_spawn_workers",
        lambda cfg, sync_timeout: calls.append(("spawn", cfg, sync_timeout)),
    )
    sync_app.run()
    assert calls == [("spawn", ("fn", "main.py", "http"), True)]

    # Without _ff_config falls back to BaseApplication.run()
    calls.clear()
    app_without_cfg = pretend.stub()
    fallback_app = ff_gunicorn.GunicornApplication(
        app_without_cfg, "127.0.0.1", "8080", False, workers=2
    )
    fallback_app.run()
    assert calls == ["base"]


@pytest.mark.skipif("platform.system() == 'Windows'")
@pytest.mark.parametrize("with_heartbeat", [False, True])
def test_gunicorn_run_single_worker_execution(monkeypatch, with_heartbeat):
    import signal

    from functions_framework._http import gunicorn as ff_gunicorn

    app = pretend.stub()
    gunicorn_app = ff_gunicorn.GunicornApplication(app, "127.0.0.1", "8080", False)

    notify_calls = []
    init_calls = []
    close_calls = []
    listener = pretend.stub(close=lambda: close_calls.append("listener"))
    monkeypatch.setattr(
        ff_gunicorn.gunicorn.sock,
        "create_sockets",
        lambda cfg, log: [listener],
    )

    r_fd, w_fd = os.pipe()
    os.close(w_fd)  # trigger OSError when closing already-closed fd

    class FakeWorker:
        def __new__(cls, *_args, **_kwargs):
            worker = pretend.stub(
                pid=None,
                log=pretend.stub(debug=lambda *a: None),
                is_parent_alive=lambda: False,
                notify=lambda: notify_calls.append("orig"),
                tmp=pretend.stub(close=lambda: close_calls.append("tmp")),
                PIPE=(r_fd, w_fd),
            )

            def init_process():
                init_calls.append(worker.is_parent_alive())
                worker.notify()
                gunicorn_app.cfg.pre_request(
                    worker, pretend.stub(method="GET", path="/")
                )

            worker.init_process = init_process
            return worker

    gunicorn_app.cfg.set("worker_class", FakeWorker)
    monkeypatch.setattr(
        signal,
        "set_wakeup_fd",
        lambda fd: (_ for _ in ()).throw(ValueError("not main thread")),
    )

    heartbeat = pretend.stub(value=0.0) if with_heartbeat else None
    listeners = None if not with_heartbeat else [listener]
    gunicorn_app._run_single_worker(listeners=listeners, heartbeat=heartbeat)

    assert init_calls == [True]
    assert notify_calls == ["orig"]
    if with_heartbeat:
        assert heartbeat.value > 0
        assert close_calls == ["tmp"]
    else:
        assert close_calls == ["tmp", "listener"]


@pytest.mark.skipif("platform.system() == 'Windows'")
def test_spawn_worker_process(monkeypatch):
    import functions_framework

    from functions_framework._http import gunicorn as ff_gunicorn

    created_app = pretend.stub()
    create_app_calls = []
    monkeypatch.setattr(
        functions_framework,
        "create_app",
        lambda t, s, sig: (create_app_calls.append((t, s, sig)) or created_app),
    )

    run_calls = []
    monkeypatch.setattr(
        ff_gunicorn.GunicornApplication,
        "_run_single_worker",
        lambda self, listeners=None, heartbeat=None: run_calls.append(
            (self.app, listeners, heartbeat)
        ),
    )
    monkeypatch.setattr(
        ff_gunicorn.gunicorn.sock,
        "create_sockets",
        lambda cfg, log, fds=None: ["listener:" + str(fds)],
    )

    raw_sock = pretend.stub(detach=lambda: 42)
    heartbeat = pretend.stub(value=0.0)
    ff_gunicorn._spawn_worker_process(
        ("fn", "main.py", "http"),
        "127.0.0.1",
        "8080",
        False,
        {},
        [raw_sock],
        heartbeat,
    )

    assert create_app_calls == [("fn", "main.py", "http")]
    assert run_calls == [(created_app, ["listener:[42]"], heartbeat)]


@pytest.mark.skipif("platform.system() == 'Windows'")
def test_run_spawn_workers_lifecycle(monkeypatch):
    import multiprocessing
    import signal
    import threading
    import time

    from functions_framework._http import gunicorn as ff_gunicorn

    app = pretend.stub(_ff_config=("fn", "main.py", "http"))
    gunicorn_app = ff_gunicorn.GunicornApplication(
        app, "127.0.0.1", "8080", False, workers=2, threads=1, timeout=1
    )

    listener = pretend.stub(
        sock=pretend.stub(), close=pretend.call_recorder(lambda: None)
    )
    monkeypatch.setattr(
        ff_gunicorn.gunicorn.sock, "create_sockets", lambda cfg, log: [listener]
    )
    monkeypatch.setattr(multiprocessing, "allow_connection_pickling", lambda: None)

    procs = []
    registered_signals = {}

    class FakeProc:
        def __init__(self, pid, alive_seq):
            self.pid = pid
            self._alive_seq = list(alive_seq)
            self.started = False
            self.terminated = False
            self.killed = False
            self.joined = 0

        def start(self):
            self.started = True

        def is_alive(self):
            if len(self._alive_seq) > 1:
                return self._alive_seq.pop(0)
            return self._alive_seq[0]

        def join(self, timeout=None):
            self.joined += 1

        def terminate(self):
            self.terminated = True

        def kill(self):
            self.killed = True

    # Worker 1 exits immediately -> respawned; Worker 2 times out & refuses SIGABRT -> killed & respawned;
    # Worker 3/4 stay alive until SIGTERM handler shuts loop down.
    proc_specs = [
        FakeProc(101, [False]),
        FakeProc(102, [True, True, True, False]),
        FakeProc(103, [True]),
        FakeProc(104, [True]),
    ]
    heartbeats = []

    class FakeCtx:
        def Value(self, _type, val):
            hb = pretend.stub(value=val)
            heartbeats.append(hb)
            return hb

        def Process(self, target=None, args=()):
            p = proc_specs[len(procs)]
            procs.append(p)
            return p

    monkeypatch.setattr(multiprocessing, "get_context", lambda method: FakeCtx())
    monkeypatch.setattr(
        signal,
        "signal",
        lambda sig, handler: (
            registered_signals.setdefault(sig, handler),
            signal.SIG_DFL,
        )[1],
    )

    killed_pids = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: killed_pids.append((pid, sig)))

    sleep_calls = []

    def fake_sleep(_sec):
        sleep_calls.append(_sec)
        if len(sleep_calls) == 1:
            # Make worker 2 look timed out on second iteration
            heartbeats[1].value = 0.0
        elif len(sleep_calls) >= 2:
            # Trigger graceful shutdown via captured SIGTERM handler
            registered_signals[signal.SIGTERM](signal.SIGTERM, None)

    monkeypatch.setattr(time, "sleep", fake_sleep)

    gunicorn_app._run_spawn_workers(("fn", "main.py", "http"), sync_timeout=True)

    assert len(procs) == 4
    assert (102, signal.SIGABRT) in killed_pids
    assert procs[1].killed is True
    assert procs[2].terminated is True
    assert len(listener.close.calls) == 1

    # Also cover non-main-thread branch and no-shutdown-race branch when worker exits during shutdown
    procs.clear()
    proc_specs[:] = [
        FakeProc(201, [False]),
    ]
    monkeypatch.setattr(
        threading, "current_thread", lambda: pretend.stub(name="not-main")
    )
    non_main_app = ff_gunicorn.GunicornApplication(
        app, "127.0.0.1", "8080", False, workers=1, threads=1, timeout=1
    )
    monkeypatch.setattr(
        os,
        "kill",
        lambda pid, sig: None,
    )
    # Trigger immediate shutdown after first check via monkeypatched sleep raising/breaking?
    # Better: proc 201 is alive then stays alive while time.sleep stops loop via KeyboardInterrupt
    proc_specs[0] = FakeProc(201, [True])
    monkeypatch.setattr(
        time, "sleep", lambda _s: (_ for _ in ()).throw(KeyboardInterrupt())
    )
    with pytest.raises(KeyboardInterrupt):
        non_main_app._run_spawn_workers(("fn", "main.py", "http"), sync_timeout=False)


@pytest.mark.skipif("platform.system() == 'Windows'")
def test_run_spawn_workers_shutdown_during_respawn_checks(monkeypatch):
    import multiprocessing
    import signal
    import time

    from functions_framework._http import gunicorn as ff_gunicorn

    app = pretend.stub(_ff_config=("fn", "main.py", "http"))
    gunicorn_app = ff_gunicorn.GunicornApplication(
        app, "127.0.0.1", "8080", False, workers=2, threads=1, timeout=1
    )
    listener = pretend.stub(sock=pretend.stub(), close=lambda: None)
    monkeypatch.setattr(
        ff_gunicorn.gunicorn.sock, "create_sockets", lambda cfg, log: [listener]
    )
    monkeypatch.setattr(multiprocessing, "allow_connection_pickling", lambda: None)

    handlers = {}
    monkeypatch.setattr(
        signal,
        "signal",
        lambda sig, handler: (handlers.__setitem__(sig, handler), signal.SIG_DFL)[1],
    )
    monkeypatch.setattr(os, "kill", lambda pid, sig: None)

    class TriggerShutdownProc:
        def __init__(self, pid, trigger_on_is_alive=False, trigger_on_join=False):
            self.pid = pid
            self.trigger_on_is_alive = trigger_on_is_alive
            self.trigger_on_join = trigger_on_join

        def start(self):
            pass

        def is_alive(self):
            if self.trigger_on_is_alive:
                handlers[signal.SIGINT](signal.SIGINT, None)
                return False
            return True

        def join(self, timeout=None):
            if self.trigger_on_join:
                handlers[signal.SIGINT](signal.SIGINT, None)

        def terminate(self):
            pass

        def kill(self):
            pass

    # Case 1: shutting_down flips inside proc.is_alive() -> skips respawn & sleep
    procs_1 = [
        TriggerShutdownProc(301, trigger_on_is_alive=True),
        TriggerShutdownProc(302),
    ]
    idx = [0]

    class Ctx1:
        def Value(self, _t, v):
            return pretend.stub(value=v)

        def Process(self, target=None, args=()):
            p = procs_1[idx[0]]
            idx[0] += 1
            return p

    monkeypatch.setattr(multiprocessing, "get_context", lambda _: Ctx1())
    gunicorn_app._run_spawn_workers(("fn", "main.py", "http"), sync_timeout=True)

    # Case 2: timeout branch where proc exits cleanly on SIGABRT and shutting_down flips in join()
    procs_2 = [
        TriggerShutdownProc(401, trigger_on_join=True),
        TriggerShutdownProc(402),
    ]
    # Make proc 401 alive on first check, then dead in join check; heartbeat expired
    procs_2[0].is_alive = lambda: not getattr(procs_2[0], "_joined_once", False)
    orig_join = procs_2[0].join

    def join_401(timeout=None):
        procs_2[0]._joined_once = True
        orig_join(timeout=timeout)

    procs_2[0].join = join_401
    idx2 = [0]

    class Ctx2:
        def Value(self, _t, _v):
            return pretend.stub(value=0.0)

        def Process(self, target=None, args=()):
            p = procs_2[idx2[0]]
            idx2[0] += 1
            return p

    monkeypatch.setattr(multiprocessing, "get_context", lambda _: Ctx2())
    monkeypatch.setattr(time, "monotonic", lambda: 100.0)
    gunicorn_app._run_spawn_workers(("fn", "main.py", "http"), sync_timeout=True)


@pytest.mark.skipif("platform.system() == 'Windows'")
def test_uvicorn_application_run(monkeypatch):
    from functions_framework._http import gunicorn as ff_gunicorn

    uvicorn_calls = []
    uvicorn_stub = pretend.stub(run=lambda app, **kw: uvicorn_calls.append((app, kw)))
    monkeypatch.setitem(sys.modules, "uvicorn", uvicorn_stub)

    # 1. Single worker runs in-process without fork
    app = pretend.stub()
    uvicorn_app = ff_gunicorn.UvicornApplication(app, "127.0.0.1", "8080", False)
    uvicorn_app.run()
    assert uvicorn_calls == [
        (app, {"host": "127.0.0.1", "port": 8080, "log_level": "error"})
    ]

    # 2. Multi-worker with _ff_config uses uvicorn spawn workers and restores env
    uvicorn_calls.clear()
    monkeypatch.setenv("FUNCTION_TARGET", "old_target")
    monkeypatch.delenv("FUNCTION_SOURCE", raising=False)
    monkeypatch.setenv("FUNCTION_SIGNATURE_TYPE", "old_sig")

    app_with_cfg = pretend.stub(_ff_config=("new_target", "new_main.py", "http"))
    multi_app = ff_gunicorn.UvicornApplication(
        app_with_cfg, "127.0.0.1", "8080", False, workers=2
    )
    multi_app.run()
    assert uvicorn_calls == [
        (
            "functions_framework.aio:app",
            {
                "host": "127.0.0.1",
                "port": 8080,
                "workers": 2,
                "log_level": "error",
            },
        )
    ]
    assert os.environ["FUNCTION_TARGET"] == "old_target"
    assert "FUNCTION_SOURCE" not in os.environ
    assert os.environ["FUNCTION_SIGNATURE_TYPE"] == "old_sig"

    # 3. Multi-worker without _ff_config falls back to BaseApplication.run()
    base_calls = []
    monkeypatch.setattr(
        ff_gunicorn.gunicorn.app.base.BaseApplication,
        "run",
        lambda self: base_calls.append("base"),
    )
    fallback_app = ff_gunicorn.UvicornApplication(
        app, "127.0.0.1", "8080", False, workers=2
    )
    fallback_app.run()
    assert base_calls == ["base"]

    # 4. Missing uvicorn falls back to BaseApplication.run()
    base_calls.clear()
    monkeypatch.setitem(sys.modules, "uvicorn", None)
    uvicorn_app.run()
    assert base_calls == ["base"]
