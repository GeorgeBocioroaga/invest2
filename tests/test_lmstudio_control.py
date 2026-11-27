"""The "Start the local model" button: LM Studio's server and model via `lms`, only what is missing (no real LM Studio)."""

import json
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app
from app.services import lmstudio_control as lc

SETTINGS = Settings(_env_file=None, LOCAL_LLM_LOAD_MODEL="qwen/qwen3.8-27b", LOCAL_LLM_CONTEXT=32768)
LOADED = [{"id": "qwen/qwen3.8-27b", "type": "vlm", "state": "loaded"}, {"id": "nomic", "type": "embeddings", "state": "loaded"}]
NOT_LOADED = [{"id": "qwen/qwen3.8-27b", "type": "vlm", "state": "not-loaded"}]


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    lc._job.update(state="idle", message=None, started=None)
    if hasattr(lc, "invalidate_status_cache"):
        lc.invalidate_status_cache()
    monkeypatch.setattr(lc, "lms_path", lambda: "lms")
    monkeypatch.setattr(lc.time, "sleep", lambda s: None)
    yield
    lc._job.update(state="idle", message=None, started=None)


def _wait():
    for _ in range(200):
        if lc._job["state"] not in ("server", "loading"):
            return
        time.sleep(0.01)


def fake_lms(monkeypatch, server_on, loaded, server_starts=True, context=32768):
    """A fake LM Studio: `lms server start` turns the server on (unless server_starts=False), `lms load` loads (with
    the context asked for), `lms unload` unloads, `lms ps --json` lists the loaded model with its context."""
    state = {"server": server_on, "loaded": loaded, "context": context}
    calls = []

    def run(args, timeout):
        if args[1] == "ps":
            rows = [{"type": "llm", "identifier": "qwen/qwen3.8-27b", "contextLength": state["context"]}] if state["loaded"] else []
            return subprocess.CompletedProcess(args, 0, json.dumps(rows), "")
        calls.append(args)
        if args[1:3] == ["server", "start"] and server_starts:
            state["server"] = True
        if args[1] == "load":
            state["loaded"], state["context"] = True, int(args[args.index("--context-length") + 1])
        if args[1] == "unload":
            state["loaded"] = False
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(lc, "_run", run)
    monkeypatch.setattr(lc, "server_models", lambda url, timeout=2.0:
                        None if not state["server"] else (LOADED if state["loaded"] else NOT_LOADED))
    return calls


def test_server_off_and_model_loaded_in_the_window_only_starts_the_server(monkeypatch):
    calls = fake_lms(monkeypatch, server_on=False, loaded=True)
    lc.start(SETTINGS)
    _wait()
    assert calls == [["lms", "server", "start"]]
    assert lc._job["state"] == "ready"


def test_a_model_loaded_with_a_small_context_is_reloaded(monkeypatch):
    calls = fake_lms(monkeypatch, server_on=False, loaded=True, context=8192)  # loaded in the window, server off
    assert lc.status(SETTINGS)["context_ok"] is False
    lc.start(SETTINGS)
    _wait()
    assert calls == [["lms", "server", "start"], ["lms", "unload", "qwen/qwen3.8-27b"],
                     ["lms", "load", "qwen/qwen3.8-27b", "--context-length", "32768", "--ttl", "3600", "--yes"]]
    assert lc._job["state"] == "ready" and lc.status(SETTINGS)["context"] == 32768


def test_server_on_without_a_model_loads_it_with_the_thinking_context(monkeypatch):
    calls = fake_lms(monkeypatch, server_on=True, loaded=False)
    lc.start(SETTINGS)
    _wait()
    assert calls == [["lms", "load", "qwen/qwen3.8-27b", "--context-length", "32768", "--ttl", "3600", "--yes"]]
    assert lc._job["state"] == "ready"


def test_everything_on_does_nothing_and_errors_are_reported(monkeypatch):
    calls = fake_lms(monkeypatch, server_on=True, loaded=True)
    lc.start(SETTINGS)
    _wait()
    assert calls == [] and lc._job["state"] == "ready"

    fake_lms(monkeypatch, server_on=False, loaded=False, server_starts=False)  # the server never comes up
    lc.start(SETTINGS)
    _wait()
    assert lc._job["state"] == "error"

    monkeypatch.setattr(lc, "lms_path", lambda: None)
    assert "lms not found" in lc.start(SETTINGS)["error"]


def test_status_and_stop(monkeypatch):
    calls = fake_lms(monkeypatch, server_on=True, loaded=True)
    s = lc.status(SETTINGS)
    assert s["server"] is True and s["loaded"] == ["qwen/qwen3.8-27b"] and s["target"] == "qwen/qwen3.8-27b"
    lc.stop(SETTINGS)
    assert calls == [["lms", "unload", "--all"]]
    lc._job["state"] = "loading"
    assert "starting" in lc.stop(SETTINGS)["error"]


