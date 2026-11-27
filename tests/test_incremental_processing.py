"""Incremental Reddit processing (WP-03, defect F-12): each post and comment is scanned once (processed_at), the
sentiment model gets one batched call per run, and the daily aggregates are written without one query per symbol."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event, select

from app.core.config import Settings
from app.db.models import SocialComment, SocialPost, Ticker, TickerDailyAgg, TickerMention
from app.services import aggregations, sentiment
from app.services.aggregations import compute_daily_aggs, process_posts
from app.services.reddit_ingest import upsert_posts

NOW = datetime.now(tz=timezone.utc)
SETTINGS = Settings(_env_file=None)


class FakeClassifier:
    model_id = "fake/stance"

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def score(self, sentences: list[str]) -> list[float]:
        self.calls.append(list(sentences))
        return [0.5 if "great" in s else -0.5 for s in sentences]


def _post(pid, title, body="", hours_ago=1.0):
    return SocialPost(source_id=pid, source="reddit_arctic", subreddit="stocks", title=title, body=body,
                      author=f"u_{pid}", created_utc=NOW - timedelta(hours=hours_ago), url="u", permalink="p")


@pytest.fixture()
def valid_tickers(db_session, monkeypatch):
    """MU and NVDA are valid; any other symbol: the lookup failed (network), so it is undecided."""
    for symbol in ("MU", "NVDA"):
        db_session.add(Ticker(symbol=symbol, is_valid=True, company_name=symbol, market_cap=1e11,
                              last_seen=NOW))
    db_session.commit()

    def verify(db, symbol):
        if symbol in ("MU", "NVDA"):
            return True, {"cached": True}
        return False, {"reason": "error:timeout"}

    monkeypatch.setattr(aggregations, "verify_ticker", verify)


def _scans(monkeypatch):
    seen: list[str] = []
    real = aggregations.extract_tickers

    def counting(text, exclusions):
        seen.append(text)
        return real(text, exclusions)

    monkeypatch.setattr(aggregations, "extract_tickers", counting)
    return seen


def test_each_post_is_scanned_once_including_posts_without_tickers(db_session, valid_tickers, monkeypatch):
    db_session.add_all([_post("p1", "Long $MU into earnings"), _post("p2", "What is everyone buying today?")])
    db_session.add(SocialComment(source_id="c1", post_source_id="p1", author="x", body="$NVDA looks great",
                                 created_utc=NOW - timedelta(minutes=30)))
    db_session.commit()
    first = process_posts(db_session, SETTINGS)
    assert first["mentions_added"] == 2 and first["posts_processed"] == 2 and first["comments_processed"] == 1
    assert all(p.processed_at is not None for p in db_session.execute(select(SocialPost)).scalars())
    assert db_session.get(SocialComment, "c1").processed_at is not None

    scans = _scans(monkeypatch)
    second = process_posts(db_session, SETTINGS)
    assert scans == [] and second["posts_processed"] == 0 and second["mentions_added"] == 0


def test_a_post_with_an_undecided_symbol_is_retried(db_session, valid_tickers, monkeypatch):
    """A lookup that failed on the network is not a "not a ticker": the post stays unprocessed until it is decided."""
    db_session.add(_post("p1", "$MU and $NEWX both reported"))
    db_session.commit()
    process_posts(db_session, SETTINGS)
    assert db_session.get(SocialPost, "p1").processed_at is None
    monkeypatch.setattr(aggregations, "verify_ticker",
                        lambda db, s: (s in ("MU", "NEWX"), {"cached": True}))
    db_session.add(Ticker(symbol="NEWX", is_valid=True, company_name="New X", market_cap=1e10, last_seen=NOW))
    db_session.commit()
    result = process_posts(db_session, SETTINGS)
    assert result["mentions_added"] == 1  # NEWX now; MU was already there
    assert db_session.get(SocialPost, "p1").processed_at is not None


def test_reprocess_scans_the_window_again(db_session, valid_tickers, monkeypatch):
    db_session.add(_post("p1", "Long $MU"))
    db_session.commit()
    process_posts(db_session, SETTINGS)
    scans = _scans(monkeypatch)
    assert process_posts(db_session, SETTINGS, reprocess=True)["posts_processed"] == 1
    assert len(scans) == 1


def test_a_body_filled_in_later_is_scanned_again(db_session, valid_tickers):
    upsert_posts(db_session, [{"source_id": "p1", "source": "reddit_arctic", "subreddit": "stocks",
                               "title": "Thoughts?", "body": None, "created_utc": NOW - timedelta(hours=1),
                               "url": "u", "permalink": "p"}])
    db_session.commit()
    process_posts(db_session, SETTINGS)
    assert db_session.get(SocialPost, "p1").processed_at is not None
    upsert_posts(db_session, [{"source_id": "p1", "source": "reddit_arctic", "title": "Thoughts?",
                               "body": "I am long $MU", "url": "u", "permalink": "p"}])
    db_session.commit()
    assert db_session.get(SocialPost, "p1").processed_at is None
    assert process_posts(db_session, SETTINGS)["mentions_added"] == 1


def test_sentiment_runs_once_per_batch(db_session, valid_tickers, monkeypatch):
    clf = FakeClassifier()
    monkeypatch.setattr(sentiment, "active_classifier", lambda: clf)
    db_session.add_all([_post(f"p{i}", f"$MU is great, run {i}. $NVDA is weak.") for i in range(5)])
    db_session.commit()
    process_posts(db_session, SETTINGS)
    assert len(clf.calls) == 1
    mentions = db_session.execute(select(TickerMention)).scalars().all()
    assert len(mentions) == 10


def test_daily_aggregates_do_not_query_per_symbol(db_session):
    symbols = [f"S{i}" for i in range(12)]
    for symbol in symbols:
        db_session.add(Ticker(symbol=symbol, is_valid=True))
    db_session.add(_post("p1", "many"))
    for i, symbol in enumerate(symbols):
        for day in range(3):
            db_session.add(TickerMention(symbol=symbol, post_source_id="p1", created_utc=NOW - timedelta(days=day),
                                         source="reddit_arctic", sentiment_compound=0.1, source_type="post"))
    db_session.commit()
    statements: list[str] = []
    engine = db_session.get_bind()
    listener = lambda conn, cursor, sql, *a: statements.append(sql)  # noqa: E731
    event.listen(engine, "before_cursor_execute", listener)
    try:
        assert compute_daily_aggs(db_session)["daily_aggs_updated"] == 36
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT") and "ticker_daily_aggs" in s]
    assert len(selects) <= 2, selects
    latest = db_session.execute(select(TickerDailyAgg).where(TickerDailyAgg.symbol == "S0",
                                                       TickerDailyAgg.date == NOW.date())).scalar_one()
    assert latest.trend_7d is not None and latest.mentions_count == 1


def test_empty_info_and_network_error_cached_failures_behave_consistently(db_session, monkeypatch):
    """empty_info is decided consistently across cached_failure hits (no 6h rescan loop); real errors stay undecided."""
    from app.services import ticker_validator

    monkeypatch.setattr(ticker_validator, "_failed_lookups", {})

    def fake_fetch(symbol, ttl_seconds=0):
        if symbol == "XYZW":
            return {}
        if symbol == "NERR":
            raise RuntimeError("timeout")
        return {}

    monkeypatch.setattr(ticker_validator, "fetch_info", fake_fetch)
    db_session.add(_post("p_empty_1", "Watching $XYZW closely"))
    db_session.add(_post("p_err_1", "Watching $NERR closely"))
    db_session.commit()

    first = process_posts(db_session, SETTINGS)
    assert db_session.get(SocialPost, "p_empty_1").processed_at is not None
    assert db_session.get(SocialPost, "p_err_1").processed_at is None
    assert first["left_for_next_run"] == 1

    # Second run inside the 6h _failed_lookups window: cached_failure carries the original reason
    db_session.add(_post("p_empty_2", "Still talking about $XYZW"))
    db_session.add(_post("p_err_2", "Still talking about $NERR"))
    db_session.commit()

    second = process_posts(db_session, SETTINGS)
    assert db_session.get(SocialPost, "p_empty_2").processed_at is not None  # decided, not stuck in rescan loop
    assert db_session.get(SocialPost, "p_err_2").processed_at is None        # genuine network error stays undecided
    assert second["left_for_next_run"] == 2
