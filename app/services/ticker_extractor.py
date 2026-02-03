from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

EXCHANGE_PREFIXES = (
    "NYSE",
    "NASDAQ",
    "NYSEARCA",
    "AMEX",
    "OTC",
    "BATS",
    "TSX",
    "LSE",
    "ASX",
    "FWB",
    "HKEX",
    "SSE",
    "SZSE",
)

EXCLUSIONS = {
    "A",
    "I",
    "AN",
    "THE",
    "AND",
    "OR",
    "CEO",
    "CFO",
    "CTO",
    "GDP",
    "DD",
    "YOLO",
    "AI",
    "EV",
    "IMO",
    "FOMO",
    "ETF",
    "IPO",
    "ATH",
    "USD",
    "SEC",
    "FED",
    "USA",
    "US",
    "UK",
    "EU",
    "APY",
    "APR",
    "NAV",
    "EPS",
    "EOD",
    "YOY",
    "Q1",
    "Q2",
    "Q3",
    "Q4",
    "FY",
    "CEO",
    "CPI",
    "PMI",
    "PPP",
    "ETF",
    "ETN",
    "ETFs",
    "LOL",
    "LMAO",
    "ROFL",
}

EXCHANGE_RE = re.compile(r"\b(?:" + "|".join(EXCHANGE_PREFIXES) + r")\s*[:\-]\s*([A-Z]{1,5}(?:\.[A-Z])?)\b")
DOLLAR_RE = re.compile(r"\$([A-Z]{1,5}(?:\.[A-Z])?)\b")
PLAIN_RE = re.compile(r"\b([A-Z]{2,5}(?:\.[A-Z])?)\b")


@dataclass(frozen=True)
class TickerMatch:
    symbol: str
    context: str


def _normalize(symbol: str) -> str:
    return symbol.strip().upper()


def _make_context(text: str, start: int, end: int, window: int = 40) -> str:
    left = max(start - window, 0)
    right = min(end + window, len(text))
    return text[left:right]


def extract_tickers(text: str, extra_exclusions: Iterable[str] | None = None) -> list[TickerMatch]:
    if not text:
        return []

    exclusions = set(EXCLUSIONS)
    if extra_exclusions:
        exclusions.update({e.upper() for e in extra_exclusions})

    matches: dict[str, TickerMatch] = {}

    for pattern in (EXCHANGE_RE, DOLLAR_RE, PLAIN_RE):
        for match in pattern.finditer(text):
            symbol = _normalize(match.group(1))
            if len(symbol) < 2:
                continue
            if symbol in exclusions:
                continue
            context = _make_context(text, match.start(1), match.end(1))
            matches[symbol] = TickerMatch(symbol=symbol, context=context)

    return list(matches.values())