def test_routes(monkeypatch):
    fake_lms(monkeypatch, server_on=True, loaded=True)
    client = TestClient(app)
    assert client.get("/api/lmstudio/status").json()["loaded"] == ["qwen/qwen3.8-27b"]
    assert client.post("/api/lmstudio/start").status_code == 200
    _wait()
    assert client.post("/api/lmstudio/stop").json()["job"]["state"] == "idle"


def test_port_check_is_quick_when_the_server_is_off():
    import socket
    import time

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        assert lc._port_open(f"http://127.0.0.1:{port}")
    started = time.monotonic()
    assert not lc._port_open(f"http://localhost:{port}")  # now closed
    assert lc.server_models(f"http://localhost:{port}") is None
    assert time.monotonic() - started < 2.5


def test_idle_unload_can_be_turned_off(monkeypatch):
    calls = fake_lms(monkeypatch, server_on=True, loaded=False)
    lc.start(Settings(_env_file=None, LOCAL_LLM_LOAD_MODEL="qwen/qwen3.8-27b", LOCAL_LLM_IDLE_MINUTES=0))
    _wait()
    assert "--ttl" not in calls[0]


def test_ensure_ready_starts_the_model_and_waits(monkeypatch):
    calls = fake_lms(monkeypatch, server_on=False, loaded=False)
    assert lc.ensure_ready(SETTINGS, wait=5) is True
    assert [c[1] for c in calls] == ["server", "load"] and lc.ready(SETTINGS)
    assert lc.ensure_ready(SETTINGS, wait=5) is True and len(calls) == 2  # already ready: nothing more

    fake_lms(monkeypatch, server_on=False, loaded=False, server_starts=False)
    lc._job.update(state="idle")
    assert lc.ensure_ready(SETTINGS, wait=5) is False  # the error is reported, no endless wait

    def cancelled():
        raise RuntimeError("cancelled")

    fake_lms(monkeypatch, server_on=False, loaded=False)
    lc._job.update(state="idle")
    monkeypatch.setattr(lc, "start", lambda settings: None)  # the start never finishes
    with pytest.raises(RuntimeError):
        lc.ensure_ready(SETTINGS, wait=5, check=cancelled)


# ── Status cache (WP-02, F-09): `lms ps` is a subprocess, it must not run on every page ──

def _count_ps(monkeypatch):
    real = lc._run
    ps = []

    def counting(args, timeout):
        if args[1] == "ps":
            ps.append(1)
        return real(args, timeout)

    monkeypatch.setattr(lc, "_run", counting)
    return ps


def test_status_asks_lms_once_within_the_cache_window(monkeypatch):
    fake_lms(monkeypatch, server_on=True, loaded=True)
    ps = _count_ps(monkeypatch)
    first, second = lc.status(SETTINGS), lc.status(SETTINGS)
    assert first == second and len(ps) == 1


def test_status_cache_is_dropped_when_the_app_changes_the_state(monkeypatch):
    fake_lms(monkeypatch, server_on=True, loaded=True)
    ps = _count_ps(monkeypatch)
    lc.status(SETTINGS)
    lc._set("ready")
    lc.status(SETTINGS)
    assert len(ps) == 2


def test_stopped_server_is_checked_at_most_every_30_seconds(monkeypatch):
    fake_lms(monkeypatch, server_on=False, loaded=False)
    ps = _count_ps(monkeypatch)
    clock = [1000.0]
    monkeypatch.setattr(lc, "_clock", lambda: clock[0])
    lc.status(SETTINGS)
    clock[0] += 15  # past the 10-second cache, but the server is off and nothing is starting
    lc.status(SETTINGS)
    assert len(ps) == 1
    clock[0] += 16
    lc.status(SETTINGS)
    assert len(ps) == 2


def test_ready_always_asks_fresh(monkeypatch):
    fake_lms(monkeypatch, server_on=True, loaded=True)
    ps = _count_ps(monkeypatch)
    lc.status(SETTINGS)
    lc.ready(SETTINGS)
    assert len(ps) == 2


def test_status_reuses_the_server_probe_too(monkeypatch):
    fake_lms(monkeypatch, server_on=False, loaded=False)
    probes = []
    real = lc.server_models
    monkeypatch.setattr(lc, "server_models", lambda url, timeout=2.0: probes.append(url) or real(url, timeout))
    lc.status(SETTINGS)
    lc.status(SETTINGS)
    assert len(probes) == 1
