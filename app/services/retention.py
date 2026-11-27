"""Data retention (WP-01, defect F-14). Runs before the daily backup (so the copy is compact) and on demand with
`python -m app.cli compact`.

- score_snapshots: the ranking writes one row per symbol every hour (~3,600 a day, each with a large explanation
  JSON). Days older than `keep_hourly_days` keep only the last snapshot per symbol and day: the daily history the
  backtest, the charts and the movers read stays complete; only the intraday rows go.
- analysis_run_stages: the outputs of the expensive stages, kept so a run can be resumed. Once a run has finished
  longer than `keep_days` ago nobody resumes it, and its result is already in company_analyses. The runs themselves
  stay (they are the history on /admin/status).
- PRAGMA optimize at the end (SQLite refreshes the statistics the query planner uses, where they are stale).
"""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.models import AnalysisRun, AnalysisRunStage, ScoreSnapshot

logger = logging.getLogger(__name__)

ACTIVE_RUN_STATUSES = ("queued", "running", "cancelling")


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


def _day_start(moment: datetime, days_back: int) -> datetime:
    """Midnight UTC `days_back` days before `moment`: whole days are compacted, never half of one."""
    day = moment.astimezone(timezone.utc).date() - timedelta(days=days_back)
    return datetime.combine(day, time.min, tzinfo=timezone.utc)


def compact_score_snapshots(db: Session, keep_hourly_days: int = 14, now: datetime | None = None) -> dict[str, Any]:
    """Keeps the last snapshot per (symbol, day) before the cutoff day; returns {"deleted", "before"}."""
    cutoff = _day_start(now or _now(), keep_hourly_days)
    rank = func.row_number().over(
        partition_by=(ScoreSnapshot.symbol, func.date(ScoreSnapshot.as_of_ts)),
        order_by=(ScoreSnapshot.as_of_ts.desc(), ScoreSnapshot.id.desc()),
    ).label("rank")
    ranked = select(ScoreSnapshot.id, rank).where(ScoreSnapshot.as_of_ts < cutoff).subquery()
    doomed = select(ranked.c.id).where(ranked.c.rank > 1)
    result = db.execute(delete(ScoreSnapshot).where(ScoreSnapshot.id.in_(doomed))
                        .execution_options(synchronize_session=False))
    db.commit()
    deleted = int(result.rowcount or 0)
    if deleted:
        logger.info("score_snapshots_compacted", extra={"deleted": deleted, "before": cutoff.date().isoformat()})
    return {"deleted": deleted, "before": cutoff.date().isoformat()}


def prune_old_runs(db: Session, keep_days: int = 30, now: datetime | None = None) -> dict[str, Any]:
    """Drops the stage outputs of runs that finished (any final status) more than `keep_days` ago."""
    cutoff = (now or _now()) - timedelta(days=keep_days)
    finished = func.coalesce(AnalysisRun.finished_at, AnalysisRun.created_at)
    old_runs = select(AnalysisRun.id).where(AnalysisRun.status.not_in(ACTIVE_RUN_STATUSES), finished < cutoff)
    result = db.execute(delete(AnalysisRunStage).where(AnalysisRunStage.run_id.in_(old_runs))
                        .execution_options(synchronize_session=False))
    db.commit()
    return {"stages_deleted": int(result.rowcount or 0), "before": cutoff.date().isoformat()}


def optimize(db: Session) -> None:
    if db.get_bind().dialect.name == "sqlite":
        db.connection().exec_driver_sql("PRAGMA optimize")
        db.commit()


def run_retention(db: Session, keep_hourly_days: int = 14, keep_run_stage_days: int = 30,
                  now: datetime | None = None) -> dict[str, Any]:
    stats = {"score_snapshots": compact_score_snapshots(db, keep_hourly_days, now),
             "analysis_runs": prune_old_runs(db, keep_run_stage_days, now)}
    optimize(db)
    return stats

