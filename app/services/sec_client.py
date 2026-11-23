"""SEC EDGAR HTTP client (client layer): rate limit, contact User-Agent, ticker → CIK map.

SEC policy: a User-Agent with a contact email (SEC_CONTACT_EMAIL) and at most 10 requests/s; this client keeps to
5 requests/s in total, across threads. The domain code that reads filings lives in services/analysis/
(sec_edgar, insiders, earnings_release).
"""

from __future__ import annotations

import threading
import time
from typing import Any

import httpx

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{document}"

TICKER_MAP_TTL = 7 * 24 * 3600

_lock = threading.Lock()
_ticker_map: tuple[float, dict[str, int]] | None = None
_last_request = 0.0


class SecClient:
    def __init__(self, contact_email: str, timeout: float = 20.0) -> None:
        self.headers = {
            "User-Agent": f"invest2 personal research {contact_email}",
            "Accept-Encoding": "gzip, deflate",
        }
        self.timeout = timeout

    def _get(self, url: str) -> httpx.Response:
        global _last_request
        with _lock:  # ≤ 5 cereri/s în total (și între fire de execuție), mult sub limita SEC de 10/s
            wait = 0.2 - (time.monotonic() - _last_request)
            if wait > 0:
                time.sleep(wait)
            _last_request = time.monotonic()
        response = httpx.get(url, headers=self.headers, timeout=self.timeout, follow_redirects=True)
        response.raise_for_status()
        return response

    def _get_json(self, url: str) -> Any:
        return self._get(url).json()

    def get_text(self, url: str) -> str:
        return self._get(url).text

    def cik_for(self, symbol: str) -> int | None:
        global _ticker_map
        now = time.monotonic()
        if _ticker_map is None or now - _ticker_map[0] > TICKER_MAP_TTL:
            data = self._get_json(TICKERS_URL)
            mapping = {str(row["ticker"]).upper(): int(row["cik_str"]) for row in data.values()}
            _ticker_map = (now, mapping)
        return _ticker_map[1].get(symbol.upper().replace(".", "-"))

    def company_facts(self, cik: int) -> dict[str, Any]:
        return self._get_json(FACTS_URL.format(cik=cik))

    def submissions(self, cik: int) -> dict[str, Any]:
        return self._get_json(SUBMISSIONS_URL.format(cik=cik))
