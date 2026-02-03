from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import feedparser
import httpx

from app.core.config import Settings

logger = logging.getLogger(__name__)


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if hasattr(value, "tm_year"):
        return datetime(*value[:6], tzinfo=timezone.utc)
    return None


def fetch_rss_posts(subreddit: str, settings: Settings, limit: int = 100) -> list[dict[str, Any]]:
    url = f"{settings.REDDIT_BASE_URL.rstrip('/')}/r/{subreddit}/hot/.rss"
    headers = {"User-Agent": settings.REDDIT_USER_AGENT}
    now = datetime.now(tz=timezone.utc)

    try:
        response = httpx.get(url, headers=headers, timeout=settings.REDDIT_TIMEOUT_SEC)
        response.raise_for_status()
    except Exception as exc:
        logger.warning("reddit_rss_failed", extra={"subreddit": subreddit, "error": str(exc)})
        return []

    feed = feedparser.parse(response.text)
    posts: list[dict[str, Any]] = []

    for entry in feed.entries[:limit]:
        entry_id = entry.get("id") or entry.get("guid") or entry.get("link")
        if not entry_id:
            continue

        created_dt = _parse_datetime(entry.get("published_parsed")) or now
        link = entry.get("link") or ""

        posts.append(
            {
                "source_id": entry_id,
                "source": "reddit_rss",
                "subreddit": subreddit,
                "title": entry.get("title") or "",
                "body": entry.get("summary") or None,
                "author": None,
                "created_utc": created_dt,
                "score": None,
                "num_comments": None,
                "url": link,
                "permalink": link,
            }
        )

    return posts
