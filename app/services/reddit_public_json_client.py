from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

from app.core.config import Settings

logger = logging.getLogger(__name__)


class RedditUnavailableError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


class RedditRateLimitError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)


@dataclass
class RedditListingResult:
    data: dict[str, Any]


def _to_datetime(ts: Any) -> datetime | None:
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    return None


class RedditPublicJsonClient:
    def __init__(self, settings: Settings) -> None:
        self.base_url = settings.REDDIT_BASE_URL.rstrip("/")
        self.timeout = settings.REDDIT_TIMEOUT_SEC
        self.max_retries = settings.REDDIT_MAX_RETRIES
        self.backoff_base = settings.REDDIT_BACKOFF_BASE_SECONDS
        self.backoff_max = settings.REDDIT_BACKOFF_MAX_SECONDS
        self.user_agent = settings.REDDIT_USER_AGENT
        self.min_delay = max(settings.REDDIT_MIN_DELAY_SECONDS, 60.0 / max(settings.REDDIT_MAX_REQUESTS_PER_MIN, 1))

        self._last_request_ts = 0.0
        self._client = httpx.Client(
            base_url=self.base_url,
            headers={
                "User-Agent": self.user_agent,
                "Accept": "application/json",
            },
        )

    def close(self) -> None:
        self._client.close()

    def _sleep_if_needed(self) -> None:
        elapsed = time.time() - self._last_request_ts
        if elapsed < self.min_delay:
            time.sleep(self.min_delay - elapsed)

    def _request(self, url: str, params: dict[str, Any]) -> httpx.Response:
        for attempt in range(self.max_retries + 1):
            self._sleep_if_needed()
            try:
                response = self._client.get(url, params=params, timeout=self.timeout)
            except httpx.RequestError as exc:
                wait = min(self.backoff_base * (2**attempt), self.backoff_max)
                logger.warning(
                    "reddit_request_error",
                    extra={"error": str(exc), "wait": wait, "attempt": attempt + 1},
                )
                time.sleep(wait)
                continue

            self._last_request_ts = time.time()

            if response.status_code in (403, 404):
                raise RedditUnavailableError(response.status_code, f"status_{response.status_code}")

            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After")
                if retry_after:
                    try:
                        wait = float(retry_after)
                    except ValueError:
                        wait = self.backoff_base
                else:
                    wait = min(self.backoff_base * (2**attempt), self.backoff_max)
                logger.warning(
                    "reddit_rate_limited",
                    extra={"status": response.status_code, "wait": wait},
                )
                time.sleep(wait)
                continue

            if response.status_code >= 500:
                wait = min(self.backoff_base * (2**attempt), self.backoff_max)
                logger.warning(
                    "reddit_server_error",
                    extra={"status": response.status_code, "wait": wait},
                )
                time.sleep(wait)
                continue

            if response.status_code != 200:
                raise RuntimeError(f"reddit_status_{response.status_code}")

            return response

        raise RedditRateLimitError("reddit_rate_limited")

    def fetch_listing(
        self,
        subreddit: str,
        sort: str = "hot",
        t: str = "day",
        limit: int = 100,
        after: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if sort == "top":
            params["t"] = t
        if after:
            params["after"] = after

        url = f"/r/{subreddit}/{sort}.json"
        response = self._request(url, params)
        try:
            return response.json()
        except ValueError as exc:
            raise RuntimeError("reddit_invalid_json") from exc


def parse_posts(listing_json: dict[str, Any], base_url: str, store_selftext: bool = False) -> list[dict[str, Any]]:
    data = listing_json.get("data") or {}
    children = data.get("children") or []
    posts: list[dict[str, Any]] = []

    for item in children:
        payload = item.get("data") or {}
        if payload.get("stickied"):
            continue

        source_id = payload.get("id")
        if not source_id:
            continue

        permalink = payload.get("permalink") or ""
        if permalink and not permalink.startswith("http"):
            permalink = f"{base_url}{permalink}"

        created_dt = _to_datetime(payload.get("created_utc"))

        posts.append(
            {
                "source_id": source_id,
                "source": "reddit_public_json",
                "subreddit": payload.get("subreddit"),
                "title": payload.get("title") or "",
                "body": payload.get("selftext") if store_selftext else None,
                "author": payload.get("author"),
                "created_utc": created_dt,
                "score": payload.get("score"),
                "num_comments": payload.get("num_comments"),
                "url": payload.get("url") or permalink,
                "permalink": permalink or (payload.get("url") or ""),
            }
        )

    return posts
