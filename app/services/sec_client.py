"""SEC EDGAR HTTP client (client layer): rate limit, contact User-Agent, ticker → CIK map, disk cache.

SEC policy: a User-Agent with a contact email (SEC_CONTACT_EMAIL) and at most 10 requests/s; this client keeps to
5 requests/s in total, across threads. WP-02 (defect F-11):
- one pooled httpx.Client per contact (keep-alive: a Form 4 batch reuses the TLS connection instead of opening 80);
- retries on 429 / 500 / 502 / 503 / 504 and timeouts, after 1, 3 and 8 seconds;
- company_tickers, submissions and companyfacts go through the disk cache (sec_cache.py), so a regeneration or a
  restart does not download them again, and two threads asking for the same submissions make one request.
The domain code that reads filings lives in services/analysis/ (sec_edgar, insiders, earnings_release).
"""

from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import Any, Callable

import httpx

from app.services.sec_cache import SecDiskCache, default_cache

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{document}"

TICKER_MAP_TTL = 7 * 24 * 3600
RETRY_DELAYS = (1, 3, 8)
RETRY_STATUSES = {429, 500, 502, 503, 504}
POOL_LIMITS = httpx.Limits(max_connections=8, max_keepalive_connections=4)

_lock = threading.Lock()
_ticker_map: tuple[float, dict[str, int]] | None = None
_last_request = 0.0
_clients: dict[str, httpx.Client] = {}
_clients_lock = threading.Lock()


def _headers(contact_email: str) -> dict[str, str]:
    return {"User-Agent": f"invest2 personal research {contact_email}", "Accept-Encoding": "gzip, deflate"}


def shared_http(contact_email: str, timeout: float = 20.0) -> httpx.Client:
    """The pooled client of this contact, made on first use and kept for the life of the process."""
    with _clients_lock:
        client = _clients.get(contact_email)
        if client is None or client.is_closed:
            client = httpx.Client(headers=_headers(contact_email), timeout=timeout, follow_redirects=True,
                                  limits=POOL_LIMITS)
            _clients[contact_email] = client
        return client


def _throttle() -> None:
    global _last_request
    with _lock:  # ≤ 5 requests/s in total (across threads too), well under the SEC limit of 10/s
        wait = 0.2 - (time.monotonic() - _last_request)
        if wait > 0:
            time.sleep(wait)
        _last_request = time.monotonic()


class SecClient:
    def __init__(self, contact_email: str, timeout: float = 20.0, cache: SecDiskCache | None = None,
                 http: httpx.Client | None = None, sleep: Callable[[float], None] = time.sleep) -> None:
        self.headers = _headers(contact_email)
        self.timeout = timeout
        self.http = http if http is not None else shared_http(contact_email, timeout)
        self.cache = cache if cache is not None else default_cache()
        self._sleep = sleep

    def _get(self, url: str) -> httpx.Response:
        for attempt in range(len(RETRY_DELAYS) + 1):
            _throttle()
            last = attempt == len(RETRY_DELAYS)
            try:
                response = self.http.get(url, headers=self.headers, timeout=self.timeout)
            except httpx.TimeoutException:
                if last:
                    raise
                self._sleep(RETRY_DELAYS[attempt])
                continue
            if response.status_code in RETRY_STATUSES and not last:
                self._sleep(RETRY_DELAYS[attempt])
                continue
            response.raise_for_status()
            return response
        raise AssertionError("unreachable")  # pragma: no cover

    def _get_json(self, url: str) -> Any:
        return self._get(url).json()

    def get_text(self, url: str) -> str:
        return self._get(url).text

    def cik_for(self, symbol: str) -> int | None:
        global _ticker_map
        now = time.monotonic()
        if _ticker_map is None or now - _ticker_map[0] > TICKER_MAP_TTL:
            data = self.cache.get_or_fetch("company_tickers", "company_tickers", lambda: self._get_json(TICKERS_URL))
            mapping = {str(row["ticker"]).upper(): int(row["cik_str"]) for row in data.values()}
            _ticker_map = (now, mapping)
        return _ticker_map[1].get(symbol.upper().replace(".", "-"))

    def company_facts(self, cik: int, not_before: datetime | None = None) -> dict[str, Any]:
        """The XBRL facts; a copy up to 24 hours old is reused, unless it was written before `not_before` (the
        acceptance time of the company's latest 10-Q / 10-K: its numbers would be missing from the copy)."""
        return self.cache.get_or_fetch("companyfacts", f"CIK{cik:010d}",
                                       lambda: self._get_json(FACTS_URL.format(cik=cik)),
                                       not_before=not_before.timestamp() if not_before else None)

    def submissions(self, cik: int, max_age_hours: float | None = None, force: bool = False) -> dict[str, Any]:
        """The company's filing index; a copy up to 6 hours old (or `max_age_hours`) is reused; `force` downloads."""
        fetch = lambda: self._get_json(SUBMISSIONS_URL.format(cik=cik))  # noqa: E731
        key = f"CIK{cik:010d}"
        if force:
            value = fetch()
            self.cache.write("submissions", key, value)
            return value
        max_age = max_age_hours * 3600 if max_age_hours is not None else None
        return self.cache.get_or_fetch("submissions", key, fetch, max_age)
