"""Clienți JSON pentru Reddit: endpoint-urile publice (.json) și API-ul oficial OAuth.

Ambele întorc același format de listing, deci parserele de mai jos sunt comune.
ID-urile sunt „fullname"-uri Reddit (t3_xxx pentru postări, t1_xxx pentru comentarii),
același format ca în feed-urile RSS, ca să nu apară duplicate între surse.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from app.core.config import Settings
from app.core.metrics import REDDIT_HTTP_REQUESTS

logger = logging.getLogger(__name__)

TOKEN_URL = "https://www.reddit.com/api/v1/access_token"


class RedditUnavailableError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


class RedditRateLimitError(Exception):
    pass


def _to_datetime(ts: Any) -> datetime | None:
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    return None


def post_fullname(post_id: str) -> str:
    return post_id if post_id.startswith("t3_") else f"t3_{post_id}"


class RedditPublicJsonClient:
    """Endpoint-urile publice www.reddit.com/r/{sub}/{sort}.json (des blocate cu 403)."""

    path_suffix = ".json"

    def __init__(self, settings: Settings, base_url: str | None = None) -> None:
        self.base_url = (base_url or settings.REDDIT_BASE_URL).rstrip("/")
        self.timeout = settings.REDDIT_TIMEOUT_SEC
        self.max_retries = settings.REDDIT_MAX_RETRIES
        self.backoff_base = settings.REDDIT_BACKOFF_BASE_SECONDS
        self.backoff_max = settings.REDDIT_BACKOFF_MAX_SECONDS
        self.user_agent = settings.REDDIT_USER_AGENT
        self.min_delay = max(settings.REDDIT_MIN_DELAY_SECONDS, 60.0 / max(settings.REDDIT_MAX_REQUESTS_PER_MIN, 1))
        self._last_request_ts = 0.0
        self._client = httpx.Client(
            base_url=self.base_url,
            headers={"User-Agent": self.user_agent, "Accept": "application/json"},
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "RedditPublicJsonClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _sleep_if_needed(self) -> None:
        elapsed = time.time() - self._last_request_ts
        if elapsed < self.min_delay:
            time.sleep(self.min_delay - elapsed)

    def _before_request(self) -> None:
        """Hook pentru subclase (ex. reîmprospătarea token-ului OAuth)."""

    def _backoff(self, attempt: int) -> float:
        return min(self.backoff_base * (2 ** attempt), self.backoff_max)

    def _request(self, url: str, params: dict[str, Any]) -> httpx.Response:
        for attempt in range(self.max_retries + 1):
            self._before_request()
            self._sleep_if_needed()
            try:
                response = self._client.get(url, params=params, timeout=self.timeout)
            except httpx.RequestError as exc:
                wait = self._backoff(attempt)
                logger.warning("reddit_request_error", extra={"error": str(exc), "wait": wait, "attempt": attempt + 1})
                time.sleep(wait)
                continue
            finally:
                self._last_request_ts = time.time()

            REDDIT_HTTP_REQUESTS.labels(status=str(response.status_code)).inc()

            if response.status_code in (401, 403, 404):
                raise RedditUnavailableError(response.status_code, f"status_{response.status_code}")
            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After")
                try:
                    wait = float(retry_after) if retry_after else self._backoff(attempt)
                except ValueError:
                    wait = self._backoff(attempt)
                logger.warning("reddit_rate_limited", extra={"wait": wait})
                time.sleep(min(wait, self.backoff_max))
                continue
            if response.status_code >= 500:
                wait = self._backoff(attempt)
                logger.warning("reddit_server_error", extra={"status": response.status_code, "wait": wait})
                time.sleep(wait)
                continue
            if response.status_code != 200:
                raise RuntimeError(f"reddit_status_{response.status_code}")
            return response

        raise RedditRateLimitError("reddit_rate_limited")

    def _get_json(self, url: str, params: dict[str, Any]) -> Any:
        response = self._request(url, params)
        try:
            return response.json()
        except ValueError as exc:
            raise RuntimeError("reddit_invalid_json") from exc

    def fetch_listing(self, subreddit: str, sort: str = "hot", t: str = "day",
                      limit: int = 100, after: str | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit, "raw_json": 1}
        if sort == "top":
            params["t"] = t
        if after:
            params["after"] = after
        return self._get_json(f"/r/{subreddit}/{sort}{self.path_suffix}", params)

    def fetch_comments(self, subreddit: str, post_id: str, limit: int = 100) -> Any:
        """Arborele de comentarii al unei postări (răspuns: [post_listing, comments_listing])."""
        bare_id = post_id.removeprefix("t3_")
        params = {"limit": limit, "depth": 3, "sort": "top", "raw_json": 1}
        return self._get_json(f"/r/{subreddit}/comments/{bare_id}{self.path_suffix}", params)


class RedditOAuthClient(RedditPublicJsonClient):
    """API-ul oficial (oauth.reddit.com), autentificare app-only (client_credentials).

    Necesită o aplicație de tip „script" creată la https://www.reddit.com/prefs/apps
    și REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET în .env.
    """

    path_suffix = ""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings, base_url=settings.REDDIT_OAUTH_BASE_URL)
        self._client_id = settings.REDDIT_CLIENT_ID
        self._client_secret = settings.REDDIT_CLIENT_SECRET
        self._token_expires_at = 0.0

    def _before_request(self) -> None:
        if time.time() < self._token_expires_at:
            return
        response = httpx.post(
            TOKEN_URL,
            auth=(self._client_id, self._client_secret),
            data={"grant_type": "client_credentials"},
            headers={"User-Agent": self.user_agent},
            timeout=self.timeout,
        )
        if response.status_code in (401, 403):
            raise RedditUnavailableError(response.status_code, "oauth_token_rejected")
        response.raise_for_status()
        payload = response.json()
        token = payload.get("access_token")
        if not token:
            raise RedditUnavailableError(401, "oauth_no_token")
        self._client.headers["Authorization"] = f"bearer {token}"
        self._token_expires_at = time.time() + float(payload.get("expires_in", 3600)) - 60


# ── Parsere ──────────────────────────────────────────────────────────────────

def parse_posts(listing_json: dict[str, Any], base_url: str, store_selftext: bool = False,
                source: str = "reddit_public_json") -> list[dict[str, Any]]:
    data = listing_json.get("data") or {}
    posts: list[dict[str, Any]] = []
    for item in data.get("children") or []:
        payload = item.get("data") or {}
        if payload.get("stickied"):
            continue
        raw_id = payload.get("name") or payload.get("id")
        if not raw_id:
            continue
        permalink = payload.get("permalink") or ""
        if permalink and not permalink.startswith("http"):
            permalink = f"{base_url.rstrip('/')}{permalink}"
        posts.append({
            "source_id": post_fullname(raw_id),
            "source": source,
            "subreddit": payload.get("subreddit"),
            "title": payload.get("title") or "",
            "body": (payload.get("selftext") or None) if store_selftext else None,
            "author": payload.get("author"),
            "created_utc": _to_datetime(payload.get("created_utc")),
            "score": payload.get("score"),
            "num_comments": payload.get("num_comments"),
            "url": payload.get("url") or permalink,
            "permalink": permalink or (payload.get("url") or ""),
        })
    return posts


def parse_comments(comments_json: Any, post_source_id: str, max_comments: int = 200) -> list[dict[str, Any]]:
    """Aplatizează arborele de comentarii întors de /comments/{id}."""
    listing = comments_json[1] if isinstance(comments_json, list) and len(comments_json) >= 2 else comments_json
    result: list[dict[str, Any]] = []

    def _walk(node: Any) -> None:
        if not isinstance(node, dict) or len(result) >= max_comments:
            return
        for child in (node.get("data") or {}).get("children") or []:
            if child.get("kind") != "t1":
                continue
            payload = child.get("data") or {}
            body = payload.get("body") or ""
            if body and body not in ("[deleted]", "[removed]") and payload.get("name"):
                result.append({
                    "source_id": payload["name"],
                    "post_source_id": post_source_id,
                    "author": payload.get("author"),
                    "body": body,
                    "created_utc": _to_datetime(payload.get("created_utc")),
                    "score": payload.get("score"),
                })
            if len(result) >= max_comments:
                return
            if isinstance(payload.get("replies"), dict):
                _walk(payload["replies"])

    _walk(listing)
    return result
