"""The console redesign: the shell (sidebar, data status), the dashboard's list + selected company, the detail
endpoint, the batch price endpoint, and the batch price fetch."""

import json
from datetime import datetime, timezone

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.db.models import CompanyAnalysis, RedditAttention, ScoreSnapshot, Ticker
from app.db.session import get_db
from app.main import app
from app.services import finance_provider as fp
from app.web.routes.dashboard import short_name

NOW = datetime.now(tz=timezone.utc)

REPORT = {
    "verdict": {"evaluare": {"rating": "cheap", "motiv": "Forward P/E of 7.6 is below peers."},
                "momentum": {"rating": "positive", "motiv": "Beats every quarter."},
                "incredere": {"rating": "high", "motiv": "Complete data."}},
    "rezumat": "NVIDIA looks cheap against its peers.",
    "fundamentale": [{"text": "Forward P/E 7.6 against a peer median of 15.7", "dovada": "pe_forward"}],
    "sector": [], "puncte_forte": [], "riscuri": [], "catalizatori": [], "de_urmarit": [], "discrepante": [], "surse": [],
}


@pytest.fixture()
def client(db_session):
    db_session.add_all([
        Ticker(symbol="NVDA", is_valid=True, company_name="NVIDIA Corporation", market_cap=3.9e12),
        Ticker(symbol="MU", is_valid=True, company_name="Micron Technology, Inc.", market_cap=1.1e12),
        ScoreSnapshot(symbol="NVDA", as_of_ts=NOW, total_score=94.6, fundamental_score=97, reddit_trend_score=99,
                      reddit_sentiment_score=50, explanation_json=json.dumps(
                          {"weights": {"trend": 0.0, "sentiment": 0.05, "future": 0.95}})),
        ScoreSnapshot(symbol="MU", as_of_ts=NOW, total_score=96.3, fundamental_score=99, reddit_trend_score=72,
                      reddit_sentiment_score=50, explanation_json=json.dumps(
                          {"weights": {"trend": 0.0, "sentiment": 0.05, "future": 0.95}})),
        RedditAttention(date=NOW.date(), symbol="NVDA", rank=1, mentions=400, mentions_24h_ago=370, upvotes=4588,
                        fetched_at=NOW),
        RedditAttention(date=NOW.date(), symbol="MU", rank=6, mentions=42, mentions_24h_ago=42, fetched_at=NOW),
        CompanyAnalysis(symbol="NVDA", created_at=NOW, payload_json=json.dumps({
            "report": REPORT, "report_model": "gemini-2.5-flash", "report_lang": "en",
            "verified_data": {"valuation_and_price": {"pe_forward": 7.56}}})),
    ])
    db_session.commit()
    app.dependency_overrides[get_db] = lambda: db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_short_name():
    assert short_name("Advanced Micro Devices, Inc.") == "Advanced Micro Devices"
    assert short_name("ASML Holding N.V. - New York Re") == "ASML"
    assert short_name("IREN LIMITED") == "IREN"
    assert short_name(None) == ""


def test_dashboard_is_a_list_with_the_first_company_selected(client):
    html = client.get("/").text
    assert 'class="sidebar"' in html and 'aria-current="page"' in html  # the shell, the ranking marked as current
    assert html.index('data-s="MU"') < html.index('data-s="NVDA"')  # sorted by score: MU 96.3, NVDA 94.6
    assert 'data-s="MU" aria-selected="true"' in html
    assert 'class="detail" data-symbol="MU"' in html and "Micron Technology" in html
    assert "No analysis for MU yet" in html  # honest empty state
    assert "<b>400</b> +8%" in html  # ApeWisdom mentions and the change against the day before


def test_selected_company_shows_its_report_with_verified_figures(client):
    html = client.get("/?s=NVDA").text
    assert 'class="detail" data-symbol="NVDA"' in html
    assert "NVIDIA looks cheap against its peers." in html and "Open the analysis" in html
    assert 'class="num-ok"' in html  # 7.6 / 7.56 is in the verified data
    assert "Verified figures" in html and "(95%)" in html and "(0%)" in html
    assert "Attention is not part of the score" in html


def test_detail_endpoint_and_romanian(client):
    part = client.get("/api/dashboard/detail/NVDA").text
    assert part.lstrip().startswith("{#") is False and 'data-symbol="NVDA"' in part and "<html" not in part
    assert client.get("/api/dashboard/detail/bad!").status_code == 404
    client.cookies.set("lang", "ro")
    html = client.get("/?s=NVDA").text
    assert "Clasament" in html and "Cifre verificate" in html and "Deschide analiza" in html


