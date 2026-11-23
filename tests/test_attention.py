"""SCR-08: mentions against the ticker's own 30-day average (only days with data) and the calls / puts wording."""

from datetime import date, datetime, timedelta, timezone

from app.db.models import SocialComment, SocialPost, Ticker, TickerDailyAgg, TickerMention
from app.services.reddit_scoring import abnormal_mentions, get_reddit_scores, options_mentions

NOW = datetime.now(tz=timezone.utc)


def _post(sid: str, title: str, when: datetime, body: str = "") -> SocialPost:
    return SocialPost(source_id=sid, source="reddit_rss", subreddit="wallstreetbets", title=title, body=body,
                      author="a", created_utc=when, url="https://reddit.com/x", permalink="https://reddit.com/x")


def _mention(post: str, when: datetime, comment: str | None = None) -> TickerMention:
    return TickerMention(symbol="MU", post_source_id=post, comment_source_id=comment, created_utc=when,
                         source="reddit_rss", subreddit="wallstreetbets", source_type="comment" if comment else "post")


def test_options_wording_counts_calls_and_puts_per_mention(db_session):
    db_session.add(Ticker(symbol="MU", is_valid=True))
    db_session.add_all([
        _post("p1", "Loaded MU calls before earnings", NOW),
        _post("p2", "MU puts printing", NOW, body="also some call options"),
        _post("p3", "Recalls and inputs: MU news", NOW),  # "recalls" / "inputs" are not options
        _post("p4", "I put money in MU", NOW),  # "put" alone is a verb
        _post("old", "MU calls", NOW - timedelta(days=9)),
    ])
    db_session.add(SocialComment(source_id="c1", post_source_id="p4", author="b", body="buying MU leaps", created_utc=NOW))
    db_session.add_all([_mention("p1", NOW), _mention("p2", NOW), _mention("p3", NOW), _mention("p4", NOW),
                        _mention("p4", NOW, comment="c1"), _mention("old", NOW - timedelta(days=9))])
    db_session.commit()
    assert options_mentions(db_session, "MU", NOW - timedelta(days=7)) == (3, 1)  # p1, p2 (call options), c1 leaps


def test_abnormal_mentions_uses_only_the_days_with_data(db_session):
    today = date(2026, 11, 22)
    db_session.add(Ticker(symbol="MU", is_valid=True))
    # the app ran on 10 of the 30 baseline days: 2 mentions each day it ran
    for i in range(10):
        day = today - timedelta(days=10 + i)
        db_session.add(_post(f"b{i}", "other", datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc)))
        db_session.add(TickerDailyAgg(symbol="MU", date=day, mentions_count=2, unique_posts_count=2))
    db_session.commit()
    result = abnormal_mentions(db_session, "MU", mentions_7d=42, today=today)
    # baseline: 20 mentions over 10 days with data = 2 a day (not 20 / 30); 42 in 7 days = 3× the usual
    assert result == {"mentions_vs_30d": 3.0, "baseline_daily_30d": 2.0, "baseline_days": 10}
    thin = abnormal_mentions(db_session, "AMD", mentions_7d=10, today=today)
    assert thin["mentions_vs_30d"] is None and thin["baseline_days"] == 10


def test_reddit_scores_include_the_attention_fields(db_session):
    db_session.add(Ticker(symbol="MU", is_valid=True))
    db_session.add(_post("p1", "MU calls", NOW))
    db_session.add(_mention("p1", NOW))
    db_session.commit()
    scores = get_reddit_scores(db_session, "MU")
    assert scores["calls_7d"] == 1 and scores["puts_7d"] == 0
    assert scores["mentions_vs_30d"] is None and "baseline_days" in scores


def test_attention_is_shown_on_the_analysis_and_ticker_pages(db_session, monkeypatch):
    import json

    from fastapi.testclient import TestClient

    from app.db.models import ScoreSnapshot
    from app.db.session import get_db
    from app.main import app

    db_session.add(Ticker(symbol="MU", is_valid=True, company_name="Micron"))
    db_session.add(ScoreSnapshot(symbol="MU", as_of_ts=NOW, total_score=50, explanation_json=json.dumps({
        "total_mentions_7d": 12, "attention": {"mentions_vs_30d": 2.5, "baseline_daily_30d": 0.7,
                                               "baseline_days": 20, "calls_7d": 4, "puts_7d": 1}})))
    db_session.commit()
    monkeypatch.setattr("app.web.routes.ticker.fetch_price_history", lambda s: {"dates": [], "prices": []})
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        client = TestClient(app)
        assert "2.5× the usual attention" in client.get("/ticker/MU").text
        from app.web.queries import reddit_signal

        assert reddit_signal(db_session, "MU")["attention"]["calls_7d"] == 4  # shown in the analysis hero
        client.cookies.set("lang", "ro")
        assert "atenție de 2.5× față de obicei" in client.get("/ticker/MU").text
    finally:
        app.dependency_overrides.clear()
