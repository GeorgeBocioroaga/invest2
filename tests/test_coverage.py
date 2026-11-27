"""ING-04: data coverage per day, the gaps, and the stale-data warning on the dashboard."""

from datetime import date, datetime, timedelta, timezone

from app.db.models import ScoreSnapshot, SocialPost, Ticker
from app.services.coverage import daily_coverage, gaps, latest_post_age_hours


def test_gaps_are_runs_of_consecutive_empty_days():
    days = [f"2026-11-{d:02d}" for d in range(1, 9)]
    counts = {"2026-11-01": 3, "2026-11-04": 1, "2026-11-08": 2}
    assert gaps(days, counts) == [
        {"start": "2026-11-02", "end": "2026-11-03", "days": 2},
        {"start": "2026-11-05", "end": "2026-11-07", "days": 3},
    ]
    assert gaps(days, {d: 1 for d in days}) == []


def _post(i: int, when: datetime) -> SocialPost:
    return SocialPost(source_id=f"t3_{i}", source="reddit_rss", subreddit="stocks", title="t", body="", author="a",
                      created_utc=when, url="https://reddit.com/x", permalink="https://reddit.com/x")


def test_daily_coverage_counts_posts_and_scores_per_day(db_session):
    today = date(2026, 11, 22)
    noon = lambda d: datetime(d.year, d.month, d.day, 12, tzinfo=timezone.utc)  # noqa: E731
    db_session.add_all([_post(1, noon(today)), _post(2, noon(today)), _post(3, noon(today - timedelta(days=3)))])
    db_session.add(Ticker(symbol="MU"))
    db_session.add(ScoreSnapshot(symbol="MU", as_of_ts=noon(today - timedelta(days=1)), total_score=50))
    db_session.commit()
    cov = daily_coverage(db_session, days=5, today=today)
    assert [d["posts"] for d in cov["days"]] == [0, 1, 0, 0, 2]
    assert [d["scores"] for d in cov["days"]] == [0, 0, 0, 1, 0]
    assert cov["covered"] == {"posts": 2, "scores": 1, "ape": 0}
    assert cov["gaps"]["posts"] == [{"start": "2026-11-18", "end": "2026-11-18", "days": 1},
                                    {"start": "2026-11-20", "end": "2026-11-21", "days": 2}]
    assert cov["max_posts"] == 2 and cov["newest_post"].date() == today
    assert round(latest_post_age_hours(db_session, now=noon(today) + timedelta(hours=6))) == 6


def test_dashboard_warns_when_the_newest_post_is_old(db_session, monkeypatch):
    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import app

    db_session.add(_post(9, datetime.now(tz=timezone.utc) - timedelta(days=5)))
    db_session.commit()
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        client = TestClient(app)
        assert "stale-note" in client.get("/").text
        db_session.add(_post(10, datetime.now(tz=timezone.utc)))
        db_session.commit()
        assert "stale-note" not in client.get("/").text
        assert 'id="coverage"' in client.get("/admin/status").text
    finally:
        app.dependency_overrides.clear()
