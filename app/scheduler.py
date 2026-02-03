from __future__ import annotations

import logging

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.services.finance import refresh_tickers
from app.services.reddit_ingest import ingest_all_subreddits

logger = logging.getLogger(__name__)


def _reddit_job() -> None:
    settings = get_settings()
    with SessionLocal() as db:
        ingest_all_subreddits(db, settings)


def _finance_job() -> None:
    with SessionLocal() as db:
        refresh_tickers(db)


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

    if settings.JOB_REDDIT_ENABLED:
        interval_min = settings.INGEST_INTERVAL_MIN or settings.JOB_REDDIT_INTERVAL_MINUTES
        scheduler.add_job(
            _reddit_job,
            trigger="interval",
            minutes=interval_min,
            id="reddit_ingest",
            replace_existing=True,
        )
        logger.info("scheduler_reddit_enabled")
    else:
        logger.info("scheduler_reddit_disabled")

    if settings.JOB_FINANCE_ENABLED:
        scheduler.add_job(
            _finance_job,
            trigger="interval",
            minutes=settings.JOB_FINANCE_INTERVAL_MINUTES,
            id="finance_refresh",
            replace_existing=True,
        )
        logger.info("scheduler_finance_enabled")
    else:
        logger.info("scheduler_finance_disabled")

    scheduler.start()
    app.state.scheduler = scheduler


def shutdown_scheduler(app) -> None:
    scheduler = getattr(app.state, "scheduler", None)
    if scheduler:
        scheduler.shutdown(wait=False)
