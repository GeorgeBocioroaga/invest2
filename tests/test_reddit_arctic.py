"""Live Reddit ingestion from the Arctic Shift archive (in place of the blocked RSS feeds)."""

from datetime import datetime, timezone

import pytest

from app.core.config import Settings
from app.db import kv
from app.db.models import SocialComment, SocialPost
from app.services import reddit_arctic, reddit_ingest
from app.services import runtime_settings as rs
from app.services.arctic_shift import ArcticShiftError
from app.services.reddit_ingest import IngestStats

NOW = 1_795_400_000
HOUR = 3600


def _post(i, ts, **extra):
    return {"id": f"p{i}", "title": f"Post {i} about $NVDA &amp; AMD", "selftext": "", "author": "someone",
            "created_utc": ts, "retrieved_on": ts + 5, "score": 1, "num_comments": 0,
            "permalink": f"/r/stocks/comments/p{i}/post/", "url": f"https://www.reddit.com/r/stocks/comments/p{i}/post/",
            "removed_by_category": None, **extra}


def _comment(i, ts, link, **extra):
    return {"id": f"c{i}", "body": f"I like $NVDA {i}", "author": "someone", "created_utc": ts,
            "retrieved_on": ts + 5, "score": 1, "link_id": f"t3_{link}", **extra}


class FakeArctic:
    """`latest` like the service: rows created before `before`, newest first, `per_page` at a time."""

    def __init__(self, posts=(), comments=(), per_page=100, fail=False):
        self.rows = {"posts": list(posts), "comments": list(comments)}
        self.per_page, self.fail, self.calls = per_page, fail, []

    def latest(self, kind, subreddit, before, fields=None, limit=100):
        self.calls.append((kind, subreddit, before))
        if self.fail:
            raise ArcticShiftError("down")
        rows = sorted((r for r in self.rows[kind] if r["created_utc"] < before), key=lambda r: -r["created_utc"])
        return rows[:self.per_page]

    def close(self):
        pass


def _settings(**overrides):
    return Settings(_env_file=None, **overrides)


def test_parse_post_drops_removed_posts_and_early_votes():
    assert reddit_arctic.parse_post(_post(1, NOW, removed_by_category="moderator"), "stocks", 12) is None
    post = reddit_arctic.parse_post(_post(1, NOW, selftext="[removed]"), "stocks", 12)
    assert post["source_id"] == "t3_p1" and post["source"] == "reddit_arctic" and post["body"] is None
    assert post["title"] == "Post 1 about $NVDA & AMD"
    assert post["score"] is None and post["num_comments"] is None  # captured 5 s after posting
    assert post["permalink"] == "https://www.reddit.com/r/stocks/comments/p1/post/"
    assert post["created_utc"] == datetime.fromtimestamp(NOW, tz=timezone.utc)
    aged = reddit_arctic.parse_post(_post(2, NOW, retrieved_on=NOW + 13 * HOUR, score=250, num_comments=40), "stocks", 12)
    assert aged["score"] == 250 and aged["num_comments"] == 40


def test_parse_comment_skips_deleted_and_automoderator():
    assert reddit_arctic.parse_comment(_comment(1, NOW, "p1", body="[deleted]"), 12) is None
    assert reddit_arctic.parse_comment(_comment(1, NOW, "p1", author="AutoModerator"), 12) is None
    assert reddit_arctic.parse_comment(_comment(1, NOW, "p1", link_id=None), 12) is None
    comment = reddit_arctic.parse_comment(_comment(1, NOW, "p1", author="[deleted]"), 12)
    assert comment["source_id"] == "t1_c1" and comment["post_source_id"] == "t3_p1" and comment["author"] is None


def test_fetch_newer_pages_back_to_the_stopping_point():
    posts = [_post(i, NOW - i * 60) for i in range(250)]
    api = FakeArctic(posts=posts)
    rows, complete = reddit_arctic.fetch_newer(api, "posts", "stocks", NOW - 120 * 60, 10, None, NOW)
    assert complete and len(rows) == 120 and len(api.calls) == 2  # stops on the page that reaches the point
    rows, complete = reddit_arctic.fetch_newer(FakeArctic(posts=posts), "posts", "stocks", 0, 2, None, NOW)
    assert not complete and len(rows) == 199  # page limit: the newest part only (one row repeats per page edge)


