"""Starts and stops the local model from the app (the "Start the local model" button), through LM Studio's own
command-line tool `lms` (installed with LM Studio in ~/.lmstudio/bin).

Two things must be on for the app to use the local model: LM Studio's local server (the API at LOCAL_LLM_URL) and a
loaded chat model. A model can be loaded in the LM Studio window while the server is off; the app then sees
"LM Studio stopped". Starting does both, only what is missing:
  1. `lms server start` when the API does not answer;
  2. `lms load <LOCAL_LLM_LOAD_MODEL> --context-length <LOCAL_LLM_CONTEXT> --yes` when no chat model is loaded,
     or when it was loaded with a smaller context (the LM Studio window loads with 8192 by default; the reports with
     thinking need 32768): that model is unloaded and loaded again (a 27B model takes a minute or two).
It runs in a background thread; the page asks for the state every few seconds. Stopping unloads the models
(`lms unload --all`), which frees the GPU memory; the server stays on.
The model is loaded with `--ttl` (LOCAL_LLM_IDLE_MINUTES, default 60): LM Studio unloads it by itself after that long
without use. A report with "Local model" chosen starts it again by itself (`ensure_ready`, LOCAL_LLM_AUTOSTART).
"""

from __future__ import annotations

import logging
import os
import json
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx

from app.core.config import Settings
from app.services.local_llm import CHAT_TYPES

logger = logging.getLogger(__name__)

LOAD_TIMEOUT = 900
# The sidebar asks for the status on every page (WP-02, F-09), and the probe is slow: `lms ps` is a subprocess
# (~0.5-1 s on Windows) and a closed port takes up to 0.3 s to refuse. The probe (server models + `lms ps`) is reused
# for STATUS_CACHE_TTL seconds, and for IDLE_CLI_INTERVAL while the server is off and nothing is starting. Any change
# the app makes itself (start, stop, a new job state) drops it; the job state itself is always read live.
STATUS_CACHE_TTL = 10.0
IDLE_CLI_INTERVAL = 30.0
_lock = threading.Lock()
_job: dict[str, Any] = {"state": "idle", "message": None, "started": None}
_cli_cache: dict[str, Any] = {"at": None, "lms": None, "url": None, "models": None, "rows": []}
_clock = time.monotonic


def lms_path() -> str | None:
    found = shutil.which("lms")
    if found:
        return found
    candidate = Path.home() / ".lmstudio" / "bin" / ("lms.exe" if os.name == "nt" else "lms")
    return str(candidate) if candidate.exists() else None


def _run(args: list[str], timeout: float) -> subprocess.CompletedProcess:
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, creationflags=flags)


