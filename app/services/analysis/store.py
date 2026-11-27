"""Saved analyses: the latest one, the cache check, the previous report (shown when the new one is missing), the
Gemini research reused until a new quarter is reported, and saving with a retry when a job holds the database."""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db.models import CompanyAnalysis
from app.services.analysis.schema import upgrade_payload

logger = logging.getLogger(__name__)

# Raportul anterior se afișează când lipsește cel nou (ex. limita zilnică Gemini), dacă nu e mai vechi de atât
REPORT_FALLBACK_DAYS = 30
# Câte analize anterioare se citesc când căutăm un raport sau o cercetare web de refolosit
HISTORY_SCAN = 10


def load_payload(row: CompanyAnalysis | None) -> dict[str, Any] | None:
    """The saved payload of an analysis as v3 (WP-04): the ONE place where saved payloads are read, so every page,
    the quality table and the diff see the canonical English keys whatever version the analysis was saved in.
    None when the row is missing or its JSON cannot be read."""
    if row is None:
        return None
    try:
        raw = json.loads(row.payload_json)
    except (TypeError, ValueError):
        return None
    return upgrade_payload(raw)


def latest_analysis(db: Session, symbol: str) -> CompanyAnalysis | None:
    return db.execute(
        select(CompanyAnalysis).where(CompanyAnalysis.symbol == symbol)
        .order_by(CompanyAnalysis.created_at.desc()).limit(1)
    ).scalars().first()


def is_fresh(row: CompanyAnalysis, hours: int) -> bool:
    created = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=timezone.utc)
    return datetime.now(tz=timezone.utc) - created < timedelta(hours=hours)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _parse_time(value: Any) -> datetime | None:
    try:
        return _aware(datetime.fromisoformat(str(value)))
    except ValueError:
        return None


def _earlier_payloads(db: Session, symbol: str, before: datetime | None = None, since: datetime | None = None,
                      scan: int = HISTORY_SCAN):
    """(rând, payload) pentru ultimele analize ale simbolului, de la cea mai nouă; payload-urile se citesc pe rând."""
    query = select(CompanyAnalysis.id).where(CompanyAnalysis.symbol == symbol)
    if before is not None:
        query = query.where(CompanyAnalysis.created_at < before)
    if since is not None:
        query = query.where(CompanyAnalysis.created_at >= since)
    for row_id in db.execute(query.order_by(CompanyAnalysis.created_at.desc()).limit(scan)).scalars().all():
        row = db.get(CompanyAnalysis, row_id)
        payload = load_payload(row)
        if payload is None:
            continue
        yield row, payload


def previous_report(db: Session, row: CompanyAnalysis,
                    max_age_days: int = REPORT_FALLBACK_DAYS) -> tuple[CompanyAnalysis, dict[str, Any]] | None:
    """Cea mai nouă analiză anterioară care are raport AI (afișată când cel nou lipsește, ex. limita zilnică Gemini)."""
    since = row.created_at - timedelta(days=max_age_days)
    for earlier, payload in _earlier_payloads(db, row.symbol, before=row.created_at, since=since):
        if payload.get("report"):
            return earlier, payload
    return None


def find_cached_research(db: Session, symbol: str) -> dict[str, Any] | None:
    """Cea mai nouă cercetare web reușită pentru simbol (estimări, KPI de sector, profil), ca s-o putem refolosi."""
    for _row, payload in _earlier_payloads(db, symbol):
        raw = payload.get("research_raw")
        if payload.get("research_error") or not isinstance(raw, dict):
            continue
        return {
            "at": payload.get("research_at") or payload.get("generated_at"),
            "first_future": (payload.get("indicators") or {}).get("first_future"),
            "raw": raw,
            "profile_points": payload.get("profile_points") or [],
            "sources": payload.get("research_sources") or [],
            "queries": payload.get("research_queries") or [],
        }
    return None


def reusable_research(cached: dict[str, Any] | None, first_future: str, max_age_days: int,
                      now: datetime | None = None) -> dict[str, Any] | None:
    """Cercetarea anterioară, dacă acoperă aceleași trimestre (niciun raport nou de atunci) și e destul de recentă.

    Consensul de dinaintea unui trimestru raportat nu se mai schimbă, deci o căutare nouă ar găsi aceleași cifre.
    """
    if not cached or max_age_days <= 0 or cached.get("first_future") != first_future:
        return None
    at = _parse_time(cached.get("at"))
    if at is None or (now or datetime.now(tz=timezone.utc)) - at > timedelta(days=max_age_days):
        return None
    return cached


def _save_with_retry(db: Session, row: CompanyAnalysis, attempts: int = 3, delay: float = 5.0) -> None:
    """Salvează analiza; dacă un job ține baza blocată, reîncearcă (generarea a costat ~1 min de apeluri)."""
    for attempt in range(attempts):
        try:
            db.add(row)
            db.commit()
            return
        except OperationalError as exc:
            db.rollback()
            if "locked" not in str(exc).lower() or attempt == attempts - 1:
                raise
            logger.warning("analysis_save_locked_retrying", extra={"attempt": attempt + 1})
            time.sleep(delay)
