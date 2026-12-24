import json
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest
from sqlalchemy import func, select

from app.core.config import Settings
from app.db.models import EarningsEvent, FundamentalsSnapshot, SubredditConfig, Ticker
from app.services import finance_provider as fp
from app.services import runtime_settings as rs
from app.tasks.scheduler import first_run_time

INFO = {
    "regularMarketPrice": 100.0,
    "targetMeanPrice": 130.0,
    "targetHighPrice": 160.0,
    "targetLowPrice": 90.0,
    "recommendationKey": "buy",
    "recommendationMean": 1.8,
    "numberOfAnalystOpinions": 25,
    "sector": "Technology",
    # earningsGrowth lipsește intenționat (ca la multe small caps)
}


@pytest.fixture(autouse=True)
def _known_ticker(request):
    """Snapshots and earnings rows reference tickers (foreign keys enforced since WP-01)."""
    if "db_session" in request.fixturenames:
        db = request.getfixturevalue("db_session")
        db.add(Ticker(symbol="XYZ"))
        db.commit()


def test_fundamentals_fetched_once_per_day_even_with_missing_fields(monkeypatch, db_session):
    calls = []
    monkeypatch.setattr(fp, "fetch_info", lambda s, ttl_seconds=0: calls.append(s) or INFO)

    first = fp.get_ratios_and_financials(db_session, "XYZ")
    db_session.commit()
    second = fp.get_ratios_and_financials(db_session, "XYZ")
    assert calls == ["XYZ"]  # înainte: re-fetch la fiecare apel pentru că earnings_growth lipsea
    assert first["target_mean_price"] == second["target_mean_price"] == 130.0
    assert db_session.scalar(select(func.count()).select_from(FundamentalsSnapshot)) == 1

    forecast = fp.analyst_forecast(second)
    assert forecast["target_high"] == 160.0 and forecast["recommendation_key"] == "buy"


def test_stale_snapshot_is_updated_in_place_same_day(monkeypatch, db_session):
    monkeypatch.setattr(fp, "fetch_info", lambda s, ttl_seconds=0: INFO)
    fp.get_ratios_and_financials(db_session, "XYZ")
    snap = db_session.execute(select(FundamentalsSnapshot)).scalars().one()
    stale = (datetime.now(tz=timezone.utc) - timedelta(hours=30)).isoformat()
    snap.notes_json = json.dumps({"fetched_at": stale})
    db_session.commit()

    fp.get_ratios_and_financials(db_session, "XYZ")
    db_session.commit()
    assert db_session.scalar(select(func.count()).select_from(FundamentalsSnapshot)) == 1


def test_network_failure_keeps_old_snapshot(monkeypatch, db_session):
    monkeypatch.setattr(fp, "fetch_info", lambda s, ttl_seconds=0: INFO)
    fp.get_ratios_and_financials(db_session, "XYZ")
    snap = db_session.execute(select(FundamentalsSnapshot)).scalars().one()
    snap.notes_json = json.dumps({"fetched_at": "2020-01-01T00:00:00+00:00"})
    db_session.commit()

    def boom(symbol, ttl_seconds=0):
        raise RuntimeError("down")

    monkeypatch.setattr(fp, "fetch_info", boom)
    data = fp.get_ratios_and_financials(db_session, "XYZ")
    assert data["target_mean_price"] == 130.0


def test_earnings_upsert_no_duplicates(monkeypatch, db_session):
    index = pd.DatetimeIndex([pd.Timestamp("2026-07-30 16:00", tz="America/New_York")], name="Earnings Date")
    frame = pd.DataFrame({"EPS Estimate": [1.2], "Reported EPS": [float("nan")]}, index=index)

    class FakeTicker:
        def __init__(self, symbol):
            pass

        def get_earnings_dates(self, limit=8):
            return frame

    monkeypatch.setattr(fp.yf, "Ticker", FakeTicker)
    assert fp.refresh_earnings(db_session, "XYZ") == 1
    assert fp.refresh_earnings(db_session, "XYZ") == 1
    db_session.commit()
    rows = db_session.execute(select(EarningsEvent)).scalars().all()
    assert len(rows) == 1
    assert rows[0].earnings_date == date(2026, 7, 30)
    assert rows[0].eps_estimate == 1.2 and rows[0].eps_reported is None


@pytest.mark.parametrize("info, peg", [
    ({"trailingPegRatio": 1.45}, 1.45),
    ({"pegRatio": None, "trailingPegRatio": "1.45"}, 1.45),
    ({"pegRatio": float("nan"), "trailingPegRatio": 1.45}, 1.45),
    ({"pegRatio": 0.9, "trailingPegRatio": 1.45}, 0.9),
    ({"pegRatio": 0.0, "trailingPegRatio": 1.45}, 0.0),
    ({}, None),
])
def test_peg_falls_back_to_the_trailing_ratio(info, peg):
    """D-07: Yahoo often leaves pegRatio out and fills only trailingPegRatio."""
    assert fp.metrics_from_info(info)["peg"] == peg


def test_runtime_settings_roundtrip(db_session):
    settings = Settings(_env_file=None, SUBREDDITS="stocks,wallstreetbets,Stocks")
    config = rs.load_scoring_config(db_session, settings)
    assert config.weight_future == settings.SCORE_WEIGHT_FUNDAMENTAL

    rs.save_scoring_weights(db_session, 0.5, 0.2, 0.3)
    rs.save_microcap_threshold(db_session, 1e9)
    rs.save_reddit_sorts(db_session, ["new", "bogus", "hot"])
    db_session.commit()

    config = rs.load_scoring_config(db_session, settings)
    assert config.weights == {"trend": 0.5, "sentiment": 0.2, "future": 0.3, "momentum": 0.0,
                              "revisions": 0.0, "quality": 0.0, "insider": 0.0}
    assert config.microcap_threshold == 1e9
    assert rs.get_reddit_sorts(db_session, settings) == ["new", "hot"]

    assert rs.get_active_subreddits(db_session, settings) == ["stocks", "wallstreetbets"]
    rs.save_subreddits(db_session, [{"subreddit": "r/stocks", "enabled": True, "weight": 2}])
    db_session.flush()
    assert db_session.get(SubredditConfig, "wallstreetbets").enabled is False
    assert rs.get_active_subreddits(db_session, settings) == ["stocks"]

    with pytest.raises(ValueError):
        rs.save_reddit_sorts(db_session, ["bogus"])


def test_first_run_time_runs_overdue_jobs_at_startup():
    now = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)
    slot = now + timedelta(seconds=45)
    day = timedelta(hours=24)
    assert first_run_time(None, day, now, slot) == slot
    assert first_run_time({"run_at": (now - timedelta(days=3)).isoformat()}, day, now, slot) == slot
    recent = now - timedelta(hours=2)
    assert first_run_time({"run_at": recent.isoformat()}, day, now, slot) == recent + day
