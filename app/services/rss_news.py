"""Public RSS news feeds (client layer): Google News search and Yahoo Finance headlines, parsed to
{title, url, source, published}. Used by the company analysis (analysis/news.py) and by the local model's news
search (web_search.py)."""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import feedparser

GOOGLE_NEWS_URL = "https://news.google.com/rss/search?q={query}&hl=en-US&gl=US&ceid=US:en"
YAHOO_URL = "https://feeds.finance.yahoo.com/rss/2.0/headline?s={symbol}&region=US&lang=en-US"

_TITLE_SOURCE_RE = re.compile(r"\s+-\s+([^-]+)$")


def _host(url: str | None) -> str:
    host = (urlsplit(url or "").hostname or "").lower()
    return host.removeprefix("www.")


def _published(entry: Any) -> datetime | None:
    value = entry.get("published_parsed") or entry.get("updated_parsed")
    if value and hasattr(value, "tm_year"):
        return datetime(*value[:6], tzinfo=timezone.utc)
    return None


def parse_google_news(xml: str) -> list[dict[str, Any]]:
    items = []
    for entry in feedparser.parse(xml).entries:
        title = html.unescape(entry.get("title") or "")
        source = (entry.get("source") or {}).get("title")
        domain = _host((entry.get("source") or {}).get("href"))  # the publisher's site, e.g. https://www.reuters.com
        match = _TITLE_SOURCE_RE.search(title)
        if match:  # Google adaugă " - Sursa" la finalul titlului
            source = source or match.group(1).strip()
            title = title[: match.start()].strip()
        items.append({"title": title, "url": entry.get("link") or "", "source": source or "Google News",
                      "domain": domain, "published": _published(entry)})
    return items


def parse_yahoo(xml: str) -> list[dict[str, Any]]:
    """Yahoo's headlines link either to another publisher (fool.com, tikr.com …: that site is the source) or to an
    article hosted by Yahoo, whose publisher the feed does not name (often syndicated stock-promotion pages)."""
    items = []
    for e in feedparser.parse(xml).entries:
        domain = _host(e.get("link"))
        items.append({"title": html.unescape(e.get("title") or ""), "url": e.get("link") or "",
                      "source": "Yahoo Finance" if domain.endswith("yahoo.com") else domain,
                      "domain": domain, "published": _published(e)})
    return items
