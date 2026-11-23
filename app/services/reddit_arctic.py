"""Live Reddit ingestion from the Arctic Shift archive (Reddit source "arctic", the default without OAuth), in place
of Reddit's RSS feeds, which refuse automated readers (blocked since 15.11.2026).

The archive (https://arctic-shift.photon-reddit.com) picks up posts and comments seconds after they are posted.
Each run, per subreddit:
  - posts: everything newer than where the last run stopped (the first run reads the past ARCTIC_BACKFILL_DAYS, the
    window of the Reddit score), newest first, at most ARCTIC_POST_PAGES pages of 100. Posts removed by the
    moderators or by Reddit's spam filter (about a quarter in r/wallstreetbets) are left out, as the feeds did;
  - comments: the newest ones (at most ARCTIC_COMMENT_PAGES pages of 100, from the past ARCTIC_COMMENT_HOURS), like
    the RSS comment feed; only comments on posts the app has (the post page links to them); AutoModerator is skipped.
Each run re-reads the last ARCTIC_OVERLAP_MINUTES (rows reaching the archive late); the IDs keep them single.
Votes: the archive records them when it picks a post up, seconds after posting (almost always 0 or 1), so they are
kept only when captured at least ARCTIC_SCORE_MIN_AGE_HOURS later; otherwise unknown, as with the feeds.
"""

from __future__ import annotations

import html
import logging
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db import kv
from app.db.models import SocialPost
from app.services.arctic_shift import PAGE_LIMIT, ArcticShift

logger = logging.getLogger(__name__)

SOURCE = "reddit_arctic"
REDDIT = "https://www.reddit.com"
COMMENT_FIELDS = "id,body,author,created_utc,retrieved_on,score,link_id"
LIVE_BACKOFF = (10, 30, 60)  # a live run gives up sooner than the historical import
_GONE = {"[removed]", "[deleted]"}


def _when(ts: Any) -> datetime:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc)


def _votes(row: dict[str, Any], key: str, min_age_hours: float) -> int | None:
    """The vote or comment count, only when the archive captured it long enough after posting."""
    try:
        age = int(row.get("retrieved_on") or 0) - int(row["created_utc"])
    except (TypeError, ValueError):
        return None
    value = row.get(key)
    return int(value) if isinstance(value, (int, float)) and age >= min_age_hours * 3600 else None


def _author(row: dict[str, Any]) -> str | None:
    author = row.get("author")
    return None if not author or author in _GONE else str(author)


def parse_post(row: dict[str, Any], subreddit: str, min_age_hours: float) -> dict[str, Any] | None:
    if row.get("removed_by_category"):
        return None
    post_id = str(row["id"])
    body = html.unescape((row.get("selftext") or "").strip())
    permalink = REDDIT + (row.get("permalink") or f"/r/{subreddit}/comments/{post_id}/")
    return {
        "source_id": f"t3_{post_id}",
        "source": SOURCE,
        "subreddit": subreddit,
        "title": html.unescape(row.get("title") or ""),
        "body": None if not body or body in _GONE else body,
        "author": _author(row),
        "created_utc": _when(row["created_utc"]),
        "score": _votes(row, "score", min_age_hours),
        "num_comments": _votes(row, "num_comments", min_age_hours),
        "url": row.get("url") or permalink,
        "permalink": permalink,
    }


def parse_comment(row: dict[str, Any], min_age_hours: float) -> dict[str, Any] | None:
    body = html.unescape((row.get("body") or "").strip())
    link = str(row.get("link_id") or "")
    if not body or body in _GONE or row.get("author") == "AutoModerator" or not link.startswith("t3_"):
        return None
    return {
        "source_id": f"t1_{row['id']}",
        "post_source_id": link,
        "author": _author(row),
        "body": body,
        "created_utc": _when(row["created_utc"]),
        "score": _votes(row, "score", min_age_hours),
    }


def fetch_newer(api: ArcticShift, kind: str, subreddit: str, since: int, max_pages: int, fields: str | None,
                now: int) -> tuple[list[dict[str, Any]], bool]:
    """The rows created after `since`, read backwards from now; (rows, reached `since`). Not reaching it means the
    page limit cut the window (busy subreddits' comments): the newest part is kept, the rest skipped."""
    before, rows, seen = now + 60, [], set()
    for _ in range(max(1, max_pages)):
        page = api.latest(kind, subreddit, before, fields)
        fresh = [r for r in page if r["id"] not in seen]
        seen.update(r["id"] for r in fresh)
        rows.extend(r for r in fresh if int(r["created_utc"]) > since)
        oldest = min((int(r["created_utc"]) for r in page), default=since)
        if len(page) < PAGE_LIMIT or not fresh or oldest <= since:
            return rows, True
        before = oldest + 1  # the same second again: the IDs already seen are dropped above
    return rows, False


def _cursor(rows: list[dict[str, Any]], since: int, overlap: int) -> int:
    return max(int(r["created_utc"]) for r in rows) - overlap if rows else since


def ingest_subreddit(db: Session, settings: Settings, subreddit: str, api: ArcticShift, stats: Any,
                     now: int | None = None) -> None:
    """One subreddit: new posts, then the newest comments; the stopping points are kept in `arctic_live:<sub>`."""
    from app.services.reddit_ingest import upsert_comments, upsert_posts

    now = int(now or time.time())
    key = f"arctic_live:{subreddit}"
    state = kv.get_json(db, key) or {}
    overlap = settings.ARCTIC_OVERLAP_MINUTES * 60
    min_age = settings.ARCTIC_SCORE_MIN_AGE_HOURS

    since = int(state.get("posts") or now - settings.ARCTIC_BACKFILL_DAYS * 86400)
    rows, complete = fetch_newer(api, "posts", subreddit, since, settings.ARCTIC_POST_PAGES, None, now)
    posts = [p for p in (parse_post(r, subreddit, min_age) for r in rows) if p]
    stats.posts_seen += len(posts)
    stats.posts_added += upsert_posts(db, posts, settings.STORE_SELFTEXT)
    state.update(posts=_cursor(rows, since, overlap), posts_complete=complete, removed=len(rows) - len(posts))
    db.commit()

    since = max(int(state.get("comments") or 0), now - settings.ARCTIC_COMMENT_HOURS * 3600)
    rows, complete = fetch_newer(api, "comments", subreddit, since, settings.ARCTIC_COMMENT_PAGES, COMMENT_FIELDS, now)
    comments = [c for c in (parse_comment(r, min_age) for r in rows) if c]
    parents = {c["post_source_id"] for c in comments}
    known = set(db.execute(select(SocialPost.source_id).where(SocialPost.source_id.in_(parents))).scalars()) if parents else set()
    comments = [c for c in comments if c["post_source_id"] in known]
    stats.comments_seen += len(comments)
    stats.comments_added += upsert_comments(db, comments)
    state.update(comments=_cursor(rows, since, overlap), comments_complete=complete,
                 updated_at=datetime.now(tz=timezone.utc).isoformat())
    kv.set_json(db, key, state)
    db.commit()
    stats.subreddits_ok += 1


def client() -> ArcticShift:
    return ArcticShift(backoff=LIVE_BACKOFF)
