from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.config import Settings
from app.db.models import SocialComment, SocialPost, Ticker, TickerMention
from app.services.aggregations import compute_daily_aggs, process_posts
from app.services.reddit_ingest import upsert_comments, upsert_posts
from app.services.reddit_rss import html_to_text, parse_comments_feed, parse_posts_feed

NOW = datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")

POSTS_FEED = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <author><name>/u/deepvalue</name><uri>https://www.reddit.com/user/deepvalue</uri></author>
    <category term="stocks" label="r/stocks"/>
    <content type="html">&lt;!-- SC_OFF --&gt;&lt;div class="md"&gt;&lt;p&gt;Margins expanding at $MU, great guidance.&lt;/p&gt;&lt;/div&gt;&lt;!-- SC_ON --&gt; &amp;#32; submitted by &amp;#32; &lt;a href="https://www.reddit.com/user/deepvalue"&gt; /u/deepvalue &lt;/a&gt; &lt;br/&gt; &lt;span&gt;&lt;a href="x"&gt;[link]&lt;/a&gt;&lt;/span&gt; &amp;#32; &lt;span&gt;&lt;a href="y"&gt;[comments]&lt;/a&gt;&lt;/span&gt;</content>
    <id>t3_abc123</id>
    <link href="https://www.reddit.com/r/stocks/comments/abc123/micron_thesis/"/>
    <updated>{NOW}</updated>
    <published>{NOW}</published>
    <title>Micron thesis &amp;amp; earnings</title>
  </entry>
</feed>"""

COMMENTS_FEED = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <author><name>/u/bagholder42</name><uri>https://www.reddit.com/user/bagholder42</uri></author>
    <category term="stocks" label="r/stocks"/>
    <content type="html">&lt;!-- SC_OFF --&gt;&lt;div class="md"&gt;&lt;p&gt;NVDA is crushing it, amazing quarter&lt;/p&gt;&lt;/div&gt;&lt;!-- SC_ON --&gt;</content>
    <id>t1_xyz789</id>
    <link href="https://www.reddit.com/r/stocks/comments/def456/what_are_you_buying/xyz789/"/>
    <updated>{NOW}</updated>
    <title>/u/bagholder42 on What are you buying this week?</title>
  </entry>
</feed>"""


def test_html_to_text_strips_markup_and_trailer():
    raw = '<div class="md"><p>Line one &amp; more</p><p>Line two</p></div> submitted by /u/x [link] [comments]'
    assert html_to_text(raw) == "Line one & more\nLine two"


def test_parse_posts_feed():
    posts = parse_posts_feed(POSTS_FEED, "stocks")
    assert len(posts) == 1
    post = posts[0]
    assert post["source_id"] == "t3_abc123"
    assert post["author"] == "deepvalue"
    assert post["body"] == "Margins expanding at $MU, great guidance."
    assert post["title"] == "Micron thesis & earnings"
    assert post["created_utc"] is not None


def test_parse_comments_feed_with_parent_stub():
    comments, parents = parse_comments_feed(COMMENTS_FEED, "stocks")
    assert comments[0]["source_id"] == "t1_xyz789"
    assert comments[0]["post_source_id"] == "t3_def456"
    assert comments[0]["author"] == "bagholder42"
    assert comments[0]["body"] == "NVDA is crushing it, amazing quarter"
    parent = parents["t3_def456"]
    assert parent["title"] == "What are you buying this week?"
    assert parent["url"] == "https://www.reddit.com/r/stocks/comments/def456/what_are_you_buying/"


