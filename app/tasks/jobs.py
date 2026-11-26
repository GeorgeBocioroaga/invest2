"""Registrul joburilor: aceleași funcții pentru scheduler, endpoint-urile /admin și CLI.

Fiecare rulare trece prin `run_job()`, care:
- ia un lock (în proces + în settings_kv, ca CLI-ul și serverul să nu ruleze simultan)
- salvează rezultatul în `job_last:{nume}` (vizibil în /admin/status)
- eliberează lock-ul la final (nu doar la expirarea TTL-ului)
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import BASE_DIR, Settings, get_settings
from app.db import kv
from app.db.models import WatchlistItem
from app.db.session import SessionLocal
from app.services.aggregations import compute_daily_aggs, process_posts
from app.services.backtest import run_backtest_cycle
from app.services.finance_provider import get_ratios_and_financials, refresh_earnings
from app.services.momentum import refresh_prices
from app.services.ranking import ape_rank_limit, candidate_symbols, rank_all
from app.services.reddit_ingest import ingest_all_subreddits
from app.services.ticker_validator import revalidate_tickers

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


# ── Funcțiile joburilor ──────────────────────────────────────────────────────

def _ingest(db: Session, settings: Settings) -> dict:
    return ingest_all_subreddits(db, settings)


def _process(db: Session, settings: Settings) -> dict:
    return {"process": process_posts(db, settings), "aggregations": compute_daily_aggs(db)}


def _reddit_pipeline(db: Session, settings: Settings) -> dict:
    return {"ingest": _ingest(db, settings), **_process(db, settings)}


def _apewisdom(db: Session, settings: Settings) -> dict:
    from app.services.reddit_attention import ingest_apewisdom

    return ingest_apewisdom(db, settings)


def _ranking(db: Session, settings: Settings) -> dict:
    results = rank_all(db, settings)
    top = sorted(results, key=lambda r: r["total_score"], reverse=True)[:5]
    return {"ranked": len(results), "top": top}


def _fundamentals(db: Session, settings: Settings) -> dict:
    revalidated = revalidate_tickers(db, only_suspicious=True)
    db.commit()
    symbols = candidate_symbols(db, settings.RANKING_LOOKBACK_DAYS, ape_rank_limit(settings))
    refreshed = 0
    for symbol in symbols:
        if get_ratios_and_financials(db, symbol):
            refreshed += 1
        db.commit()
    # the daily closes behind the momentum component (the ranking only reads them)
    try:
        prices = refresh_prices(db, symbols)
    except Exception as exc:  # no prices today: the momentum of the last ones stays
        logger.warning("momentum_prices_failed", extra={"error": str(exc)[:200]})
        prices = {"error": str(exc)[:200]}
    return {"revalidated": revalidated, "symbols": len(symbols), "refreshed": refreshed, "prices": prices}


def _earnings(db: Session, settings: Settings) -> dict:
    symbols = db.execute(select(WatchlistItem.symbol).where(WatchlistItem.active.is_(True))).scalars().all()
    events = 0
    for symbol in symbols:
        events += refresh_earnings(db, symbol)
        db.commit()
    return {"symbols": len(symbols), "events": events}


def _backtest(db: Session, settings: Settings) -> dict:
    return run_backtest_cycle(db)


def _backup(db: Session, settings: Settings) -> dict:
    from app.services.backup import backup_database

    return backup_database(db.get_bind(), BASE_DIR / settings.BACKUP_DIR, settings.BACKUP_KEEP)


@dataclass(frozen=True)
class JobSpec:
    name: str
    fn: Callable[[Session, Settings], dict]
    lock_group: str
    ttl_seconds: int
    description: str


JOBS: dict[str, JobSpec] = {
    spec.name: spec
    for spec in (
        JobSpec("reddit", _reddit_pipeline, "reddit", 1800, "Reddit ingestion + ticker extraction + aggregates"),
        JobSpec("ingest", _ingest, "reddit", 900, "Reddit ingestion only"),
        JobSpec("process", _process, "reddit", 1800, "Ticker extraction + aggregates only"),
        JobSpec("apewisdom", _apewisdom, "reddit", 900, "ApeWisdom: mentions across Reddit in the past 24 hours"),
        JobSpec("ranking", _ranking, "ranking", 1800, "Score calculation"),
        JobSpec("fundamentals", _fundamentals, "fundamentals", 3600,
                "Ticker re-validation + yfinance fundamentals + daily prices (momentum)"),
        JobSpec("earnings", _earnings, "earnings", 1800, "Earnings calendar for the watchlist"),
        JobSpec("backtest", _backtest, "backtest", 3600, "Signal capture + returns"),
        JobSpec("backup", _backup, "backup", 1800, "Daily database copy (VACUUM INTO), keeps the last N"),
    )
}

_process_locks: dict[str, threading.Lock] = {group: threading.Lock() for group in {s.lock_group for s in JOBS.values()}}


class JobBusyError(RuntimeError):
    pass


def _acquire_kv_lock(db: Session, group: str, ttl_seconds: int) -> bool:
    key = f"job_lock:{group}"
    payload = kv.get_json(db, key) or {}
    try:
        expires_at = datetime.fromisoformat(payload["expires_at"])
        if expires_at > _now():
            return False
    except (KeyError, TypeError, ValueError):
        pass
    kv.set_json(db, key, {"expires_at": (_now() + timedelta(seconds=ttl_seconds)).isoformat()})
    db.commit()
    return True


def last_run(db: Session, name: str) -> dict | None:
    return kv.get_json(db, f"job_last:{name}")


def run_job(name: str, raise_if_busy: bool = False) -> dict[str, Any]:
    """Rulează jobul sincron. Întoarce {"status": ok|error|skipped, ...}."""
    spec = JOBS[name]
    settings = get_settings()
    process_lock = _process_locks[spec.lock_group]
    if not process_lock.acquire(blocking=False):
        if raise_if_busy:
            raise JobBusyError(name)
        return {"status": "skipped", "reason": "already_running"}

    started = _now()
    try:
        with SessionLocal() as db:
            if not _acquire_kv_lock(db, spec.lock_group, spec.ttl_seconds):
                if raise_if_busy:
                    raise JobBusyError(name)
                logger.info("job_lock_skip", extra={"job": name})
                return {"status": "skipped", "reason": "locked"}
            try:
                stats = spec.fn(db, settings) or {}
                db.commit()
                result = {"status": "ok", "run_at": started.isoformat(),
                          "duration_sec": round((_now() - started).total_seconds(), 1), "stats": stats}
            except Exception as exc:
                db.rollback()
                logger.exception("job_failed", extra={"job": name})
                result = {"status": "error", "run_at": started.isoformat(),
                          "duration_sec": round((_now() - started).total_seconds(), 1), "error": str(exc)[:500]}
            kv.set_json(db, f"job_last:{name}", result)
            kv.delete(db, f"job_lock:{spec.lock_group}")
            db.commit()
            return result
    finally:
        process_lock.release()
