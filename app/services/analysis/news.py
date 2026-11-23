"""Știri despre o companie din feed-uri RSS publice (titlu + link + sursă).

- Google News RSS: agregă Reuters, Bloomberg, CNBC, WSJ, FT etc. (doar titluri și linkuri;
  conținutul articolelor nu se descarcă — multe au paywall și interzic extragerea automată).
- Yahoo Finance RSS per ticker.
Only credible publishers (credible_sources.py: primary sources and the English financial press) count; stock-promotion
sites (Motley Fool, Zacks, TipRanks …) are dropped; other publishers fill in only when there are fewer than MIN_NEWS
credible stories, marked as unverified. Duplicates (the same title, or the same story) are kept once.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote_plus

import httpx

from app.services.analysis import credible_sources as credible
from app.services.rss_news import GOOGLE_NEWS_URL, YAHOO_URL, parse_google_news, parse_yahoo  # noqa: F401

logger = logging.getLogger(__name__)

USER_AGENT = "invest2/1.0 (personal research app)"

MIN_NEWS = 8  # fewer credible stories than this: other publishers fill in, marked as unverified


def source_tier(source: str | None, domain: str | None = None) -> int | None:
    """1 = credible (primary source, financial press), 3 = other publisher, None = blocked (never shown)."""
    grade = credible.classify(domain or source)
    if grade == "other" and domain:  # the site is unknown: the name may still say it (e.g. "Reuters" via a redirect)
        grade = credible.classify(source)
    if grade == "blocked":
        return None
    return 1 if grade in credible.CREDIBLE else 3


def _short_company_name(name: str | None) -> str:
    if not name:
        return ""
    cleaned = re.sub(r"[,.]?\s+(Inc|Corp|Corporation|Ltd|Limited|plc|N\.V|S\.A|Holdings?|Company|Co|Group)\b.*$",
                     "", name, flags=re.IGNORECASE)
    return cleaned.strip(" ,.")


_TITLE_WORD_RE = re.compile(r"[a-z0-9]+")
_TITLE_STOP = {"the", "and", "for", "with", "from", "that", "this", "its", "are", "was", "has", "have", "will",
               "into", "after", "over", "amid", "says", "said", "stock", "stocks", "share", "shares", "inc", "corp"}
NEAR_DUPLICATE = 0.6  # titles sharing this much of their words tell the same story


def _title_words(title: str) -> set[str]:
    """The words of a title, without a trailing "s" ("rises" = "rise") and without filler words."""
    words = {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in _TITLE_WORD_RE.findall(title.lower())}
    return {w for w in words if len(w) > 2 and w not in _TITLE_STOP}


def _same_story(a: set[str], b: set[str]) -> bool:
    if not a or not b:
        return False
    return len(a & b) / len(a | b) >= NEAR_DUPLICATE


def rank_news(items: list[dict[str, Any]], limit: int = 25) -> list[dict[str, Any]]:
    """The newest first, major sources first on the same day; an exact title repeat and the same story told by
    several outlets (titles with mostly the same words) are kept once: the best-ranked telling."""
    seen: set[str] = set()
    unique = []
    for item in items:
        key = re.sub(r"\W+", " ", item["title"].lower()).strip()[:90]
        tier = source_tier(item.get("source"), item.get("domain"))
        if not key or key in seen or tier is None:  # a blocked copy must not hide a credible telling
            continue
        seen.add(key)
        unique.append({**item, "tier": tier})
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    # cele mai noi primele, apoi sursele majore câștigă la aceeași zi
    unique.sort(key=lambda i: ((i["published"] or epoch).date(), -i["tier"], i["published"] or epoch), reverse=True)
    major = [i for i in unique if i["tier"] <= 2]
    other = [i for i in unique if i["tier"] > 2]
    kept: list[dict[str, Any]] = []
    kept_words: list[set[str]] = []
    for item in major + other:
        if item["tier"] > 2 and len(kept) >= MIN_NEWS:
            break  # enough credible stories: the other publishers are left out
        words = _title_words(item["title"])
        if any(_same_story(words, other_words) for other_words in kept_words):
            continue
        kept.append(item)
        kept_words.append(words)
    return kept[:limit]


def fetch_news(symbol: str, company_name: str | None, days: int = 14, limit: int = 25) -> list[dict[str, Any]]:
    short_name = _short_company_name(company_name)
    query = f'("{short_name}" OR {symbol}) stock when:{days}d' if short_name else f"{symbol} stock when:{days}d"
    items: list[dict[str, Any]] = []
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=15, follow_redirects=True) as client:
        for url, parser in (
            (GOOGLE_NEWS_URL.format(query=quote_plus(query)), parse_google_news),
            (YAHOO_URL.format(symbol=quote_plus(symbol)), parse_yahoo),
        ):
            try:
                response = client.get(url)
                if response.status_code == 200:
                    items.extend(parser(response.text))
                else:
                    logger.warning("news_feed_status", extra={"url": url, "status": response.status_code})
            except httpx.HTTPError as exc:
                logger.warning("news_feed_failed", extra={"url": url, "error": str(exc)})
    return rank_news(items, limit)
