"""Cache on disk for the web pages the local model reads during its research (ANL-21).

A resumed run, a regeneration a few days later or a second read of the same URL in one run takes the page from
`data/cache/pages` instead of downloading it again (a news article does not change; a blocked site stays blocked
for a while). One JSON file per URL, named by the SHA-1 of the URL:

- a page is kept PAGE_CACHE_DAYS (7 by default) with its extracted text (up to the characters asked for);
- a refusal (403, paywall, no readable text) is kept ERROR_HOURS, so the model's retries do not wait for the site;
- beyond MAX_FILES the oldest files are deleted.

The cache never raises: a damaged or unreadable file is a miss.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any, Callable

from app.services import web_search

logger = logging.getLogger(__name__)

ERROR_HOURS = 24
MAX_FILES = 2000


class PageCache:
    def __init__(self, folder: str | Path, ttl_days: float = 7.0, max_files: int = MAX_FILES,
                 clock: Callable[[], float] = time.time) -> None:
        self.folder = Path(folder)
        self.ttl = ttl_days * 86400
        self.max_files = max_files
        self.clock = clock

    def _path(self, url: str) -> Path:
        return self.folder / (hashlib.sha1(url.encode("utf-8")).hexdigest() + ".json")

    def get(self, url: str, max_chars: int) -> dict[str, Any] | None:
        """The cached page ({url, title, date, text, chars}, plus "error" for a cached refusal) or None."""
        try:
            entry = json.loads(self._path(url).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        age = self.clock() - float(entry.get("fetched_at") or 0)
        if entry.get("error"):
            return entry if age < ERROR_HOURS * 3600 else None
        if age >= self.ttl:
            return None
        page = entry.get("page") or {}
        text = page.get("text") or ""
        # the cached text was cut shorter than what is asked now: download again
        if len(text) < min(max_chars, int(page.get("chars") or 0)):
            return None
        return {**page, "text": text[:max_chars]}

    def put(self, url: str, page: dict[str, Any] | None = None, error: str | None = None) -> None:
        entry = {"url": url, "fetched_at": self.clock(), "page": page, "error": error}
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self._path(url)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
            self._trim()
        except OSError as exc:
            logger.info("page_cache_write_failed", extra={"url": url[:200], "error": str(exc)})

    def _trim(self) -> None:
        files = list(self.folder.glob("*.json"))
        if len(files) <= self.max_files:
            return
        files.sort(key=lambda f: f.stat().st_mtime)
        for old in files[:len(files) - self.max_files]:
            old.unlink(missing_ok=True)

    def reader(self, read: Callable[..., dict[str, Any]] = web_search.read_page) -> Callable[..., dict[str, Any]]:
        """A drop-in for web_search.read_page(url, max_chars) that goes through the cache."""
        def cached_read(url: str, max_chars: int = 5000, **kwargs: Any) -> dict[str, Any]:
            hit = self.get(url, max_chars)
            if hit is not None:
                if hit.get("error"):
                    raise web_search.PageError(hit["error"])
                return {**hit, "cached": True}
            try:
                page = read(url, max_chars, **kwargs)
            except web_search.PageError as exc:
                if not getattr(exc, "transient", False):
                    self.put(url, error=str(exc))
                raise
            self.put(url, page=page)
            return page

        return cached_read