def _port_open(base_url: str, timeout: float = 0.3) -> bool:
    """A quick TCP check: on Windows a refused connection to localhost takes ~2 s per address (IPv6, then IPv4),
    so a stopped server made every status check take 4 s; a short connect timeout answers in under a second."""
    parts = urlsplit(base_url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        with socket.create_connection((parts.hostname or "localhost", port), timeout=timeout):
            return True
    except OSError:
        return False


def server_models(base_url: str, timeout: float = 2.0) -> list[dict[str, Any]] | None:
    """The models LM Studio's API lists (loaded or not), or None when the server does not answer."""
    if not _port_open(base_url):
        return None
    try:
        response = httpx.get(f"{base_url.rstrip('/')}/api/v0/models", timeout=timeout)
        response.raise_for_status()
        return [m for m in response.json().get("data") or [] if isinstance(m, dict)]
    except (httpx.HTTPError, ValueError):
        return None


def loaded_chat_models(models: list[dict[str, Any]] | None) -> list[str]:
    return [m.get("id") for m in models or [] if m.get("type") in CHAT_TYPES and m.get("state") == "loaded"]


def loaded_by_cli(lms: str | None) -> list[dict[str, Any]]:
    """The chat models loaded in LM Studio, with their context length, from `lms ps --json` (works with the
    server off too)."""
    if not lms:
        return []
    try:
        done = _run([lms, "ps", "--json"], timeout=20)
        rows = json.loads(done.stdout or "[]")
    except (subprocess.TimeoutExpired, ValueError, OSError):
        return []
    return [{"id": r.get("identifier") or r.get("modelKey"), "context": r.get("contextLength")}
            for r in rows if isinstance(r, dict) and r.get("type") in CHAT_TYPES]


def invalidate_status_cache() -> None:
    with _lock:
        _cli_cache.update(at=None, lms=None, url=None, models=None, rows=[])


def _probe(url: str, lms: str | None, fresh: bool) -> tuple[list[dict[str, Any]] | None, list[dict[str, Any]]]:
    """(the models the server lists or None when it is off, the chat models `lms ps` reports), cached."""
    now = _clock()
    with _lock:
        cached = dict(_cli_cache)
        idle = _job["state"] == "idle"
    if not fresh and cached["at"] is not None and (cached["lms"], cached["url"]) == (lms, url):
        ttl = IDLE_CLI_INTERVAL if (cached["models"] is None and idle) else STATUS_CACHE_TTL
        if now - cached["at"] < ttl:
            return cached["models"], cached["rows"]
    models = server_models(url)
    rows = loaded_by_cli(lms)
    with _lock:
        _cli_cache.update(at=now, lms=lms, url=url, models=models, rows=rows)
    return models, rows


def status(settings: Settings, fresh: bool = False) -> dict[str, Any]:
    """The server, the loaded models and the start job. `fresh`: ask `lms` now instead of reusing its last answer."""
    models, cli_models = _probe(settings.LOCAL_LLM_URL, lms_path(), fresh)
    with _lock:
        job = dict(_job)
    context = cli_models[0]["context"] if cli_models else None
    return {
        "cli": lms_path() is not None,
        "server": models is not None,
        "loaded": loaded_chat_models(models),
        "context": context,
        "context_needed": settings.LOCAL_LLM_CONTEXT,
        "context_ok": context is None or context >= settings.LOCAL_LLM_CONTEXT,
        "target": settings.LOCAL_LLM_LOAD_MODEL or settings.LOCAL_LLM_MODEL,
        "job": job,
    }


def _set(state: str, message: str | None = None) -> None:
    with _lock:
        _job.update(state=state, message=message)
        _cli_cache.update(at=None, lms=None, url=None, models=None, rows=[])


def _start(settings: Settings) -> None:
    lms = lms_path()
    target = settings.LOCAL_LLM_LOAD_MODEL or settings.LOCAL_LLM_MODEL
    try:
        models = server_models(settings.LOCAL_LLM_URL)
        if models is None:
            _set("server", "starting the LM Studio server")
            done = _run([lms, "server", "start"], timeout=90)
            for _ in range(30):  # the API needs a moment after the command returns
                models = server_models(settings.LOCAL_LLM_URL)
                if models is not None:
                    break
                time.sleep(1)
            if models is None:
                _set("error", (done.stderr or done.stdout or "the LM Studio server did not start").strip()[:300])
                return
        loaded = loaded_by_cli(lms)
        small = [m for m in loaded if (m.get("context") or 0) < settings.LOCAL_LLM_CONTEXT]
        if loaded and small and len(small) == len(loaded):
            # loaded with a context too small for the reports with thinking: unload, then load it again below
            _set("loading", f"reloading with a {settings.LOCAL_LLM_CONTEXT}-token context")
            for model in small:
                _run([lms, "unload", model["id"]], timeout=120)
            models = server_models(settings.LOCAL_LLM_URL)
        if not loaded_chat_models(models):
            if not target:
                _set("error", "LOCAL_LLM_LOAD_MODEL is not set: which model should be loaded?")
                return
            _set("loading", f"loading {target}")
            idle = ["--ttl", str(settings.LOCAL_LLM_IDLE_MINUTES * 60)] if settings.LOCAL_LLM_IDLE_MINUTES > 0 else []
            done = _run([lms, "load", target, "--context-length", str(settings.LOCAL_LLM_CONTEXT), *idle, "--yes"],
                        timeout=LOAD_TIMEOUT)
            if done.returncode != 0 or not loaded_chat_models(server_models(settings.LOCAL_LLM_URL)):
                _set("error", (done.stderr or done.stdout or "the model did not load").strip()[-300:])
                return
        _set("ready", None)
    except subprocess.TimeoutExpired:
        _set("error", "LM Studio took too long (more than 15 minutes)")
    except Exception as exc:  # the button must not break the page
        logger.warning("lmstudio_start_failed", extra={"error": str(exc)[:300]})
        _set("error", str(exc)[:300])


def start(settings: Settings) -> dict[str, Any]:
    """Starts the server and loads the model in a background thread (only what is missing); returns the state."""
    if lms_path() is None:
        return {**status(settings), "error": "lms not found: install LM Studio or add ~/.lmstudio/bin to PATH"}
    with _lock:
        busy = _job["state"] in ("server", "loading")
        if not busy:
            _job.update(state="server", message=None, started=time.time())
    if not busy:
        invalidate_status_cache()
        threading.Thread(target=_start, args=(settings,), name="lmstudio-start", daemon=True).start()
    return status(settings)


def ready(settings: Settings) -> bool:
    current = status(settings, fresh=True)
    return bool(current["server"] and current["loaded"] and current["context_ok"])


def ensure_ready(settings: Settings, wait: float = LOAD_TIMEOUT, check: Callable[[], None] | None = None) -> bool:
    """For a report with the local model: starts the server and loads the model when needed (as the button does)
    and waits until it is ready. `check` raises when the run is cancelled. False: no lms, an error or too long."""
    if lms_path() is None:
        return False
    if ready(settings):
        return True
    start(settings)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if check is not None:
            check()
        with _lock:
            state = _job["state"]
        if state == "ready":
            return True
        if state == "error":
            return False
        time.sleep(3)
    return False


def stop(settings: Settings) -> dict[str, Any]:
    """Unloads every model (frees the GPU memory); the server stays on."""
    lms = lms_path()
    if lms is None:
        return {**status(settings), "error": "lms not found"}
    with _lock:
        busy = _job["state"] in ("server", "loading")
    if busy:  # status() takes the lock itself: never call it while holding it
        return {**status(settings), "error": "LM Studio is starting; wait for it to finish"}
    done = _run([lms, "unload", "--all"], timeout=120)
    _set("idle", None if done.returncode == 0 else (done.stderr or done.stdout).strip()[:300])
    return status(settings)
