"""Daily Gemini request counter (requirement ANL-15, problem T6).

The free tier allows ~20 requests per day per model, reset at midnight Pacific time. The app counts every request
Google answered (gemini_client listener) in settings_kv, shows how many are left before a generation, and refuses a
new request once GEMINI_DAILY_LIMIT is reached (GEMINI_DAILY_LIMIT = 0 turns the local limit off; Google's own 429
still applies). The count is local: requests made with the same key elsewhere are not seen.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db import kv
from app.services import gemini_client

logger = logging.getLogger(__name__)

PACIFIC = ZoneInfo("America/Los_Angeles")
KEY = "gemini_requests:{day}"
_lock = threading.Lock()
_session_factory: Callable[[], Session] | None = None
_settings_factory: Callable[[], Settings] = get_settings


def pacific_day(now: datetime | None = None) -> str:
    return (now or datetime.now(tz=timezone.utc)).astimezone(PACIFIC).date().isoformat()


def resets_in_hours(now: datetime | None = None) -> float:
    local = (now or datetime.now(tz=timezone.utc)).astimezone(PACIFIC)
    midnight = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return round((midnight - local).total_seconds() / 3600, 1)


def used_today(db: Session, now: datetime | None = None) -> int:
    payload = kv.get_json(db, KEY.format(day=pacific_day(now)), default={}) or {}
    try:
        return int(payload.get("count", 0))
    except (TypeError, ValueError):
        return 0


def record(db: Session, now: datetime | None = None) -> int:
    with _lock:  # research and revenue calls run in parallel threads
        count = kv.increment_counter(db, KEY.format(day=pacific_day(now)))
        db.commit()
    return count


def status(db: Session, settings: Settings, now: datetime | None = None) -> dict[str, Any]:
    from app.services import runtime_settings as rs

    used = used_today(db, now)
    limit = max(int(settings.GEMINI_DAILY_LIMIT or 0), 0)
    configured = rs.resolve_gemini_config(db, settings).configured
    return {"used": used, "limit": limit or None, "remaining": max(limit - used, 0) if limit else None,
            "reached": bool(limit) and used >= limit, "resets_in_h": resets_in_hours(now),
            "configured": configured}


def _session() -> Session:
    if _session_factory is not None:
        return _session_factory()
    from app.db.session import SessionLocal

    return SessionLocal()


def _on_request(model: str, status_code: int) -> None:
    with _session() as db:
        record(db)


def _guard(model: str) -> None:
    limit = int(_settings_factory().GEMINI_DAILY_LIMIT or 0)
    if limit <= 0:
        return
    with _session() as db:
        used = used_today(db)
    if used >= limit:
        logger.info("gemini_daily_limit_local", extra={"used": used, "limit": limit})
        raise gemini_client.GeminiQuotaError(
            gemini_client.QuotaInfo(kind="day", metric="requests", limit=f"{limit} (counted by the app)",
                                    retry_after=None))


def install(session_factory: Callable[[], Session] | None = None,
            settings_factory: Callable[[], Settings] | None = None) -> None:
    """Registers the counter with the Gemini client (app startup and the CLI)."""
    global _session_factory, _settings_factory
    if session_factory is not None:
        _session_factory = session_factory
    if settings_factory is not None:
        _settings_factory = settings_factory
    gemini_client.add_guard(_guard)
    gemini_client.add_listener(_on_request)


def uninstall() -> None:
    """Tests: removes the hooks again."""
    global _session_factory, _settings_factory
    for registry, fn in ((gemini_client._guards, _guard), (gemini_client._listeners, _on_request)):
        if fn in registry:
            registry.remove(fn)
    _session_factory, _settings_factory = None, get_settings
