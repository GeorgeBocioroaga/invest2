"""Retention (WP-01, defect F-14): hourly score snapshots compacted to one per symbol and day after 14 days,
the stage outputs of old finished analysis runs pruned."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.db.models import AnalysisRun, AnalysisRunStage, ScoreSnapshot, Ticker
from app.services import retention

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)


def _snapshots(db, symbol, day, hours, base_score=10.0):
    for h in hours:
        db.add(ScoreSnapshot(symbol=symbol, as_of_ts=day.replace(hour=h, minute=5), total_score=base_score + h))


def test_compaction_keeps_the_last_snapshot_of_old_days_and_all_recent_ones(db_session):
    db_session.add_all([Ticker(symbol="MU"), Ticker(symbol="NVDA")])
    old_day = NOW - timedelta(days=20)
    yesterday = NOW - timedelta(days=1)
    _snapshots(db_session, "MU", old_day, [1, 2, 3, 4, 5])
    _snapshots(db_session, "MU", yesterday, [1, 2, 3, 4, 5])
    _snapshots(db_session, "NVDA", old_day, [7, 9])
    db_session.commit()

    stats = retention.compact_score_snapshots(db_session, keep_hourly_days=14, now=NOW)

    assert stats["deleted"] == 4 + 1
    rows = db_session.execute(select(ScoreSnapshot.symbol, ScoreSnapshot.as_of_ts, ScoreSnapshot.total_score)
                              .order_by(ScoreSnapshot.symbol, ScoreSnapshot.as_of_ts)).all()
    old_mu = [r for r in rows if r.symbol == "MU" and r.as_of_ts.date() == old_day.date()]
    assert [r.total_score for r in old_mu] == [15.0]  # the latest of that day (05:05)
    assert len([r for r in rows if r.symbol == "MU" and r.as_of_ts.date() == yesterday.date()]) == 5
    assert [r.total_score for r in rows if r.symbol == "NVDA"] == [19.0]
    # idempotent
    assert retention.compact_score_snapshots(db_session, keep_hourly_days=14, now=NOW)["deleted"] == 0


def test_compaction_does_not_split_the_boundary_day(db_session):
    db_session.add(Ticker(symbol="MU"))
    boundary = NOW - timedelta(days=14)  # 13 Nov: the first day kept hourly
    _snapshots(db_session, "MU", boundary, [0, 23])
    db_session.commit()
    assert retention.compact_score_snapshots(db_session, keep_hourly_days=14, now=NOW)["deleted"] == 0


def _run(db, run_id, status, finished_days_ago):
    finished = NOW - timedelta(days=finished_days_ago) if finished_days_ago is not None else None
    db.add(AnalysisRun(id=run_id, symbol="MU", status=status, created_at=NOW - timedelta(days=100),
                       finished_at=finished))
    db.add(AnalysisRunStage(run_id=run_id, stage="report", finished_at=NOW, data_json="{}"))


def test_prune_old_runs_drops_the_stages_of_old_finished_runs_only(db_session):
    _run(db_session, 1, "done", 40)           # old and done → stages dropped
    _run(db_session, 2, "interrupted", 40)    # old, resumable, but nobody resumes after 30 days → dropped
    _run(db_session, 3, "done", 5)            # recent → kept
    _run(db_session, 4, "running", None)      # active → kept
    _run(db_session, 5, "queued", None)
    db_session.commit()

    stats = retention.prune_old_runs(db_session, keep_days=30, now=NOW)

    assert stats["stages_deleted"] == 2
    left = set(db_session.execute(select(AnalysisRunStage.run_id)).scalars())
    assert left == {3, 4, 5}
    assert db_session.get(AnalysisRun, 1) is not None  # the run itself stays in the history


def test_run_retention_reports_both_steps(db_session):
    db_session.add(Ticker(symbol="MU"))
    _snapshots(db_session, "MU", NOW - timedelta(days=30), [1, 2])
    db_session.commit()
    stats = retention.run_retention(db_session, now=NOW)
    assert stats["score_snapshots"]["deleted"] == 1
    assert stats["analysis_runs"]["stages_deleted"] == 0


def test_every_job_description_has_a_romanian_translation():
    from app.core.i18n import catalog
    from app.tasks.jobs import JOBS

    missing = [spec.description for spec in JOBS.values() if spec.description not in catalog("ro")]
    assert missing == []


def test_compact_is_a_cli_job_and_runs_in_the_backup_group():
    from app.tasks.jobs import JOBS

    assert JOBS["compact"].lock_group == JOBS["backup"].lock_group == "backup"
