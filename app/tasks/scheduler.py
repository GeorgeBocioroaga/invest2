"""APScheduler: rulează joburile periodic, câte unul odată (SQLite are un singur writer)."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal
from app.tasks.jobs import last_run, run_job

logger = logging.getLogger(__name__)

# Ordinea contează la pornire: întâi datele Reddit, apoi scorurile; alertele după datele pe care le citesc
STARTUP_ORDER = ("reddit", "apewisdom", "ranking", "fundamentals", "earnings", "alerts", "backtest", "backup")
STARTUP_STAGGER = timedelta(seconds=45)


def job_intervals(settings: Settings) -> dict[str, timedelta]:
    return {
        "reddit": timedelta(minutes=settings.INGEST_INTERVAL_MIN),
        "apewisdom": timedelta(minutes=settings.INGEST_INTERVAL_MIN),
        "ranking": timedelta(minutes=settings.RANKING_INTERVAL_MIN),
        "fundamentals": timedelta(hours=settings.FUNDAMENTALS_INTERVAL_HOURS),
        "earnings": timedelta(hours=settings.EARNINGS_INTERVAL_HOURS),
        "alerts": timedelta(minutes=settings.ALERTS_INTERVAL_MIN),
        "backtest": timedelta(hours=settings.BACKTEST_INTERVAL_HOURS),
        "backup": timedelta(hours=24),
    }


def first_run_time(last: dict | None, interval: timedelta, now: datetime, startup_slot: datetime) -> datetime:
    """Prima rulare după pornire: la `last + interval` dacă e în viitor, altfel imediat (slot de pornire).

    Fără asta, joburile zilnice nu rulează niciodată dacă aplicația e repornită mai des de 24h.
    """
    try:
        last_at = datetime.fromisoformat((last or {})["run_at"])
    except (KeyError, TypeError, ValueError):
        return startup_slot
    if last_at.tzinfo is None:
        last_at = last_at.replace(tzinfo=timezone.utc)
    due = last_at + interval
    return due if due > startup_slot else startup_slot


def start_scheduler(app) -> None:
    settings = get_settings()
    if not settings.SCHEDULER_ENABLED:
        logger.info("scheduler_disabled")
        return

    scheduler = BackgroundScheduler(
        timezone="UTC",
        executors={"default": ThreadPoolExecutor(max_workers=1)},
        job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 3600},
    )
    now = datetime.now(tz=timezone.utc)
    intervals = job_intervals(settings)
    with SessionLocal() as db:
        for index, name in enumerate(STARTUP_ORDER):
            slot = now + STARTUP_STAGGER * (index + 1)
            next_run = first_run_time(last_run(db, name), intervals[name], now, slot)
            scheduler.add_job(
                run_job,
                trigger="interval",
                seconds=intervals[name].total_seconds(),
                next_run_time=next_run,
                args=[name],
                id=f"{name}_job",
                replace_existing=True,
            )
            logger.info("job_scheduled", extra={"job": name, "next_run": next_run.isoformat()})

    scheduler.start()
    app.state.scheduler = scheduler


def shutdown_scheduler(app) -> None:
    scheduler = getattr(app.state, "scheduler", None)
    if scheduler:
        scheduler.shutdown(wait=False)
