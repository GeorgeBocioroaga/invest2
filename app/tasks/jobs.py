"""Registrul joburilor: aceleași funcții pentru scheduler, endpoint-urile /admin și CLI.

Every run goes through `run_job()`, which:
- takes a lock (in the process + in settings_kv, so the CLI and the server never run a group at once); the
  settings_kv lock is taken atomically in a short transaction of its own (job_locks.py)
- runs the job with its own session, so no session stays open around the lock for the whole job
- saves the result in `job_last:{name}` (shown on /admin/status) and releases the lock in short sessions at the end
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import BASE_DIR, Settings, get_settings
from app.db import kv
from app.db.models import Ticker
from app.db.session import engine
from app.services.aggregations import compute_daily_aggs, process_posts
from app.services.alerts import run_alerts, tracked_symbols
from app.services.backtest import run_backtest_cycle
from app.services.finance_provider import get_ratios_and_financials, refresh_earnings
from app.services.insider_scoring import warm_insider_cache
from app.services.momentum import refresh_prices
from app.services.ranking import ape_rank_limit, candidate_symbols, rank_all, top_ranked_symbols
from app.services.reddit_ingest import ingest_all_subreddits
from app.services.thesis import ensure_ticker
from app.services.thesis_desk import journal_symbols
from app.services.ticker_validator import revalidate_tickers, verify_ticker
from app.tasks.job_locks import acquire_kv_lock as _acquire_kv_lock
from app.tasks.job_locks import pid_alive  # noqa: F401 - re-exported
from app.tasks.job_locks import release_kv_lock as _release_kv_lock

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


def _followed_tickers(db: Session) -> list[str]:
    """The companies of the alerts and of the decision journal that Yahoo knows. One never validated (added by a thesis,
    or only analysed) is validated here; its rows need the `tickers` one (foreign keys)."""
    found = []
    for symbol in sorted({*tracked_symbols(db), *journal_symbols(db)}):
        ensure_ticker(db, symbol)
        db.commit()
        if verify_ticker(db, symbol)[0]:
            found.append(symbol)
        db.commit()
    return found


def _refresh_insiders(db: Session, settings: Settings) -> dict:
    """The Form 4 filings behind the insider factor (the ranking only reads them from disk): the companies of the
    alerts and the top of the ranking."""
    symbols = [*tracked_symbols(db), *top_ranked_symbols(db, settings.INSIDER_REFRESH_TOP, settings.RANKING_LOOKBACK_DAYS)]
    db.commit()  # no transaction stays open during the requests to the SEC
    try:
        return warm_insider_cache(symbols, settings.SEC_CONTACT_EMAIL)
    except Exception as exc:  # the filings already on disk stay usable
        logger.warning("insider_refresh_failed", extra={"error": str(exc)[:200]})
        return {"error": str(exc)[:200]}


def _fundamentals(db: Session, settings: Settings) -> dict:
    revalidated = revalidate_tickers(db, only_suspicious=True)
    db.commit()
    # a followed company may not be ranked, but its targets, rules and journal need fresh numbers too
    symbols = sorted({*candidate_symbols(db, settings.RANKING_LOOKBACK_DAYS, ape_rank_limit(settings)),
                      *_followed_tickers(db)})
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
    return {"revalidated": revalidated, "symbols": len(symbols), "refreshed": refreshed, "prices": prices,
            "insiders": _refresh_insiders(db, settings)}


def _earnings(db: Session, settings: Settings) -> dict:
    symbols = list(db.execute(select(Ticker.symbol).where(Ticker.symbol.in_(tracked_symbols(db)))
                              .order_by(Ticker.symbol)).scalars())
    events = 0
    for symbol in symbols:
        events += refresh_earnings(db, symbol)
        db.commit()
    return {"symbols": len(symbols), "events": events}


def _alerts(db: Session, settings: Settings) -> dict:
    return run_alerts(db, settings)


def _backtest(db: Session, settings: Settings) -> dict:
    return run_backtest_cycle(db)


def _compact(db: Session, settings: Settings) -> dict:
    from app.services.retention import run_retention

    return run_retention(db, keep_hourly_days=settings.RETENTION_HOURLY_SCORE_DAYS,
                         keep_run_stage_days=settings.RETENTION_RUN_STAGE_DAYS)


def _backup(db: Session, settings: Settings) -> dict:
    from app.services.backup import backup_database

    retention = _compact(db, settings)  # first, so the copy is compact too
    db.commit()
    return {**backup_database(db.get_bind(), BASE_DIR / settings.BACKUP_DIR, settings.BACKUP_KEEP),
            "retention": retention}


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
                "Ticker re-validation + yfinance fundamentals + daily prices (momentum) + SEC Form 4 (insiders)"),
        JobSpec("earnings", _earnings, "earnings", 1800, "Earnings calendar for the followed companies"),
        JobSpec("alerts", _alerts, "alerts", 1800,
                "Alerts: SEC filings, insiders, thresholds, earnings, target prices, revisions, hype (no AI)"),
        JobSpec("backtest", _backtest, "backtest", 3600, "Signal capture + returns"),
        JobSpec("backup", _backup, "backup", 1800,
                "Retention (old hourly scores to one a day), then the daily database copy (VACUUM INTO), keeps the last N"),
        JobSpec("compact", _compact, "backup", 1800,
                "Retention only: old hourly scores to one a day, old analysis stage outputs dropped"),
    )
}

_process_locks: dict[str, threading.Lock] = {group: threading.Lock() for group in {s.lock_group for s in JOBS.values()}}


class JobBusyError(RuntimeError):
    pass


def group_busy(group: str) -> bool:
    """A job of this lock group runs in this process now (the scheduler's, the CLI's or one started from a page)."""
    lock = _process_locks.get(group)
    return bool(lock and lock.locked())


def last_run(db: Session, name: str) -> dict | None:
    return kv.get_json(db, f"job_last:{name}")


def _session(bind) -> Session:
    return Session(bind=bind, autoflush=False, expire_on_commit=False)


def _execute(spec: JobSpec, settings: Settings, bind, started: datetime) -> dict[str, Any]:
    with _session(bind) as db:
        try:
            stats = spec.fn(db, settings) or {}
            db.commit()
            return {"status": "ok", "run_at": started.isoformat(),
                    "duration_sec": round((_now() - started).total_seconds(), 1), "stats": stats}
        except Exception as exc:
            db.rollback()
            logger.exception("job_failed", extra={"job": spec.name})
            return {"status": "error", "run_at": started.isoformat(),
                    "duration_sec": round((_now() - started).total_seconds(), 1), "error": str(exc)[:500]}


def _save_last(bind, name: str, result: dict[str, Any]) -> None:
    try:
        with _session(bind) as db:
            kv.set_json(db, f"job_last:{name}", result)
            db.commit()
    except Exception:
        logger.exception("job_last_not_saved", extra={"job": name})


def run_job(name: str, raise_if_busy: bool = False, bind=None) -> dict[str, Any]:
    """Runs the job synchronously. Returns {"status": ok|error|skipped, ...}. `bind`: another engine (tests)."""
    spec = JOBS[name]
    settings = get_settings()
    bind = bind if bind is not None else engine
    process_lock = _process_locks[spec.lock_group]
    if not process_lock.acquire(blocking=False):
        if raise_if_busy:
            raise JobBusyError(name)
        return {"status": "skipped", "reason": "already_running"}
    try:
        if not _acquire_kv_lock(bind, spec.lock_group, spec.ttl_seconds):
            if raise_if_busy:
                raise JobBusyError(name)
            logger.info("job_lock_skip", extra={"job": name})
            return {"status": "skipped", "reason": "locked"}
        started = _now()
        result: dict[str, Any] = {"status": "error", "run_at": started.isoformat(), "error": "interrupted"}
        try:
            result = _execute(spec, settings, bind, started)
        finally:
            _save_last(bind, name, result)
            _release_kv_lock(bind, spec.lock_group)
        return result
    finally:
        process_lock.release()