def test_prices_endpoint(client, monkeypatch):
    seen = {}

    def fake(symbols, period):
        seen.update(symbols=symbols, period=period)
        return {s: {"dates": ["d1", "d2"], "prices": [1.0, 2.0]} for s in symbols}

    monkeypatch.setattr("app.web.routes.dashboard.fetch_price_histories", fake)
    data = client.get("/api/prices?symbols=nvda,MU,bad!,,&period=5y").json()
    assert data == {"NVDA": [1.0, 2.0], "MU": [1.0, 2.0]}
    assert seen == {"symbols": ["NVDA", "MU"], "period": "1mo"}
    assert client.get("/api/prices").json() == {}


def test_status_summary(client):
    data = client.get("/api/status/summary").json()
    assert data["ape"]["count"] == 2 and data["ape"]["fetched_at"]
    assert len(data["days"]) == 30 and data["covered"] >= 1 and data["days"][-1] is True
    assert set(data["reddit"]) == {"blocked", "mode", "last_post"}


def test_fetch_price_histories_downloads_once_and_caches(monkeypatch):
    fp._history_cache.clear()
    calls = []
    index = pd.to_datetime(["2026-11-20", "2026-11-21"])

    def fake_download(tickers, **kwargs):
        calls.append(tickers)
        columns = pd.MultiIndex.from_product([["AAA", "BBB"], ["Close"]])
        return pd.DataFrame([[10.0, 20.0], [11.0, 21.5]], index=index, columns=columns)

    monkeypatch.setattr(fp.yf, "download", fake_download)
    first = fp.fetch_price_histories(["aaa", "BBB", "AAA"], "1mo")
    assert first == {"AAA": {"dates": ["2026-11-20", "2026-11-21"], "prices": [10.0, 11.0]},
                     "BBB": {"dates": ["2026-11-20", "2026-11-21"], "prices": [20.0, 21.5]}}
    assert fp.fetch_price_histories(["AAA"], "1mo")["AAA"]["prices"] == [10.0, 11.0]
    assert calls == ["AAA BBB"]  # one download; the second call came from the cache

    monkeypatch.setattr(fp.yf, "download", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    assert fp.fetch_price_histories(["CCC"], "1mo") == {"CCC": {"dates": [], "prices": []}}
    fp._history_cache.clear()


def test_target_chart_skips_days_without_a_price():
    from app.web.charts import render_target_chart

    history = {"dates": ["2026-11-18", "2026-11-19", "2026-11-20"], "prices": [100.0, float("nan"), 102.0]}
    html = str(render_target_chart(history, [{"day": "2026-11-19", "target": 120.0, "firm": "X"}], {"mean": 115.0}))
    assert "<svg" in html and "nan" not in html.lower()


def test_detail_endpoint_reads_only_the_selected_company(client, monkeypatch):
    """WP-02 (F-09): an arrow key on the ranking must not rebuild the whole ranking."""
    from app.web.routes import dashboard

    monkeypatch.setattr(dashboard, "scoreboard", lambda *a, **k: pytest.fail("the whole ranking was rebuilt"))
    part = client.get("/api/dashboard/detail/NVDA?pos=2").text
    assert 'data-symbol="NVDA"' in part and "Place 2" in part and "NVIDIA" in part


def test_detail_endpoint_ranks_without_a_position(client, monkeypatch):
    from app.web.routes import dashboard

    monkeypatch.setattr(dashboard, "scoreboard", lambda *a, **k: pytest.fail("the whole ranking was rebuilt"))
    assert "Place 2" in client.get("/api/dashboard/detail/NVDA").text  # MU (96.3) is above NVDA (94.6)
    assert "Place 1" in client.get("/api/dashboard/detail/MU").text


def test_scoreboard_row_matches_the_ranking_row(client, db_session):
    from app.web.queries import scoreboard, scoreboard_row

    board = {r["symbol"]: r for r in scoreboard(db_session, days=7, min_mentions=0, source="all")}
    for symbol in ("NVDA", "MU"):
        assert scoreboard_row(db_session, symbol, days=7, min_mentions=0, source="all") == board[symbol]
    assert scoreboard_row(db_session, "ZZZZ", days=7, min_mentions=0, source="all") is None
    assert scoreboard_row(db_session, "MU", days=7, min_mentions=100, source="all") is None  # filtered out


def test_detail_of_a_company_outside_the_ranking_renders(client):
    """A company with no score in the ranking (only an analysis, or typed in the URL): no price, no 500."""
    response = client.get("/api/dashboard/detail/AMD")
    assert response.status_code == 200 and 'data-symbol="AMD"' in response.text
