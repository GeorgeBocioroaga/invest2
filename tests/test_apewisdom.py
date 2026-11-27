"""D2: ApeWisdom mention counts — client, filtering, daily snapshots, signal, scoring, candidates, dashboard."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.core.config import Settings
from app.db.models import RedditAttention, ScoreSnapshot, Ticker, WatchlistItem
from app.services import reddit_attention
from app.services.apewisdom import ApeWisdomError, fetch_mentions, parse_page
from app.services.reddit_attention import attention_signal, keep_symbol, store_snapshot
from app.services.reddit_scoring import get_reddit_scores

NOW = datetime.now(tz=timezone.utc)
TODAY = NOW.date()


def _page(results, pages=2, current=1):
    return {"count": 150, "pages": pages, "current_page": current, "results": results}


def test_parse_page_cleans_the_rows():
    rows = parse_page(_page([
        {"rank": 1, "ticker": "nvda", "name": "NVIDIA", "mentions": "270", "upvotes": "2,282", "rank_24h_ago": "1",
         "mentions_24h_ago": 1040},
        {"rank": 2, "ticker": "SPY", "name": "SPDR S&amp;P 500 ETF Trust", "mentions": 111, "upvotes": 777},
        {"ticker": "", "mentions": 3}, {"ticker": "X", "mentions": "n/a"}, "junk",
    ]))
    assert rows[0] == {"ticker": "NVDA", "name": "NVIDIA", "rank": 1, "mentions": 270, "upvotes": 2282,
                       "rank_24h_ago": 1, "mentions_24h_ago": 1040}
    assert rows[1]["name"] == "SPDR S&P 500 ETF Trust" and rows[1]["mentions_24h_ago"] is None
    assert len(rows) == 2 and parse_page(None) == [] and parse_page({"results": "x"}) == []


def test_fetch_mentions_pages_and_failures():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        page = int(str(request.url).rsplit("/", 1)[-1])
        return httpx.Response(200, json=_page([{"rank": page, "ticker": f"T{page}", "mentions": 10 - page}],
                                              pages=2, current=page))

    rows = fetch_mentions("all-stocks", pages=5, client=httpx.Client(transport=httpx.MockTransport(handler)), pause=0)
    assert [r["ticker"] for r in rows] == ["T1", "T2"]  # stops at the last page the API reports
    assert calls[0] == "https://apewisdom.io/api/v1.0/filter/all-stocks/page/1"

    def failing(request):
        return httpx.Response(503) if request.url.path.endswith("/1") else httpx.Response(200, json=_page([]))

    with pytest.raises(ApeWisdomError, match="503"):
        fetch_mentions(client=httpx.Client(transport=httpx.MockTransport(failing)), pause=0)

    def second_fails(request):
        if request.url.path.endswith("/2"):
            raise httpx.ConnectError("down")
        return httpx.Response(200, json=_page([{"ticker": "AMD", "mentions": 5}], pages=3))

    rows = fetch_mentions(pages=3, client=httpx.Client(transport=httpx.MockTransport(second_fails)), pause=0)
    assert [r["ticker"] for r in rows] == ["AMD"]


def test_keep_symbol_applies_the_apps_word_lists():
    assert keep_symbol("NVDA", set()) and keep_symbol("BRK.B", set())
    for word in ("IT", "AM", "NOW", "ALL", "YOU", "BTC", "nvda", "TOOLONG"):
        assert not keep_symbol(word, set()), word
    assert not keep_symbol("COST", set()) and keep_symbol("COST", {"COST"})  # ambiguous word: watchlist only
    # without the text, most 1-2 letter symbols mean something else (ET = Eastern Time, MA = moving average)
    assert not keep_symbol("ET", set()) and not keep_symbol("MA", set()) and keep_symbol("MA", {"MA"})
    assert keep_symbol("MU", set()) and keep_symbol("KO", set()) and not keep_symbol("MAGA", set())


def test_store_snapshot_keeps_one_row_per_day_and_symbol(db_session):
    rows = [{"ticker": "NVDA", "name": "NVIDIA", "rank": 1, "mentions": 100, "upvotes": 900, "rank_24h_ago": 2,
             "mentions_24h_ago": 80}, {"ticker": "IT", "name": "Gartner", "rank": 2, "mentions": 50}]
    stats = store_snapshot(db_session, rows, NOW, set())
    db_session.commit()
    assert stats["stored"] == 1 and stats["skipped"] == ["IT"]
    store_snapshot(db_session, [{**rows[0], "mentions": 120}], NOW + timedelta(minutes=30), set())
    db_session.commit()
    saved = db_session.query(RedditAttention).all()
    assert len(saved) == 1 and saved[0].mentions == 120 and saved[0].upvotes == 900


def test_ingest_validates_new_symbols_within_the_limit(db_session, monkeypatch):
    checked = []
    monkeypatch.setattr("app.services.ticker_validator.verify_ticker", lambda db, s: checked.append(s))
    db_session.add(Ticker(symbol="NVDA", is_valid=True, last_seen=NOW))
    db_session.add(Ticker(symbol="COST", is_valid=False))  # on the watchlist, not validated yet
    db_session.add(WatchlistItem(symbol="COST", active=True))
    db_session.commit()
    rows = [{"ticker": t, "mentions": 10, "rank": i} for i, t in enumerate(["NVDA", "AMD", "COST", "NOW", "PLTR"], 1)]
    settings = Settings(_env_file=None, APEWISDOM_VALIDATE_PER_RUN=2)
    stats = reddit_attention.ingest_apewisdom(db_session, settings, fetch=lambda f, p: rows, now=NOW)
    assert stats["fetched"] == 5 and stats["stored"] == 4 and stats["skipped"] == 1  # NOW is a word
    assert checked == ["AMD", "COST"] and stats["validated"] == 2  # NVDA is known; PLTR waits for the next run
    disabled = Settings(_env_file=None, APEWISDOM_ENABLED=False)
    assert reddit_attention.ingest_apewisdom(db_session, disabled, fetch=lambda f, p: pytest.fail("disabled")) == \
        {"status": "disabled"}


def _history(db, symbol, values, end=TODAY, mentions_24h_ago=None):
    """values[-1] is the row of `end`; one row per day going back."""
    for i, mentions in enumerate(reversed(values)):
        day = end - timedelta(days=i)
        db.add(RedditAttention(date=day, symbol=symbol, rank=5, mentions=mentions, upvotes=mentions * 3,
                               mentions_24h_ago=mentions_24h_ago if i == 0 else None,
                               fetched_at=datetime(day.year, day.month, day.day, 20, tzinfo=timezone.utc)))
    db.commit()


def test_attention_signal_statistics(db_session):
    # 30 baseline days of 10 a day, then 7 recent days: 20 a day, the latest 40
    _history(db_session, "MU", [10] * 30 + [20] * 6 + [40], mentions_24h_ago=20)
    ape = attention_signal(db_session, "MU", TODAY)
    assert ape["mentions_24h"] == 40 and ape["change_24h_pct"] == 100.0 and ape["upvotes"] == 120
    assert ape["days"] == 7 and ape["history"] == [20] * 6 and ape["daily_avg_prev"] == 20.0
    assert ape["mentions_7d_est"] == 160
    assert ape["mentions_vs_30d"] == round((160 / 7) / 10, 2) and ape["baseline_days"] == 30
    _history(db_session, "OLD", [50], end=TODAY - timedelta(days=5))
    assert attention_signal(db_session, "OLD", TODAY) is None  # stale: no longer today's attention
    assert attention_signal(db_session, "NONE", TODAY) is None


def test_trend_comes_from_apewisdom_when_it_sees_more(db_session):
    db_session.add(Ticker(symbol="MU", is_valid=True))
    db_session.commit()
    _history(db_session, "MU", [30, 30, 30, 30, 30, 30, 120], mentions_24h_ago=30)
    scores = get_reddit_scores(db_session, "MU", ape_scale=2000)
    assert scores["trend_source"] == "apewisdom" and scores["total_mentions_7d"] == 0
    assert scores["mentions_7d_effective"] == 300 and scores["trend_score"] > 50
    assert scores["mentions_24h"] == 120 and scores["mentions_daily_avg_7d"] == 30.0
    assert scores["burst_multiplier"] > 1.0  # 120 against a flat 30 a day
    assert scores["apewisdom"]["rank"] == 5 and "history" not in scores["apewisdom"]
    assert get_reddit_scores(db_session, "AMD")["trend_source"] == "own"


def test_candidates_include_apewisdom_trending_valid_tickers(db_session):
    from app.services.ranking import candidate_symbols

    db_session.add_all([Ticker(symbol="NBIS", is_valid=True), Ticker(symbol="SPY", is_valid=True),
                        Ticker(symbol="JUNK", is_valid=False), Ticker(symbol="LOWR", is_valid=True)])
    db_session.add_all([RedditAttention(date=TODAY, symbol=s, rank=r, mentions=9, fetched_at=NOW)
                        for s, r in (("NBIS", 12), ("SPY", 2), ("JUNK", 3), ("LOWR", 150))])
    db_session.commit()
    assert candidate_symbols(db_session, 7) == []
    assert candidate_symbols(db_session, 7, ape_top_rank=100) == ["NBIS"]  # not the index ETF, invalid or rank 150


def test_dashboard_shows_tickers_seen_only_by_apewisdom(db_session):
    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import app

    db_session.add(Ticker(symbol="NBIS", is_valid=True, company_name="Nebius"))
    db_session.add(ScoreSnapshot(symbol="NBIS", as_of_ts=NOW, total_score=61, explanation_json=json.dumps({})))
    db_session.add(RedditAttention(date=TODAY, symbol="NBIS", rank=12, mentions=23, fetched_at=NOW))
    db_session.commit()
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        client = TestClient(app)
        html = client.get("/").text
        assert "Nebius" in html and 'data-sort="23"' in html  # no mentions of its own, 23 on ApeWisdom
        assert "Nebius" in client.get("/?source=apewisdom").text
        assert "Nebius" not in client.get("/?source=reddit_rss").text
        assert "stale-note" not in html  # a fresh ApeWisdom snapshot is fresh Reddit data
        lines = client.get("/export.csv?period=7d").text.strip().splitlines()
        assert lines[0].endswith(",ape_mentions,link") and ",23," in lines[1]
        from app.web.queries import reddit_signal

        assert reddit_signal(db_session, "NBIS")["apewisdom"]["mentions_24h"] == 23  # the analysis hero line
        db_session.query(ScoreSnapshot).delete()
        db_session.add(ScoreSnapshot(symbol="NBIS", as_of_ts=NOW, total_score=61, explanation_json=json.dumps({
            "apewisdom": {"mentions_24h": 23, "change_24h_pct": 15.0, "rank": 12, "upvotes": 290,
                          "as_of": TODAY.isoformat()}})))
        db_session.commit()
        assert "ApeWisdom: 23 mentions in 24 h (+15% vs. the day before) · #12 · 290 upvotes" in \
            client.get("/ticker/NBIS").text
    finally:
        app.dependency_overrides.clear()


def test_the_job_is_registered_and_scheduled():
    from app.tasks.jobs import JOBS
    from app.tasks.scheduler import STARTUP_ORDER, job_intervals

    assert JOBS["apewisdom"].lock_group == "reddit"
    assert STARTUP_ORDER.index("apewisdom") == STARTUP_ORDER.index("reddit") + 1
    assert job_intervals(Settings(_env_file=None, INGEST_INTERVAL_MIN=30))["apewisdom"] == timedelta(minutes=30)
