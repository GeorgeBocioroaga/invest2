from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.metrics import (
    LAST_REDDIT_INGEST_TS,
    REDDIT_INGEST_ERRORS,
    REDDIT_INGEST_RUNS,
    REDDIT_POSTS_INGESTED,
    REDDIT_SUBREDDITS_UNAVAILABLE,
)
from app.db.models import SettingsKV, SocialPost, SubredditConfig
from app.services.reddit_public_json_client import (
    RedditPublicJsonClient,
    RedditRateLimitError,
    RedditUnavailableError,
    parse_posts,
)
from app.services.reddit_rss_fallback import fetch_rss_posts

logger = logging.getLogger(__name__)


@dataclass
class IngestStats:
    subreddits_total: int = 0
    subreddits_ok: int = 0
    subreddits_unavailable: int = 0
    posts_seen: int = 0
    posts_added: int = 0
    errors: int = 0

    def to_dict(self) -> dict:
        return {
            "subreddits_total": self.subreddits_total,
            "subreddits_ok": self.subreddits_ok,
            "subreddits_unavailable": self.subreddits_unavailable,
            "posts_seen": self.posts_seen,
            "posts_added": self.posts_added,
            "errors": self.errors,
        }


def _get_active_subreddits(db: Session, settings: Settings) -> list[str]:
    configs = db.execute(select(SubredditConfig)).scalars().all()
    if configs:
        existing = {c.subreddit.lower(): c for c in configs}
        enabled = [c.subreddit for c in configs if c.enabled]
        for name in settings.subreddits_list:
            key = name.lower()
            if key not in existing:
                db.add(SubredditConfig(subreddit=name, enabled=True, weight=1.0))
                enabled.append(name)
        if enabled:
            return enabled
        return settings.subreddits_list
    return settings.subreddits_list


def _ensure_subreddit_config(db: Session, name: str) -> None:
    config = db.get(SubredditConfig, name)
    if not config:
        db.add(SubredditConfig(subreddit=name, enabled=True, weight=1.0))


def _mark_unavailable(db: Session, subreddit: str) -> None:
    payload = {
        "status": "unavailable",
        "updated_at": datetime.now(tz=timezone.utc).isoformat(),
    }
    db.merge(SettingsKV(key=f"subreddit_unavailable:{subreddit}", value=json.dumps(payload)))


def _parse_sorts(db: Session, settings: Settings) -> list[str]:
    row = db.get(SettingsKV, "reddit.sorts")
    if row and row.value:
        try:
            payload = json.loads(row.value)
            if isinstance(payload, list):
                sorts = [str(s).strip() for s in payload if str(s).strip()]
                return sorts or ["hot"]
        except Exception:
            pass
        sorts = [s.strip() for s in row.value.split(",") if s.strip()]
        return sorts or ["hot"]

    sorts = [s.strip() for s in settings.REDDIT_LISTING.split(",") if s.strip()]
    return sorts or ["hot"]


def _increment_kv(db: Session, key: str) -> None:
    row = db.get(SettingsKV, key)
    if row:
        try:
            payload = json.loads(row.value)
        except Exception:
            payload = {"count": 0}
    else:
        payload = {"count": 0}
    payload["count"] = int(payload.get("count", 0)) + 1
    payload["updated_at"] = datetime.now(tz=timezone.utc).isoformat()

    if row:
        row.value = json.dumps(payload)
    else:
        db.add(SettingsKV(key=key, value=json.dumps(payload)))


def _rss_fallback(db: Session, settings: Settings, subreddit: str, stats: IngestStats) -> None:
    posts = fetch_rss_posts(subreddit, settings, limit=settings.REDDIT_LIMIT)
    if posts:
        stats.posts_seen += len(posts)
        stats.posts_added += _upsert_posts(db, posts)
    else:
        _mark_unavailable(db, subreddit)


def _upsert_posts(db: Session, posts: list[dict]) -> int:
    added = 0
    for post in posts:
        exists = db.execute(
            select(SocialPost.source_id).where(
                SocialPost.source_id == post["source_id"],
                SocialPost.source == post["source"],
            )
        ).scalar_one_or_none()
        if exists:
            continue

        db.add(SocialPost(**post))
        try:
            db.flush()
            added += 1
        except IntegrityError:
            db.rollback()
            continue
    return added


def ingest_subreddit(db: Session, settings: Settings, subreddit: str, client: RedditPublicJsonClient) -> IngestStats:
    stats = IngestStats(subreddits_total=1)
    _ensure_subreddit_config(db, subreddit)

    if settings.REDDIT_MODE == "rss_fallback":
        _rss_fallback(db, settings, subreddit, stats)
        if stats.posts_seen:
            stats.subreddits_ok = 1
        else:
            stats.subreddits_unavailable = 1
        return stats

    sorts = _parse_sorts(db, settings)
    try:
        for sort in sorts:
            after = None
            for _ in range(settings.REDDIT_MAX_PAGES):
                listing_json = client.fetch_listing(
                    subreddit=subreddit,
                    sort=sort,
                    t=settings.REDDIT_TOP_TIME,
                    limit=settings.REDDIT_LIMIT,
                    after=after,
                )
                posts = parse_posts(listing_json, settings.REDDIT_BASE_URL, settings.STORE_SELFTEXT)
                stats.posts_seen += len(posts)
                stats.posts_added += _upsert_posts(db, posts)

                after = (listing_json.get("data") or {}).get("after")
                if not after:
                    break

        stats.subreddits_ok = 1
    except RedditUnavailableError as exc:
        REDDIT_SUBREDDITS_UNAVAILABLE.inc()
        stats.subreddits_unavailable = 1
        _mark_unavailable(db, subreddit)
        _increment_kv(db, f"reddit_errors:{exc.status_code}")
        logger.warning("reddit_unavailable", extra={"subreddit": subreddit, "status": exc.status_code})
        _rss_fallback(db, settings, subreddit, stats)
    except RedditRateLimitError:
        _increment_kv(db, "reddit_errors:429")
        stats.errors += 1
        logger.warning("reddit_rate_limited", extra={"subreddit": subreddit})
        _rss_fallback(db, settings, subreddit, stats)
    except Exception as exc:
        logger.warning("reddit_ingest_error", extra={"subreddit": subreddit, "error": str(exc)})
        stats.errors += 1
        _rss_fallback(db, settings, subreddit, stats)

    return stats


def ingest_all_subreddits(db: Session, settings: Settings) -> dict:
    REDDIT_INGEST_RUNS.inc()
    overall = IngestStats()

    client = RedditPublicJsonClient(settings)
    try:
        for subreddit in _get_active_subreddits(db, settings):
            stats = ingest_subreddit(db, settings, subreddit, client)
            overall.subreddits_total += stats.subreddits_total
            overall.subreddits_ok += stats.subreddits_ok
            overall.subreddits_unavailable += stats.subreddits_unavailable
            overall.posts_seen += stats.posts_seen
            overall.posts_added += stats.posts_added
            overall.errors += stats.errors

        if overall.posts_added:
            REDDIT_POSTS_INGESTED.inc(overall.posts_added)

        LAST_REDDIT_INGEST_TS.set(datetime.now(tz=timezone.utc).timestamp())
        db.commit()
    except Exception as exc:
        REDDIT_INGEST_ERRORS.inc()
        logger.error("reddit_ingest_failed", extra={"error": str(exc)})
        db.rollback()
    finally:
        client.close()

    return overall.to_dict()
