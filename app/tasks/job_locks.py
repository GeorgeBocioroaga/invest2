"""The cross-process job lock in `settings_kv` (WP-01, defect F-04).

`job_lock:<group>` = {"expires_at", "pid", "host", "token", "started_at"}. The lock is read and written inside one
`BEGIN IMMEDIATE` transaction, so of two processes (the server and a CLI command) or threads asking at once exactly
one gets it and the other waits for the write lock instead of failing with "database is locked".

A lock whose holder is gone (same machine, process no longer running) is taken over at once instead of blocking
the job group until the TTL runs out (30–60 minutes after a crash). Locks written by older versions (no owner)
and locks from another machine (a container sharing the file) wait for their expiry, as before.
"""

from __future__ import annotations

import logging
import os
import socket
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.db import kv
from app.db.session import begin_immediate

logger = logging.getLogger(__name__)

# tells this process apart from an earlier one that had the same PID (Windows reuses PIDs quickly)
PROCESS_TOKEN = uuid.uuid4().hex


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


def _session(bind) -> Session:
    return Session(bind=bind, autoflush=False, expire_on_commit=False)


def lock_key(group: str) -> str:
    return f"job_lock:{group}"


def pid_alive(pid: Any) -> bool:
    """Whether a process with this PID runs on this machine. Never sends a signal on Windows: there
    os.kill(pid, 0) terminates the process, so the check opens it read-only instead."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        return _windows_pid_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # it exists, owned by another user
        return True
    except OSError:
        return False
    return True


def _windows_pid_alive(pid: int) -> bool:
    import ctypes
    from ctypes import wintypes

    process_query_limited_information = 0x1000
    still_active = 259
    error_access_denied = 5
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
    if not handle:
        return ctypes.get_last_error() == error_access_denied
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return code.value == still_active
    finally:
        kernel32.CloseHandle(handle)


def _holder_gone(payload: dict[str, Any]) -> bool:
    pid = payload.get("pid")
    if not isinstance(pid, int) or payload.get("host") != socket.gethostname():
        return False
    if pid == os.getpid():  # an earlier process with our PID left it; our own lock is never "gone"
        return payload.get("token") != PROCESS_TOKEN
    return not pid_alive(pid)


def lock_is_free(payload: Any, now: datetime | None = None) -> bool:
    if not isinstance(payload, dict):
        return True
    try:
        expires_at = datetime.fromisoformat(payload["expires_at"])
    except (KeyError, TypeError, ValueError):
        return True
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= (now or _now()):
        return True
    return _holder_gone(payload)


def acquire_kv_lock(bind, group: str, ttl_seconds: int) -> bool:
    """Takes the lock of a job group in a short transaction of its own. False when another live holder has it."""
    key = lock_key(group)
    with _session(bind) as db, begin_immediate(db):
        current = kv.get_json(db, key)
        if not lock_is_free(current):
            return False
        if current:
            logger.warning("job_lock_taken_over", extra={"group": group, "previous": current})
        now = _now()
        kv.set_json(db, key, {"expires_at": (now + timedelta(seconds=ttl_seconds)).isoformat(), "pid": os.getpid(),
                              "host": socket.gethostname(), "token": PROCESS_TOKEN, "started_at": now.isoformat()})
    return True


def release_kv_lock(bind, group: str) -> bool:
    """Deletes the lock if this process still holds it (after its TTL someone else may have taken it over)."""
    key = lock_key(group)
    with _session(bind) as db, begin_immediate(db):
        current = kv.get_json(db, key)
        if not isinstance(current, dict) or current.get("token") != PROCESS_TOKEN or current.get("pid") != os.getpid():
            return False
        kv.delete(db, key)
    return True
