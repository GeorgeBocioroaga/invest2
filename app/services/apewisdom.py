"""ApeWisdom client (decision D2): how often each ticker was mentioned on Reddit in the past 24 hours.

ApeWisdom scans the stock subreddits (r/wallstreetbets, r/stocks, r/investing, r/options, …) twice an hour, posts and
comments, and counts a ticker once per post or comment. Its public API (https://apewisdom.io/api/, no key) lists the
tickers by mentions, 100 per page:
    {"count", "pages", "current_page", "results": [{"rank", "ticker", "name", "mentions", "upvotes",
                                                    "rank_24h_ago", "mentions_24h_ago"}]}
Counts only, no texts: the sentiment still comes from the posts the app reads itself. No terms or rate limits are
published, so the app asks politely: a couple of pages every 30 minutes, an honest User-Agent, a pause between pages.
"""

from __future__ import annotations

import html
import logging
import time
from typing import Any

import httpx

logger = logging.getLogger(__name__)

API_URL = "https://apewisdom.io/api/v1.0/filter/{filter}/page/{page}"
USER_AGENT = "invest2/1.0 (personal research app)"
PAGE_PAUSE_SECONDS = 1.0


class ApeWisdomError(RuntimeError):
    pass


def _int(value: Any) -> int | None:
    try:
        return int(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def parse_page(data: Any) -> list[dict[str, Any]]:
    """The results of one API page, cleaned: upper-case ticker, unescaped name, integer counts (the API has sent them
    both as strings and as numbers)."""
    rows = []
    results = data.get("results") if isinstance(data, dict) else None
    for item in results if isinstance(results, list) else []:
        if not isinstance(item, dict):
            continue
        ticker = str(item.get("ticker") or "").strip().upper()
        mentions = _int(item.get("mentions"))
        if not ticker or mentions is None:
            continue
        rows.append({
            "ticker": ticker,
            "name": html.unescape(str(item.get("name") or "")).strip() or None,
            "rank": _int(item.get("rank")),
            "mentions": mentions,
            "upvotes": _int(item.get("upvotes")),
            "rank_24h_ago": _int(item.get("rank_24h_ago")),
            "mentions_24h_ago": _int(item.get("mentions_24h_ago")),
        })
    return rows


def fetch_mentions(filter_name: str = "all-stocks", pages: int = 2, client: httpx.Client | None = None,
                   pause: float = PAGE_PAUSE_SECONDS, timeout: float = 20.0) -> list[dict[str, Any]]:
    """The first `pages` pages (100 tickers each) of a filter, most mentioned first. Raises ApeWisdomError when the
    first page fails; a later page that fails only ends the list early."""
    own = client is None
    client = client or httpx.Client(headers={"User-Agent": USER_AGENT, "Accept": "application/json"}, timeout=timeout)
    rows: list[dict[str, Any]] = []
    try:
        for page in range(1, max(1, pages) + 1):
            if page > 1 and pause:
                time.sleep(pause)
            url = API_URL.format(filter=filter_name, page=page)
            try:
                response = client.get(url)
                if response.status_code != 200:
                    raise ApeWisdomError(f"ApeWisdom answered {response.status_code}")
                data = response.json()
            except (httpx.HTTPError, ValueError, ApeWisdomError) as exc:
                if page == 1:
                    raise ApeWisdomError(str(exc) or exc.__class__.__name__) from exc
                logger.warning("apewisdom_page_failed", extra={"page": page, "error": str(exc)[:200]})
                break
            rows.extend(parse_page(data))
            if page >= int(data.get("pages") or 1):
                break
    finally:
        if own:
            client.close()
    return rows