def test_rss_pipeline_end_to_end(monkeypatch, db_session):
    settings = Settings(_env_file=None)
    posts = parse_posts_feed(POSTS_FEED, "stocks")
    comments, parents = parse_comments_feed(COMMENTS_FEED, "stocks")
    assert upsert_posts(db_session, posts) == 1
    assert upsert_posts(db_session, list(parents.values())) == 1
    assert upsert_comments(db_session, comments) == 1
    assert upsert_comments(db_session, comments) == 0  # idempotent
    db_session.commit()

    db_session.add_all([
        Ticker(symbol="MU", is_valid=True, company_name="Micron", market_cap=1e11),
        Ticker(symbol="NVDA", is_valid=True, company_name="NVIDIA", market_cap=4e12),
    ])
    db_session.commit()
    monkeypatch.setattr(
        "app.services.aggregations.verify_ticker",
        lambda db, s: (s in {"MU", "NVDA"}, {"cached": True}),
    )
    stats = process_posts(db_session, settings)
    assert stats["mentions_added"] == 2
    assert process_posts(db_session, settings)["mentions_added"] == 0  # nu dublează

    by_symbol = {m.symbol: m for m in db_session.execute(select(TickerMention)).scalars()}
    assert by_symbol["MU"].source_type == "post"
    assert by_symbol["NVDA"].source_type == "comment"
    assert by_symbol["NVDA"].subreddit == "stocks"
    assert by_symbol["NVDA"].sentiment_compound > 0.3
    assert by_symbol["MU"].quality_score is None  # RSS: fără scoruri → fără factor de calitate

    compute_daily_aggs(db_session)


def test_stub_post_gets_filled_later(db_session):
    _, parents = parse_comments_feed(COMMENTS_FEED, "stocks")
    upsert_posts(db_session, list(parents.values()))
    full = {**parents["t3_def456"], "body": "Full text", "author": "op_user", "score": 50, "num_comments": 12}
    assert upsert_posts(db_session, [full]) == 0
    post = db_session.get(SocialPost, "t3_def456")
    assert post.body == "Full text" and post.author == "op_user" and post.num_comments == 12


def test_rss_client_aborts_after_repeated_429(monkeypatch):
    import httpx
    import pytest

    from app.services.reddit_rss import RedditRssClient, RssRateLimitedError

    settings = Settings(_env_file=None, REDDIT_RSS_MIN_DELAY_SECONDS=0, REDDIT_BACKOFF_MAX_SECONDS=0)
    calls = []

    def fake_get(self, url, params=None, timeout=None):
        calls.append(url)
        return httpx.Response(429, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.Client, "get", fake_get)
    with RedditRssClient(settings) as client:
        assert client.fetch_posts("stocks") is None  # 2 încercări → None
        with pytest.raises(RssRateLimitedError):
            client.fetch_comments("stocks")  # al 3-lea 429 consecutiv → abandon
    assert len(calls) == 3


def test_plain_matches_need_plausibility(monkeypatch, db_session):
    from app.services.aggregations import _SymbolGate
    from app.services.ticker_extractor import TickerMatch

    db_session.add_all([
        Ticker(symbol="GE", is_valid=True, company_name="GE Aerospace", market_cap=2e11),
        Ticker(symbol="BH", is_valid=True, company_name="Biglari", market_cap=5e8),
        Ticker(symbol="SPY", is_valid=True, company_name="SPDR S&P 500", market_cap=None),
        Ticker(symbol="FAS", is_valid=True, company_name="Direxion Financial Bull", market_cap=None),
        Ticker(symbol="KTOS", is_valid=True, company_name="Kratos", market_cap=9e9),
    ])
    db_session.commit()
    monkeypatch.setattr("app.services.aggregations.verify_ticker", lambda db, s: (True, {"cached": True}))
    gate = _SymbolGate(db_session)

    def ok(symbol, kind="plain"):
        return gate.accept(TickerMatch(symbol=symbol, context="", kind=kind))

    assert ok("GE") and ok("SPY") and ok("KTOS")
    assert not ok("BH")             # 2 litere, companie mică → probabil acronim
    assert not ok("FAS")            # ETF obscur fără $
    assert ok("FAS", kind="cashtag")
    assert ok("BH", kind="cashtag")
