"""Disk cache for SEC EDGAR answers (WP-02, defect F-11), in data/cache/sec/ (SEC_CACHE_DIR).

| kind | file | kept |
|---|---|---|
| company_tickers | company_tickers.json | 7 days |
| submissions | submissions/CIK##########.json | 6 hours (a caller may ask for a fresher copy) |
| companyfacts | companyfacts/CIK##########.json | 24 hours |
| form4 | form4/<accession>.json | forever: a filed Form 4 never changes; the parsed result is stored |
| filings_text | filings_text/<accession>.json | forever: the [S2] extract of a filed 10-Q / 10-K / 20-F (WP-07) |

The age is the file's modification time. Writes go to a temporary file first, then replace the old one, so a reader
never sees half a file; a file that cannot be read counts as missing. `get_or_fetch` lets only one thread download a
key while the others wait for its result (the analysis reads a company's submissions in two threads at once).
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from app.core.config import BASE_DIR, get_settings

logger = logging.getLogger(__name__)

DAY = 24 * 3600
TTL_SECONDS: dict[str, float | None] = {
    "company_tickers": 7 * DAY,
    "submissions": 6 * 3600,
    "companyfacts": DAY,
    "form4": None,
    "filings_text": None,
}
_SAFE_KEY = re.compile(r"[^A-Za-z0-9._-]")


class SecDiskCache:
    def __init__(self, root: Path, enabled: bool = True) -> None:
        self.root = Path(root)
        self.enabled = enabled
        self._locks: dict[tuple[str, str], threading.Lock] = {}
        self._locks_guard = threading.Lock()

    def path(self, kind: str, key: str) -> Path:
        name = _SAFE_KEY.sub("_", key)
        return self.root / f"{name}.json" if kind == "company_tickers" else self.root / kind / f"{name}.json"

    def read(self, kind: str, key: str, max_age: float | None = None, not_before: float | None = None) -> Any | None:
        """The stored value, or None when missing, older than `max_age` seconds (None = any age), written before the
        epoch time `not_before` (a newer filing exists) or unreadable."""
        if not self.enabled:
            return None
        path = self.path(kind, key)
        try:
            written = path.stat().st_mtime
            if max_age is not None and time.time() - written > max_age:
                return None
            if not_before is not None and written < not_before:
                return None
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            logger.info("sec_cache_unreadable", extra={"file": str(path), "error": str(exc)[:200]})
            return None

    def write(self, kind: str, key: str, value: Any) -> None:
        if not self.enabled:
            return
        path = self.path(kind, key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(value, handle, default=str)
            os.replace(tmp, path)
        except OSError as exc:  # a full disk must not stop the analysis
            logger.warning("sec_cache_write_failed", extra={"file": str(path), "error": str(exc)[:200]})

    def _lock(self, kind: str, key: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault((kind, key), threading.Lock())

    def get_or_fetch(self, kind: str, key: str, fetch: Callable[[], Any], max_age: float | None = None,
                     not_before: float | None = None) -> Any:
        """From disk when fresh enough; otherwise one thread fetches and stores it while the others wait."""
        max_age = TTL_SECONDS.get(kind) if max_age is None else max_age
        cached = self.read(kind, key, max_age, not_before)
        if cached is not None:
            return cached
        with self._lock(kind, key):
            cached = self.read(kind, key, max_age, not_before)  # another thread may have stored it meanwhile
            if cached is not None:
                return cached
            value = fetch()
            self.write(kind, key, value)
            return value


_default: SecDiskCache | None = None
_default_guard = threading.Lock()


def default_cache() -> SecDiskCache:
    """The app's cache (SEC_CACHE_DIR, SEC_CACHE_ENABLED); the tests point it at a temporary folder."""
    global _default
    with _default_guard:
        if _default is None:
            settings = get_settings()
            root = Path(settings.SEC_CACHE_DIR)
            _default = SecDiskCache(root if root.is_absolute() else BASE_DIR / root, settings.SEC_CACHE_ENABLED)
        return _default
