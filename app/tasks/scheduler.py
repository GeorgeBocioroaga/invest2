from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import SettingsKV, Ticker, WatchlistItem
from app.db.session import SessionLocal
from app.services.aggregations import compute_daily_aggs, process_posts
from app.services.backtest import run_backtest_cycle
from app.services.finance_provider import get_earnings_calendar, get_ratios_and_financials
from app.services.ranking import rank_all
from app.services.reddit_ingest import ingest_all_subreddits

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


def _get_kv(db: Session, key: str) -> SettingsKV | None:
    return db.get(SettingsKV, key)


def _set_kv(db: Session, key: str, value: dict | str) -> None:
    payload = value if isinstance(value, str) else json.dumps(value)
    row = _get_kv(db, key)
    if row:
        row.value = payload
        row.updated_at = _now()
    else:
        db.add(SettingsKV(key=key, value=payload, updated_at=_now()))


def _acquire_lock(db: Session, name: str, ttl_seconds: int) -> bool:
    key = f"job_lock:{name}"
    now = _now()
    row = _get_kv(db, key)
    if row:
        try:
            payload = json.loads(row.value)
            expires_at = datetime.fromisoformat(payload.get("expires_at"))
            if expires_at > now:
                return False
        except Exception:
            pass
    lock_payload = {"expires_at": (now + timedelta(seconds=ttl_seconds)).isoformat()}
    _set_kv(db, key, lock_payload)
    return True


def _record_last_run(db: Session, name: str, status: str, stats: dict | None = None) -> None:
    payload = {"status": status, "run_at": _now().isoformat(), "stats": stats or {}}
    _set_kv(db, f"job_last:{name}", payload)


def _job_wrapper(name: str, fn, ttl_seconds: int = 300) -> None:
    with SessionLocal() as db:
        if not _acquire_lock(db, name, ttl_seconds):
            logger.info("job_lock_skip", extra={"job": name})
            return
        try:
            stats = fn(db)
            _record_last_run(db, name, "ok", stats if isinstance(stats, dict) else {})
            db.commit()
        except Exception as exc:
            logger.error("job_failed", extra={"job": name, "error": str(exc)})
            _record_last_run(db, name, "error", {"error": str(exc)})
            db.rollback()


def _ingest_job(db: Session):
    settings = get_settings()
    return ingest_all_subreddits(db, settings)


def _process_job(db: Session):
    settings = get_settings()
    stats_posts = process_posts(db, settings)
    stats_aggs = compute_daily_aggs(db)
    return {"process": stats_posts, "aggregations": stats_aggs}


def _fundamentals_job(db: Session):
    settings = get_settings()
    symbols = [t.symbol for t in db.execute(select(Ticker)).scalars().all()]
    results = []
    for symbol in symbols:
        results.append({"symbol": symbol, "metrics": get_ratios_and_financials(db, symbol)})
    return {"fundamentals": results}


def _ranking_job(db: Session):
    settings = get_settings()
    results = rank_all(db, settings)
    return {"rank": results}


def _earnings_job(db: Session):
    settings = get_settings()
    symbols = [w.symbol for w in db.execute(select(WatchlistItem).where(WatchlistItem.active.is_(True))).scalars().all()]
    results = []
    for symbol in symbols:
        results.append({"symbol": symbol, "events": get_earnings_calendar(db, symbol)})
    return {"earnings": results}


def _backtest_job(db: Session):
    return run_backtest_cycle(db)


def start_scheduler(app) -> None:
    settings = get_settings()
    if not settings.SCHEDULER_ENABLED:
        logger.info("scheduler_disabled")
        return

    scheduler = BackgroundScheduler(
        timezone="UTC",
        executors={"default": ThreadPoolExecutor(max_workers=4)},
        job_defaults={"coalesce": True, "max_instances": 1},
    )

    scheduler.add_job(
        lambda: _job_wrapper("ingest", _ingest_job, ttl_seconds=300),
        trigger="interval",
        minutes=settings.INGEST_INTERVAL_MIN,
        id="ingest_job",
        replace_existing=True,
    )

    scheduler.add_job(
        lambda: _job_wrapper("process", _process_job, ttl_seconds=300),
        trigger="interval",
        minutes=settings.INGEST_INTERVAL_MIN,
        id="process_job",
        replace_existing=True,
    )

    scheduler.add_job(
        lambda: _job_wrapper("fundamentals", _fundamentals_job, ttl_seconds=900),
        trigger="interval",
        hours=settings.FUNDAMENTALS_INTERVAL_HOURS,
        id="fundamentals_job",
        replace_existing=True,
    )

    scheduler.add_job(
        lambda: _job_wrapper("ranking", _ranking_job, ttl_seconds=300),
        trigger="interval",
        minutes=settings.RANKING_INTERVAL_MIN,
        id="ranking_job",
        replace_existing=True,
    )

    scheduler.add_job(
        lambda: _job_wrapper("earnings", _earnings_job, ttl_seconds=900),
        trigger="interval",
        hours=settings.EARNINGS_INTERVAL_HOURS,
        id="earnings_job",
        replace_existing=True,
    )

    scheduler.add_job(
        lambda: _job_wrapper("backtest", _backtest_job, ttl_seconds=1800),
        trigger="interval",
        hours=settings.BACKTEST_INTERVAL_HOURS,
        id="backtest_job",
        replace_existing=True,
    )

    scheduler.start()
    app.state.scheduler = scheduler


def shutdown_scheduler(app) -> None:
    scheduler = getattr(app.state, "scheduler", None)
    if scheduler:
        scheduler.shutdown(wait=False)