def test_ingest_backfills_then_continues_without_duplicates(db_session):
    settings = _settings(ARCTIC_BACKFILL_DAYS=1)
    posts = [_post(1, NOW - 2 * HOUR), _post(2, NOW - 30 * HOUR),  # older than the backfill window
             _post(3, NOW - HOUR, removed_by_category="reddit")]
    comments = [_comment(1, NOW - 600, "p1"), _comment(2, NOW - 500, "unknown"),
                _comment(3, NOW - 400, "p1", author="AutoModerator")]
    api = FakeArctic(posts=posts, comments=comments)
    stats = IngestStats()
    reddit_arctic.ingest_subreddit(db_session, settings, "stocks", api, stats, now=NOW)
    assert [p.source_id for p in db_session.query(SocialPost).all()] == ["t3_p1"]
    assert [c.source_id for c in db_session.query(SocialComment).all()] == ["t1_c1"]  # parent known, not a bot
    assert stats.posts_added == 1 and stats.comments_added == 1 and stats.subreddits_ok == 1
    state = kv.get_json(db_session, "arctic_live:stocks")
    assert state["posts"] == NOW - HOUR - 3600 and state["removed"] == 1  # newest row minus the overlap

    api.rows["posts"].append(_post(4, NOW + 600))
    api.rows["comments"].append(_comment(4, NOW + 700, "p4"))
    stats = IngestStats()
    reddit_arctic.ingest_subreddit(db_session, settings, "stocks", api, stats, now=NOW + 900)
    assert stats.posts_added == 1 and stats.comments_added == 1
    assert db_session.query(SocialPost).count() == 2 and db_session.query(SocialComment).count() == 2


def test_ingest_all_uses_arctic_shift_and_stops_when_it_is_down(db_session, monkeypatch):
    rs.save_reddit_mode(db_session, "arctic")
    rs.save_subreddits(db_session, [{"subreddit": s, "enabled": True, "weight": 1} for s in ("a", "b", "c")])
    db_session.commit()
    api = FakeArctic(fail=True)
    monkeypatch.setattr(reddit_arctic, "client", lambda: api)
    result = reddit_ingest.ingest_all_subreddits(db_session, _settings())
    assert result["mode"] == "arctic" and result["subreddits_ok"] == 0 and result["errors"] == 2
    assert result["rate_limited"] == 1 and {c[1] for c in api.calls} == {"a", "b"}  # gave up after two
    assert kv.get_json(db_session, "subreddit_unavailable:a")["status"] == "arctic_failed"

    api.fail = False
    api.rows["posts"] = [_post(1, int(datetime.now(tz=timezone.utc).timestamp()) - 60)]
    result = reddit_ingest.ingest_all_subreddits(db_session, _settings())
    assert result["subreddits_ok"] == result["subreddits_total"] >= 3
    assert result["posts_added"] == 1  # the same post id in every subreddit: stored once


def test_reddit_mode_from_settings_page_overrides_env(db_session):
    env = _settings(REDDIT_MODE="public_json")
    assert rs.get_reddit_mode(db_session, env) == "public_json"
    rs.save_reddit_mode(db_session, "arctic")
    assert rs.get_reddit_mode(db_session, env) == "arctic"
    rs.save_reddit_mode(db_session, "oauth")  # no credentials: Arctic Shift
    assert rs.get_reddit_mode(db_session, env) == "arctic"
    with pytest.raises(ValueError):
        rs.save_reddit_mode(db_session, "scrape")


def test_settings_page_saves_the_reddit_source(db_session):
    import json

    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import app

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        client = TestClient(app)
        assert 'name="reddit_source"' in client.get("/settings").text
        form = {"subreddits_json": json.dumps([{"subreddit": "stocks", "enabled": True, "weight": 1}]),
                "weights_json": json.dumps({"trend": 0, "sentiment": 0.05, "fundamental": 0.95}),
                "min_market_cap": "50000000", "ingest_sorts": "hot,new", "reddit_source": "rss"}
        assert client.post("/settings", data=form).status_code == 200
        assert kv.get_raw(db_session, rs.KEY_REDDIT_MODE) == "rss"
        assert client.post("/settings", data={**form, "reddit_source": "scrape"}).status_code == 400
    finally:
        app.dependency_overrides.clear()
