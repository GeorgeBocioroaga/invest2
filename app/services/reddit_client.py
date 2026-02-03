from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import Settings
from app.core.metrics import REDDIT_HTTP_REQUESTS

logger = logging.getLogger(__name__)


@dataclass
class RedditResult:
    status: str  # ok | unavailable | error
    posts: list[dict[str, Any]]
    error: str | None = None


class RedditClient:
    def __init__(self, settings: Settings) -> None:
        self.base_url = settings.REDDIT_BASE_URL.rstrip("/")
        self.timeout = settings.REDDIT_TIMEOUT_SEC
        self.min_delay = settings.REDDIT_MIN_DELAY_SECONDS
        self.max_retries = settings.REDDIT_MAX_RETRIES
        self.backoff_base = settings.REDDIT_BACKOFF_BASE_SECONDS
        self.backoff_max = settings.REDDIT_BACKOFF_MAX_SECONDS
        self.user_agent = settings.REDDIT_USER_AGENT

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

    def _request(self, url: str, params: dict[str, Any]) -> httpx.Response | None:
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
            REDDIT_HTTP_REQUESTS.labels(status=str(response.status_code)).inc()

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

            return response

        return None

    def fetch_listing(
        self,
        subreddit: str,
        listing: str,
        limit: int,
        top_time: str,
        max_pages: int = 1,
    ) -> RedditResult:
        posts: list[dict[str, Any]] = []
        after = None

        for _ in range(max_pages):
            params: dict[str, Any] = {"limit": limit}
            if listing == "top":
                params["t"] = top_time
            if after:
                params["after"] = after

            url = f"/r/{subreddit}/{listing}.json"
            response = self._request(url, params)
            if response is None:
                return RedditResult(status="error", posts=posts, error="request_failed")

            if response.status_code in (403, 404, 429):
                return RedditResult(
                    status="unavailable",
                    posts=posts,
                    error=f"status_{response.status_code}",
                )

            if response.status_code != 200:
                return RedditResult(status="error", posts=posts, error=f"status_{response.status_code}")

            try:
                payload = response.json()
            except ValueError:
                return RedditResult(status="error", posts=posts, error="invalid_json")

            data = payload.get("data") or {}
            children = data.get("children") or []
            posts.extend(children)
            after = data.get("after")
            if not after:
                break

        return RedditResult(status="ok", posts=posts)
