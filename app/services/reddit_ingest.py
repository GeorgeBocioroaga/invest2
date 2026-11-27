"""Orchestrarea ingestiei Reddit: postări + comentarii → social_posts / social_comments.

Moduri (runtime_settings.get_reddit_mode: /settings, apoi REDDIT_MODE din .env):
- arctic      → arhiva Arctic Shift (reddit_arctic.py): postările noi + cele mai noi comentarii; implicit fără OAuth,
                pentru că Reddit blochează feed-urile RSS și JSON publice
- oauth       → API oficial: postări cu scor/nr. comentarii + arborele de comentarii
                pentru cele mai discutate postări din fiecare subreddit
- public_json → endpoint-urile .json publice; la 403/429 cade pe RSS
- rss         → feed-urile RSS: postări + cele mai noi comentarii din subreddit
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.metrics import (
    LAST_REDDIT_INGEST_TS,
    REDDIT_INGEST_ERRORS,
    REDDIT_INGEST_RUNS,
    REDDIT_POSTS_INGESTED,
    REDDIT_SUBREDDITS_UNAVAILABLE,
)
from app.db import kv
from app.db.models import SocialComment, SocialPost
from app.services.reddit_client import (
    RedditOAuthClient,
    RedditPublicJsonClient,
    RedditRateLimitError,
    RedditUnavailableError,
    parse_comments,
    parse_posts,
)
from app.services.reddit_rss import RedditRssClient, RssRateLimitedError
from app.services.runtime_settings import get_active_subreddits, get_reddit_mode, get_reddit_sorts

logger = logging.getLogger(__name__)

# Câmpuri completate ulterior dacă postarea există deja (ex. stub creat din feed-ul de comentarii)
_FILLABLE_POST_FIELDS = ("body", "author", "score", "num_comments")


@dataclass
class IngestStats:
    subreddits_total: int = 0
    subreddits_ok: int = 0
    subreddits_unavailable: int = 0
    posts_seen: int = 0
    posts_added: int = 0
    comments_seen: int = 0
    comments_added: int = 0
    errors: int = 0
    rate_limited: int = 0

    def merge(self, other: "IngestStats") -> None:
        for key, value in asdict(other).items():
            setattr(self, key, getattr(self, key) + value)

    def to_dict(self) -> dict:
        return asdict(self)


def _mark_unavailable(db: Session, subreddit: str, status: int | str) -> None:
    kv.set_json(db, f"subreddit_unavailable:{subreddit}", {
        "status": status,
        "updated_at": datetime.now(tz=timezone.utc).isoformat(),
    })


def upsert_posts(db: Session, posts: list[dict[str, Any]], store_selftext: bool = True) -> int:
    if not posts:
        return 0
    ids = [p["source_id"] for p in posts]
    existing = {p.source_id: p for p in db.execute(select(SocialPost).where(SocialPost.source_id.in_(ids))).scalars()}
    added = 0
    for post in posts:
        if not store_selftext:
            post = {**post, "body": None}
        row = existing.get(post["source_id"])
        if row is None:
            row = SocialPost(**post)
            db.add(row)
            existing[post["source_id"]] = row
            added += 1
            continue
        for field in _FILLABLE_POST_FIELDS:
            value = post.get(field)
            if value is not None and (getattr(row, field) is None or field in ("score", "num_comments")):
                if field in ("title", "body") and getattr(row, field) is None:
                    row.processed_at = None  # new text: the ticker extraction reads the post again (WP-03)
                setattr(row, field, value)
    db.flush()
    return added


def upsert_comments(db: Session, comments: list[dict[str, Any]]) -> int:
    if not comments:
        return 0
    ids = [c["source_id"] for c in comments]
    existing = {c.source_id: c for c in db.execute(select(SocialComment).where(SocialComment.source_id.in_(ids))).scalars()}
    added = 0
    for comment in comments:
        row = existing.get(comment["source_id"])
        if row is None:
            row = SocialComment(**comment)
            db.add(row)
            existing[comment["source_id"]] = row
            added += 1
        elif comment.get("score") is not None:
            row.score = comment["score"]
    db.flush()
    return added


# ── Pe surse ─────────────────────────────────────────────────────────────────

def _ingest_rss(db: Session, settings: Settings, subreddit: str, sorts: list[str],
                rss: RedditRssClient, stats: IngestStats) -> None:
    any_ok = False
    for sort in sorts:
        posts = rss.fetch_posts(subreddit, sort)
        if posts is None:
            continue
        any_ok = True
        stats.posts_seen += len(posts)
        stats.posts_added += upsert_posts(db, posts, settings.STORE_SELFTEXT)
        # commit imediat: nu ținem lock-ul de scriere SQLite peste pauzele dintre cererile RSS (6,5 s)
        db.commit()

    result = rss.fetch_comments(subreddit)
    if result is not None:
        any_ok = True
        comments, parents = result
        # Postările părinte lipsă se creează ca „stub" (titlu + link), ca mențiunile
        # din comentarii să aibă unde să trimită pe pagina de ticker.
        stats.posts_seen += len(parents)
        stats.posts_added += upsert_posts(db, list(parents.values()), settings.STORE_SELFTEXT)
        stats.comments_seen += len(comments)
        stats.comments_added += upsert_comments(db, comments)
        db.commit()

    if any_ok:
        stats.subreddits_ok += 1
    else:
        stats.subreddits_unavailable += 1
        REDDIT_SUBREDDITS_UNAVAILABLE.inc()
        _mark_unavailable(db, subreddit, "rss_failed")


def _ingest_json(db: Session, settings: Settings, subreddit: str, sorts: list[str],
                 client: RedditPublicJsonClient, stats: IngestStats, with_comments: bool) -> None:
    source = "reddit_oauth" if isinstance(client, RedditOAuthClient) else "reddit_public_json"
    seen_posts: dict[str, dict[str, Any]] = {}
    for sort in sorts:
        after = None
        for _ in range(max(1, settings.REDDIT_MAX_PAGES)):
            listing = client.fetch_listing(subreddit, sort=sort, t=settings.REDDIT_TOP_TIME,
                                           limit=settings.REDDIT_LIMIT, after=after)
            posts = parse_posts(listing, settings.REDDIT_BASE_URL, settings.STORE_SELFTEXT, source=source)
            stats.posts_seen += len(posts)
            stats.posts_added += upsert_posts(db, posts, settings.STORE_SELFTEXT)
            db.commit()  # fără lock de scriere în timpul următoarei cereri de rețea
            seen_posts.update({p["source_id"]: p for p in posts})
            after = (listing.get("data") or {}).get("after")
            if not after:
                break

    if with_comments and settings.REDDIT_COMMENT_POSTS_PER_SUB > 0:
        most_discussed = sorted(seen_posts.values(), key=lambda p: p.get("num_comments") or 0, reverse=True)
        for post in most_discussed[: settings.REDDIT_COMMENT_POSTS_PER_SUB]:
            if not post.get("num_comments"):
                break
            try:
                tree = client.fetch_comments(subreddit, post["source_id"], limit=settings.REDDIT_COMMENTS_PER_POST)
            except (RedditUnavailableError, RuntimeError) as exc:
                logger.info("reddit_comments_skipped", extra={"post": post["source_id"], "error": str(exc)})
                continue
            comments = parse_comments(tree, post["source_id"], max_comments=settings.REDDIT_COMMENTS_PER_POST)
            stats.comments_seen += len(comments)
            stats.comments_added += upsert_comments(db, comments)
            db.commit()
    stats.subreddits_ok += 1


class JsonBlockedError(Exception):
    """Endpoint-ul JSON e blocat (401/403): restul rulării trece pe RSS."""


def _close(client: RedditPublicJsonClient | None) -> None:
    if client is not None:
        client.close()


def ingest_subreddit(db: Session, settings: Settings, subreddit: str, sorts: list[str], mode: str,
                     json_client: RedditPublicJsonClient | None, rss: RedditRssClient) -> IngestStats:
    stats = IngestStats(subreddits_total=1)
    if mode == "rss" or json_client is None:
        _ingest_rss(db, settings, subreddit, sorts, rss, stats)
        return stats

    try:
        _ingest_json(db, settings, subreddit, sorts, json_client, stats, with_comments=(mode == "oauth"))
        return stats
    except RedditUnavailableError as exc:
        kv.increment_counter(db, f"reddit_errors:{exc.status_code}")
        logger.warning("reddit_unavailable", extra={"subreddit": subreddit, "status": exc.status_code})
        if exc.status_code in (401, 403):
            raise JsonBlockedError() from exc
    except RedditRateLimitError:
        kv.increment_counter(db, "reddit_errors:429")
        logger.warning("reddit_rate_limited", extra={"subreddit": subreddit})
    except Exception as exc:
        logger.warning("reddit_ingest_error", extra={"subreddit": subreddit, "error": str(exc)})
    stats.errors += 1
    _ingest_rss(db, settings, subreddit, sorts, rss, stats)
    return stats


def ingest_arctic(db: Session, settings: Settings, subreddits: list[str]) -> IngestStats:
    """Arctic Shift, subreddit by subreddit; two failures in a row stop the run (the service is down)."""
    from app.services import reddit_arctic
    from app.services.arctic_shift import ArcticShiftError

    overall, failures = IngestStats(), 0
    api = reddit_arctic.client()
    try:
        for subreddit in subreddits:
            stats = IngestStats(subreddits_total=1)
            try:
                reddit_arctic.ingest_subreddit(db, settings, subreddit, api, stats)
                failures = 0
            except ArcticShiftError as exc:
                db.rollback()
                failures += 1
                stats.errors += 1
                stats.subreddits_unavailable += 1
                REDDIT_SUBREDDITS_UNAVAILABLE.inc()
                _mark_unavailable(db, subreddit, "arctic_failed")
                db.commit()
                logger.warning("arctic_live_failed", extra={"subreddit": subreddit, "error": str(exc)[:200]})
            overall.merge(stats)
            if failures >= 2:
                overall.rate_limited += 1
                break
    finally:
        api.close()
    return overall


def ingest_all_subreddits(db: Session, settings: Settings) -> dict:
    REDDIT_INGEST_RUNS.inc()
    overall = IngestStats()
    mode = get_reddit_mode(db, settings)
    if mode == "arctic":
        try:
            overall = ingest_arctic(db, settings, get_active_subreddits(db, settings))
        except Exception as exc:
            REDDIT_INGEST_ERRORS.inc()
            logger.error("reddit_ingest_failed", extra={"error": str(exc)})
            db.rollback()
            raise
        if overall.posts_added:
            REDDIT_POSTS_INGESTED.inc(overall.posts_added)
        LAST_REDDIT_INGEST_TS.set(datetime.now(tz=timezone.utc).timestamp())
        return {"mode": mode, **overall.to_dict()}
    json_client: RedditPublicJsonClient | None = None
    if mode == "oauth":
        json_client = RedditOAuthClient(settings)
    elif mode == "public_json":
        json_client = RedditPublicJsonClient(settings)
    rss = RedditRssClient(settings)

    try:
        subreddits = get_active_subreddits(db, settings)
        sorts = get_reddit_sorts(db, settings)
        for subreddit in subreddits:
            try:
                try:
                    stats = ingest_subreddit(db, settings, subreddit, sorts, mode, json_client, rss)
                except JsonBlockedError:
                    logger.warning("reddit_json_blocked_switching_to_rss", extra={"mode": mode})
                    _close(json_client)
                    mode, json_client = "rss", None
                    stats = IngestStats(subreddits_total=1, errors=1)
                    _ingest_rss(db, settings, subreddit, sorts, rss, stats)
            except RssRateLimitedError:
                logger.warning("reddit_rss_rate_limited_abort", extra={"subreddit": subreddit})
                overall.rate_limited += 1
                db.commit()
                break
            overall.merge(stats)
            db.commit()  # commit per subreddit: o eroare ulterioară nu pierde tot

        if overall.posts_added:
            REDDIT_POSTS_INGESTED.inc(overall.posts_added)
        LAST_REDDIT_INGEST_TS.set(datetime.now(tz=timezone.utc).timestamp())
    except Exception as exc:
        REDDIT_INGEST_ERRORS.inc()
        logger.error("reddit_ingest_failed", extra={"error": str(exc)})
        db.rollback()
        raise
    finally:
        _close(json_client)
        rss.close()

    return {"mode": mode, **overall.to_dict()}
