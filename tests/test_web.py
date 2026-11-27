"""Smoke test pentru toate paginile, pe o bază SQLite în memorie, fără rețea."""

import json
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import FundamentalsSnapshot, ScoreSnapshot, SocialPost, Ticker, TickerDailyAgg, TickerMention
from app.db.session import get_db
from app.main import app


@pytest.fixture()
def client(db_session: Session, monkeypatch):
    now = datetime.now(tz=timezone.utc)
    db_session.add_all([
        Ticker(symbol="MU", is_valid=True, company_name="Micron Technology", market_cap=1e11, current_price=100.0),
        SocialPost(source_id="t3_a", source="reddit_rss", subreddit="stocks", title="Long $MU", body="great",
                   author="x", created_utc=now, url="https://reddit.com/a", permalink="https://reddit.com/a"),
        TickerMention(symbol="MU", post_source_id="t3_a", created_utc=now, source="reddit_rss",
                      subreddit="stocks", sentiment_compound=0.6, source_type="post"),
        TickerDailyAgg(symbol="MU", date=now.date(), mentions_count=1, unique_posts_count=1, avg_sentiment=0.6),
        FundamentalsSnapshot(symbol="MU", as_of_date=date.today(), current_price=100.0, target_mean_price=130.0,
                             notes_json=json.dumps({"fetched_at": now.isoformat(), "extra": {"recommendation_key": "buy"}})),
        ScoreSnapshot(symbol="MU", as_of_ts=now, reddit_trend_score=40, reddit_sentiment_score=70,
                      fundamental_score=80, penalties=0, total_score=66,
                      explanation_json=json.dumps({"future_explanation": {
                          "analyst_upside": {"upside_pct": 30.0, "score": 83.3, "weight": "35%"}}})),
    ])
    db_session.commit()

    def _override():
        yield db_session

    app.dependency_overrides[get_db] = _override
    monkeypatch.setattr("app.web.routes.ticker.fetch_price_history", lambda s: {"dates": [], "prices": []})
    monkeypatch.setattr("app.web.routes.watchlist._warm_ticker", lambda bind, s: None)
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.mark.parametrize("path", [
    "/", "/?period=7d&source=reddit_rss", "/ticker/MU", "/ticker/ZZZZ", "/watchlist", "/calendar",
    "/settings", "/performance", "/disclaimer", "/admin/status", "/api/movers", "/export.csv",
])
def test_pages_render(client, path):
    response = client.get(path)
    assert response.status_code == 200, response.text[:500]


def test_dashboard_lists_ranked_ticker(client):
    html = client.get("/").text
    assert "MU" in html and "Micron Technology" in html


def test_invalid_symbol_404(client):
    assert client.get("/ticker/not-a-symbol!").status_code == 404


def test_export_csv(client):
    lines = client.get("/export.csv?period=7d").text.strip().splitlines()
    assert lines[0].startswith("symbol,company_name,total_score")
    assert lines[1].startswith("MU,Micron Technology,66")


def test_settings_save_and_validation(client):
    form = {
        "subreddits_json": json.dumps([{"subreddit": "stocks", "enabled": True, "weight": 1}]),
        "weights_json": json.dumps({"trend": 0.3, "sentiment": 0.2, "fundamental": 0.5}),
        "min_market_cap": "1000000000",
        "ingest_sorts": "hot,new",
    }
    ok = client.post("/settings", data=form)
    assert ok.status_code == 200 and "Settings saved" in ok.text
    ok_ro = client.post("/settings", data=form, cookies={"lang": "ro"})
    assert ok_ro.status_code == 200 and "Setări salvate" in ok_ro.text
    bad = client.post("/settings", data={**form, "weights_json": "{broken"})
    assert bad.status_code == 400


def test_watchlist_toggle(client):
    response = client.post("/watchlist/toggle", data={"symbol": "mu"})
    assert response.status_code == 200
    assert "MU" in client.get("/watchlist").text


def test_watchlist_accepts_a_symbol_not_validated_yet(client, db_session):
    """With foreign keys enforced (WP-01) a watchlist row needs its tickers row; the validation that creates it
    may fail (network) or run later, so adding must not depend on it."""
    from app.db.models import Ticker, WatchlistItem

    response = client.post("/watchlist/toggle", data={"symbol": "newco"})
    assert response.status_code == 200
    assert db_session.get(WatchlistItem, "NEWCO").active is True
    stub = db_session.get(Ticker, "NEWCO")
    assert stub is not None and stub.is_valid is False and stub.last_seen is None  # validated on the next check


def test_unknown_admin_job(client):
    assert client.post("/admin/nope/now").status_code == 404


def test_pages_make_no_network_calls_while_rendering(client, monkeypatch, db_session):
    """Q-02: the price history, the first fundamentals fetch and the LM Studio check run after the page loads."""
    def boom(*a, **k):
        raise AssertionError("network call while rendering")

    monkeypatch.setattr("app.web.routes.ticker.fetch_price_history", boom)
    monkeypatch.setattr("app.web.routes.ticker.get_ratios_and_financials", boom)
    monkeypatch.setattr("app.web.routes.analysis.loaded_model", boom)
    db_session.add(Ticker(symbol="NEW", is_valid=True, company_name="New Co"))
    db_session.commit()
    html = client.get("/ticker/NEW").text
    assert 'id="tk-fund-loading"' in html  # no fundamentals yet: the page asks for them
    assert 'id="tk-fund-loading"' not in client.get("/ticker/MU").text
    assert client.get("/analiza/MU").status_code == 200


def test_ticker_data_endpoints(client, monkeypatch, db_session):
    monkeypatch.setattr("app.web.routes.ticker.fetch_price_history",
                        lambda s: {"dates": ["2026-11-20"], "prices": [101.5]})
    assert client.get("/api/ticker/MU/price-history").json() == {"dates": ["2026-11-20"], "prices": [101.5]}
    assert client.get("/api/ticker/bad!/price-history").status_code == 404

    fetched = []

    def fake_fetch(db, symbol):
        fetched.append(symbol)
        db.add(FundamentalsSnapshot(symbol=symbol, as_of_date=date.today(), current_price=5.0))

    monkeypatch.setattr("app.web.routes.ticker.get_ratios_and_financials", fake_fetch)
    db_session.add(Ticker(symbol="NEW", is_valid=True, company_name="New Co"))
    db_session.commit()
    assert client.post("/api/ticker/NEW/fundamentals").json() == {"ok": True}
    assert client.post("/api/ticker/NEW/fundamentals").json() == {"ok": True}
    assert fetched == ["NEW"]  # the second call finds the cached snapshot
    assert client.post("/api/ticker/ZZZZ/fundamentals").status_code == 404


def test_local_model_endpoint(client, monkeypatch):
    assert client.get("/api/analiza/local-model").json() == {"model": None}
    monkeypatch.setattr("app.web.routes.analysis.loaded_model", lambda *a, **k: "qwen3-30b")
    assert client.get("/api/analiza/local-model").json() == {"model": "qwen3-30b"}
