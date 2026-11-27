"""Requests that used to block (WP-02, defects F-13 and F-14): "Run now" on /admin/status starts the job in the
background, the watchlist star answers before the yfinance calls, the market data reads each Yahoo table once and
the peers in parallel. No network, no data/app.db."""

from __future__ import annotations

import threading
import time
from collections import Counter

import pandas as pd
import pytest
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.db.models import Ticker, WatchlistItem
from app.db.session import get_db
from app.main import app
from app.services import finance_provider
from app.services.analysis import market_data
from app.web.routes import admin, watchlist


@pytest.fixture()
def client(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def _wait_until(condition, seconds=3.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return False


def test_run_now_from_the_browser_returns_at_once(client, monkeypatch):
    started, release = threading.Event(), threading.Event()

    def slow_job(name, raise_if_busy=False):
        started.set()
        release.wait(5)
        return {"status": "ok"}

    monkeypatch.setattr(admin, "run_job", slow_job)
    t0 = time.monotonic()
    response = client.post("/admin/ranking/now", headers={"Accept": "text/html"}, follow_redirects=False)
    assert response.status_code == 303 and time.monotonic() - t0 < 2
    assert started.wait(2)
    assert client.get("/api/admin/jobs").json()["ranking"]["running"] is True
    # a second click while it runs starts nothing new
    assert client.post("/admin/ranking/now?async=1").status_code == 409
    release.set()
    assert _wait_until(lambda: not client.get("/api/admin/jobs").json()["ranking"]["running"])


def test_run_now_sync_still_returns_the_result(client, monkeypatch):
    monkeypatch.setattr(admin, "run_job", lambda name, raise_if_busy=False: {"status": "ok", "stats": {"n": 1}})
    assert client.post("/admin/ranking/now").json() == {"job": "ranking", "status": "ok", "stats": {"n": 1}}
    assert client.post("/admin/ranking/now?sync=1", headers={"Accept": "text/html"},
                       follow_redirects=False).status_code == 303


def test_api_admin_jobs_lists_every_job(client):
    jobs = client.get("/api/admin/jobs").json()
    assert {"reddit", "ranking", "backup", "compact"} <= set(jobs)
    assert jobs["ranking"] == {"running": False, "last": None}


def test_watchlist_star_answers_before_the_network_calls(db_session, monkeypatch):
    calls = []
    monkeypatch.setattr(watchlist, "verify_ticker", lambda db, s: calls.append(("verify", s)) or (True, {}))
    monkeypatch.setattr(watchlist, "get_ratios_and_financials", lambda db, s: calls.append(("fund", s)))
    monkeypatch.setattr(watchlist, "refresh_earnings", lambda db, s: calls.append(("earn", s)) or 0)
    tasks = BackgroundTasks()
    response = watchlist.watchlist_toggle(Request(_scope()), "nvda", tasks, db_session)
    assert response.status_code == 200
    assert calls == [] and len(tasks.tasks) == 1  # nothing fetched before the answer
    assert db_session.get(WatchlistItem, "NVDA").active and db_session.get(Ticker, "NVDA") is not None
    for task in tasks.tasks:
        task.func(*task.args, **task.kwargs)
    assert calls == [("verify", "NVDA"), ("fund", "NVDA"), ("earn", "NVDA")]


def _scope():
    return {"type": "http", "method": "POST", "path": "/watchlist/toggle", "headers": [], "query_string": b"",
            "server": ("127.0.0.1", 8000), "scheme": "http", "root_path": "", "app": app}


def test_removing_from_the_watchlist_fetches_nothing(db_session, monkeypatch):
    monkeypatch.setattr(watchlist, "verify_ticker", lambda db, s: pytest.fail("no fetch when removing"))
    db_session.add_all([Ticker(symbol="MU"), WatchlistItem(symbol="MU", active=True)])
    db_session.commit()
    tasks = BackgroundTasks()
    watchlist.watchlist_toggle(Request(_scope()), "MU", tasks, db_session)
    assert tasks.tasks == [] and db_session.get(WatchlistItem, "MU").active is False


# ── Market data ──────────────────────────────────────────────────────────────

def test_market_data_reads_each_yahoo_table_once(monkeypatch):
    accessed: Counter = Counter()

    class FakeTicker:
        def __init__(self, symbol):
            pass

        def get_info(self):
            return {"shortName": "Acme", "longName": "Acme Inc", "regularMarketPrice": 10.0}

        def get_earnings_dates(self, limit=16):
            raise RuntimeError("offline")

        def __getattr__(self, name):
            if name.startswith("__"):
                raise AttributeError(name)
            accessed[name] += 1
            return None

    monkeypatch.setattr(market_data.yf, "Ticker", FakeTicker)
    data = market_data.fetch_market_data("ACME")
    assert data["profile"]["name"] == "Acme Inc"
    assert accessed["balance_sheet"] == accessed["cashflow"] == accessed["income_stmt"] == 1
    assert max(accessed.values()) == 1, accessed


def test_peers_are_fetched_in_parallel_in_ranking_order(monkeypatch):
    class FakeIndustry:
        def __init__(self, key):
            symbols = ["SELF", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH"]
            self.top_companies = pd.DataFrame({"name": symbols}, index=symbols)

    threads: set[int] = set()
    calls: list[str] = []

    def fake_info(symbol, ttl_seconds=0):
        threads.add(threading.get_ident())
        calls.append(symbol)
        time.sleep(0.05)
        return {} if symbol == "CCC" else {"forwardPE": 20.0, "regularMarketPrice": 5.0}

    monkeypatch.setattr(market_data.yf, "Industry", FakeIndustry)
    monkeypatch.setattr(finance_provider, "fetch_info", fake_info)
    peers = market_data.fetch_peers("semiconductors", "self", limit=3)
    assert [p["symbol"] for p in peers] == ["BBB", "DDD", "EEE"]  # CCC has no P/E; the order is Yahoo's
    assert len(threads) > 1
    assert "SELF" not in calls and len(calls) <= 6


def test_watchlist_toggle_schedules_the_warm_up_through_fastapi(client, monkeypatch):
    warmed = []
    monkeypatch.setattr(watchlist, "_warm_ticker", lambda bind, symbol: warmed.append(symbol))
    assert client.post("/watchlist/toggle", data={"symbol": "amd"}).status_code == 200
    assert warmed == ["AMD"]
