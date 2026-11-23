"""Feed-urile RSS publice ale Reddit — sursa implicită când nu există credențiale OAuth.

- /r/{sub}/{sort}/.rss       → postări (titlu, text, autor, dată; fără scor/nr. comentarii)
- /r/{sub}/comments/.rss     → cele mai noi comentarii din subreddit (text, autor, postarea părinte)
"""

from __future__ import annotations

import html
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any

import feedparser
import httpx

from app.core.config import Settings
from app.core.metrics import REDDIT_HTTP_REQUESTS

logger = logging.getLogger(__name__)

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t\r\f\v]+")
_SUBMITTED_BY_RE = re.compile(r"\s*submitted by\s+/u/\S+.*$", re.IGNORECASE | re.DOTALL)
# https://www.reddit.com/r/{sub}/comments/{post_id}/{slug}/{comment_id}/
_COMMENT_LINK_RE = re.compile(r"/r/([^/]+)/comments/([a-z0-9]+)/[^/]*/([a-z0-9]+)/?", re.IGNORECASE)
_POST_LINK_RE = re.compile(r"^(.*?/r/[^/]+/comments/[a-z0-9]+/[^/]*/?)", re.IGNORECASE)


def html_to_text(value: str | None) -> str:
    """HTML din feed → text simplu (paragrafe păstrate ca linii noi)."""
    if not value:
        return ""
    text = re.sub(r"<!--.*?-->", " ", value, flags=re.DOTALL)
    text = re.sub(r"</(p|div|li|h\d|blockquote|pre)>|<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = _SUBMITTED_BY_RE.sub("", text)
    lines = [_WS_RE.sub(" ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _author(entry: Any) -> str | None:
    name = entry.get("author") or (entry.get("author_detail") or {}).get("name")
    if not name:
        return None
    name = str(name).strip()
    for prefix in ("/u/", "u/"):
        if name.startswith(prefix):
            name = name[len(prefix):]
    return name or None


def _parse_datetime(entry: Any) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        value = entry.get(key)
        if value and hasattr(value, "tm_year"):
            return datetime(*value[:6], tzinfo=timezone.utc)
    return None


def _entry_content(entry: Any) -> str:
    content = entry.get("content")
    if content and isinstance(content, list):
        return content[0].get("value") or ""
    return entry.get("summary") or ""


def parse_posts_feed(xml: str, subreddit: str) -> list[dict[str, Any]]:
    feed = feedparser.parse(xml)
    posts: list[dict[str, Any]] = []
    for entry in feed.entries:
        entry_id = str(entry.get("id") or "")
        if not entry_id.startswith("t3_"):
            continue
        link = entry.get("link") or ""
        body = html_to_text(_entry_content(entry))
        posts.append({
            "source_id": entry_id,
            "source": "reddit_rss",
            "subreddit": subreddit,
            "title": html.unescape(entry.get("title") or ""),
            "body": body or None,
            "author": _author(entry),
            "created_utc": _parse_datetime(entry),
            "score": None,
            "num_comments": None,
            "url": link,
            "permalink": link,
        })
    return posts


def parse_comments_feed(xml: str, subreddit: str) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Întoarce (comentarii, postări_părinte_minimale indexate după fullname)."""
    feed = feedparser.parse(xml)
    comments: list[dict[str, Any]] = []
    parents: dict[str, dict[str, Any]] = {}
    for entry in feed.entries:
        entry_id = str(entry.get("id") or "")
        link = entry.get("link") or ""
        match = _COMMENT_LINK_RE.search(link)
        if not entry_id.startswith("t1_") or not match:
            continue
        post_id = f"t3_{match.group(2).lower()}"
        body = html_to_text(_entry_content(entry))
        if not body:
            continue
        created = _parse_datetime(entry)
        comments.append({
            "source_id": entry_id,
            "post_source_id": post_id,
            "author": _author(entry),
            "body": body,
            "created_utc": created,
            "score": None,
        })
        if post_id not in parents:
            # Titlul intrării: "/u/autor on Titlul postării"
            title = html.unescape(entry.get("title") or "")
            if " on " in title:
                title = title.split(" on ", 1)[1]
            post_link_match = _POST_LINK_RE.match(link)
            post_link = post_link_match.group(1) if post_link_match else link
            parents[post_id] = {
                "source_id": post_id,
                "source": "reddit_rss",
                "subreddit": match.group(1) or subreddit,
                "title": title,
                "body": None,
                "author": None,
                "created_utc": created,
                "score": None,
                "num_comments": None,
                "url": post_link,
                "permalink": post_link,
            }
    return comments, parents


class RssRateLimitedError(RuntimeError):
    """Prea multe 429 la rând: oprim rularea ca să nu prelungim penalizarea."""


class RedditRssClient:
    MAX_CONSECUTIVE_429 = 3

    def __init__(self, settings: Settings) -> None:
        self.base_url = settings.REDDIT_BASE_URL.rstrip("/")
        self.timeout = settings.REDDIT_TIMEOUT_SEC
        self.limit = settings.REDDIT_LIMIT
        self.min_delay = settings.REDDIT_RSS_MIN_DELAY_SECONDS
        self.backoff_max = settings.REDDIT_BACKOFF_MAX_SECONDS
        self._last_request_ts = 0.0
        self._consecutive_429 = 0
        self._client = httpx.Client(headers={"User-Agent": settings.REDDIT_USER_AGENT}, follow_redirects=True)

    def _retry_after(self, response: httpx.Response) -> float:
        for header in ("Retry-After", "x-ratelimit-reset"):
            try:
                value = float(response.headers.get(header) or 0)
            except ValueError:
                value = 0
            if value > 0:
                return min(value, self.backoff_max)
        return min(10.0, self.backoff_max)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "RedditRssClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _get(self, path: str) -> str | None:
        url = f"{self.base_url}{path}"
        for attempt in range(2):
            elapsed = time.time() - self._last_request_ts
            if elapsed < self.min_delay:
                time.sleep(self.min_delay - elapsed)
            try:
                response = self._client.get(url, params={"limit": self.limit}, timeout=self.timeout)
            except httpx.RequestError as exc:
                logger.warning("reddit_rss_failed", extra={"url": url, "error": str(exc)})
                return None
            finally:
                self._last_request_ts = time.time()
            REDDIT_HTTP_REQUESTS.labels(status=str(response.status_code)).inc()
            if response.status_code == 429:
                self._consecutive_429 += 1
                if self._consecutive_429 >= self.MAX_CONSECUTIVE_429:
                    raise RssRateLimitedError(url)
                if attempt == 0:
                    time.sleep(self._retry_after(response))
                    continue
            else:
                self._consecutive_429 = 0
            if response.status_code != 200:
                logger.warning("reddit_rss_status", extra={"url": url, "status": response.status_code})
                return None
            return response.text
        return None

    def fetch_posts(self, subreddit: str, sort: str = "hot") -> list[dict[str, Any]] | None:
        xml = self._get(f"/r/{subreddit}/{sort}/.rss")
        return None if xml is None else parse_posts_feed(xml, subreddit)

    def fetch_comments(self, subreddit: str) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]] | None:
        xml = self._get(f"/r/{subreddit}/comments/.rss")
        return None if xml is None else parse_comments_feed(xml, subreddit)
