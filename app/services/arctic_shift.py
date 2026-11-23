"""Arctic Shift client: Reddit posts and comments from the archive at https://arctic-shift.photon-reddit.com
(API docs: github.com/ArthurHeitmann/arctic_shift/blob/master/api/README.md).

Two uses: the historical import (ING-06) reads post titles in time order (`posts_page`); the live ingestion
(reddit_arctic.py, in place of the blocked RSS feeds) reads the newest posts and comments (`latest`); the archive
picks them up seconds after they are posted. One page of up to 100 rows per request. The service is free and asks to be used considerately: one request a second at most, and on a refusal
(429, or 422 "Timeout. Maybe slow down a bit") the client waits as long as the X-RateLimit-Reset header says,
or backs off, before trying again.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable

import httpx

logger = logging.getLogger(__name__)

BASE_URL = "https://arctic-shift.photon-reddit.com"
USER_AGENT = "invest2/1.0 (personal research app)"
PAGE_LIMIT = 100
BACKOFF_SECONDS = (15, 30, 60, 120, 240)


class ArcticShiftError(RuntimeError):
    pass


class ArcticShift:
    def __init__(self, client: httpx.Client | None = None, pause: float = 1.0,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
                 backoff: tuple[int, ...] = BACKOFF_SECONDS) -> None:
        self.client = client or httpx.Client(base_url=BASE_URL, headers={"User-Agent": USER_AGENT}, timeout=60)
        self.pause, self.sleep, self.clock, self.backoff = pause, sleep, clock, tuple(backoff)
        self.requests = 0
        self._last = -1e9

    def close(self) -> None:
        self.client.close()

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        for attempt, backoff in enumerate((0,) + self.backoff):
            if backoff:
                self.sleep(backoff)
            wait = self.pause - (self.clock() - self._last)
            if wait > 0:
                self.sleep(wait)
            self._last = self.clock()
            self.requests += 1
            try:
                response = self.client.get(path, params=params)
            except httpx.HTTPError as exc:
                logger.warning("arctic_shift_request_failed", extra={"error": str(exc)[:200], "attempt": attempt})
                continue
            if response.status_code == 200:
                try:
                    return response.json()
                except ValueError:
                    logger.warning("arctic_shift_bad_json", extra={"attempt": attempt})
                    continue
            if response.status_code in (422, 429, 500, 502, 503, 504):
                reset = response.headers.get("X-RateLimit-Reset")
                if response.status_code == 429 and reset and reset.isdigit():
                    self.sleep(min(int(reset), 600))
                logger.warning("arctic_shift_refused", extra={"status": response.status_code, "attempt": attempt})
                continue
            raise ArcticShiftError(f"Arctic Shift answered {response.status_code}: {response.text[:200]}")
        raise ArcticShiftError("Arctic Shift kept refusing; try again later")

    def latest(self, kind: str, subreddit: str, before: int, fields: str | None = None,
               limit: int = PAGE_LIMIT) -> list[dict[str, Any]]:
        """Up to `limit` posts or comments (`kind` = "posts" / "comments") of a subreddit created before `before`
        (epoch seconds), newest first: the live ingestion reads backwards from now to where the last run stopped.
        Without `fields` the whole row comes back (needed for `removed_by_category`, which cannot be selected)."""
        params: dict[str, Any] = {"subreddit": subreddit, "before": before, "limit": limit, "sort": "desc"}
        if fields:
            params["fields"] = fields
        data = self._get(f"/api/{kind}/search", params)
        rows = data.get("data") if isinstance(data, dict) else None
        return [row for row in rows or [] if isinstance(row, dict) and row.get("id") and row.get("created_utc")]

    def posts_page(self, subreddit: str, after: int, before: int, limit: int = PAGE_LIMIT) -> list[dict[str, Any]]:
        """Up to `limit` posts of a subreddit created in [after, before) (epoch seconds), oldest first."""
        data = self._get("/api/posts/search", {
            "subreddit": subreddit, "after": after, "before": before, "limit": limit, "sort": "asc",
            "fields": "id,title,created_utc,score",
        })
        rows = data.get("data") if isinstance(data, dict) else None
        return [row for row in rows or [] if isinstance(row, dict) and row.get("id") and row.get("created_utc")]
