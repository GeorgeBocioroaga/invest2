"""ING-06: the Arctic Shift import (aggregates, resume, boundary posts), the prices, and the historical backtest."""

import math
import random
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from app.db import kv
from app.db.models import DailyPrice, RedditHistoryDaily, SubredditDailyPosts, Ticker
from app.services import history_backtest, reddit_history


def _ts(day: date, hour: int = 12, minute: int = 0) -> int:
    return int(datetime(day.year, day.month, day.day, hour, minute, tzinfo=timezone.utc).timestamp())


class FakeApi:
    """Pages of posts in time order, `per_page` at a time; `after` inclusive like the real service."""

    def __init__(self, posts, per_page=3):
        self.posts, self.per_page, self.requests = sorted(posts, key=lambda p: p["created_utc"]), per_page, 0

    def posts_page(self, subreddit, after, before, limit=100):
        self.requests += 1
        rows = [p for p in self.posts if after <= p["created_utc"] < before]
        return rows[:self.per_page]


def test_import_counts_titles_once_and_resumes(db_session, monkeypatch):
    monkeypatch.setattr(reddit_history, "PAGE_LIMIT", 3)
    monkeypatch.setattr(reddit_history, "FLUSH_EVERY_PAGES", 1)
    day1, day2 = date(2025, 3, 3), date(2025, 3, 4)
    posts = [
        {"id": "a", "title": "Loading up on $NVDA", "created_utc": _ts(day1, 9), "score": 10},
        {"id": "b", "title": "NVDA and AMD earnings", "created_utc": _ts(day1, 10), "score": 5},
        {"id": "c", "title": "Is NOW a good time?", "created_utc": _ts(day1, 10), "score": 1},  # same second as b
        {"id": "d", "title": "AMD to the moon", "created_utc": _ts(day1, 10), "score": 2},  # same second again
        {"id": "e", "title": "Weekly thread", "created_utc": _ts(day2, 8), "score": 1},
    ]
    valid = {"NVDA", "AMD", "NOW"}
    stats = reddit_history.import_subreddit(db_session, FakeApi(posts), "stocks", day1, day2, valid)
    assert stats["posts"] == 5
    rows = {(r.date, r.symbol): r for r in db_session.query(RedditHistoryDaily).all()}
    assert rows[(day1, "NVDA")].posts == 2 and rows[(day1, "NVDA")].score_sum == 15
    assert rows[(day1, "AMD")].posts == 2
    assert (day1, "NOW") not in rows  # "NOW" without $ is the word
    totals = {r.date: r.posts for r in db_session.query(SubredditDailyPosts).all()}
    assert totals == {day1: 4, day2: 1}
    state = kv.get_json(db_session, "arctic_import:stocks")
    assert state["finished"] is True and state["posts"] == 5
    # the same range again: nothing is counted twice
    again = reddit_history.import_subreddit(db_session, FakeApi(posts), "stocks", day1, day2, valid)
    assert again.get("skipped") and db_session.query(RedditHistoryDaily).filter_by(symbol="NVDA").one().posts == 2


def test_import_prices_with_one_download_per_batch(db_session):
    calls = []
    index = pd.to_datetime(["2025-03-03", "2025-03-04"])

    def download(tickers, **kwargs):
        calls.append(tickers)
        names = tickers.split()
        columns = pd.MultiIndex.from_product([names, ["Close"]])
        return pd.DataFrame([[100.0 + i for i in range(len(names))], [101.0 + i for i in range(len(names))]],
                            index=index, columns=columns)

    result = reddit_history.import_prices(db_session, ["NVDA", "AMD"], date(2025, 3, 1), date(2025, 3, 5),
                                          batch=2, download=download)
    assert calls == ["SPY NVDA", "AMD"] and result["rows"] == 6
    assert db_session.get(DailyPrice, ("NVDA", date(2025, 3, 4))).close == 102.0


def _synthetic(db_session, weeks=40, symbols=24, signal=1.0):
    """Mentions every day; the more a stock is discussed, the better (signal > 0) its next weeks."""
    rng = random.Random(7)
    start = date(2025, 1, 6)  # a Monday
    days = [start + timedelta(days=i) for i in range(weeks * 7 + 40)]
    trading = [d for d in days if d.weekday() < 5]
    spy = [100.0 * (1.0005 ** i) for i in range(len(trading))]
    for i, d in enumerate(trading):
        db_session.add(DailyPrice(symbol="SPY", date=d, close=spy[i]))
    for k in range(symbols):
        symbol = f"S{k:02d}"
        db_session.add(Ticker(symbol=symbol, is_valid=True))
        level = 3 + k  # discussed more for higher k
        price = 50.0
        for i, d in enumerate(trading):
            price *= 1.0005 + signal * (k - symbols / 2) * 0.00008 + rng.uniform(-0.001, 0.001)
            db_session.add(DailyPrice(symbol=symbol, date=d, close=price))
        for d in days:
            db_session.add(RedditHistoryDaily(date=d, subreddit="stocks", symbol=symbol, posts=level,
                                              score_sum=level, sentiment_sum=0.1 * level))
    db_session.add(SubredditDailyPosts(date=start, subreddit="stocks", posts=1000))
    db_session.commit()


def test_backtest_finds_a_planted_signal(db_session):
    _synthetic(db_session, signal=1.0)
    result = history_backtest.compute(db_session)
    assert result["available"] and result["weeks"] >= 30 and result["symbols"] == 24
    att20 = next(r for r in result["results"] if r["feature"] == "attention" and r["horizon"] == 20)
    assert att20["all"]["mean"] > 0.5 and att20["all"]["pct_positive"] > 90
    assert att20["independent"]["n"] < att20["all"]["n"]  # non-overlapping 20-day windows only
    assert result["spread"][20]["mean"] > 0
    assert set(result["hype"][5]) == {"spikes", "spike_mean", "spike_median", "other_mean", "other_median"}


def test_backtest_without_data_and_the_cache(db_session):
    assert history_backtest.compute(db_session) == {"available": False}
    assert history_backtest.run_and_store(db_session)["summary"].startswith("no data")
    assert history_backtest.cached(db_session) == {"available": False}


def test_performance_page_shows_the_cached_historical_backtest(db_session):
    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import app

    _synthetic(db_session, weeks=30, symbols=12)
    history_backtest.run_and_store(db_session)
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        html = TestClient(app).get("/performance").text
        assert 'id="history"' in html and "Arctic Shift" in html and "Abnormal attention" in html
    finally:
        app.dependency_overrides.clear()
