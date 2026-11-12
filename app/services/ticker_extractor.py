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
    # single letters
    "A", "I",
    # articles / conjunctions
    "AN", "THE", "AND", "OR", "BUT", "FOR", "NOR", "YET", "SO",
    "IN", "IS", "IT", "BE", "TO", "DO", "GO", "NO", "ON", "AT",
    "BY", "AS", "OF", "IF", "MY", "WE", "HE", "ME", "UP", "AM",
    # common Reddit noise
    "LOL", "LMAO", "ROFL", "IMO", "IMHO", "TBH", "TLDR", "TL", "DR",
    "YOLO", "FOMO", "FUD", "DD", "OC", "OP", "EDIT",
    # finance acronyms
    "CEO", "CFO", "CTO", "COO", "IPO", "ICO", "SPAC", "ETF", "ETN",
    "ETFs", "MF", "NAV", "AUM", "FCF", "EBIT", "EBITDA", "ROE", "ROA",
    "PEG", "EPS", "PE", "PS", "IV", "OI", "ITM", "OTM", "ATM",
    # economic indicators
    "GDP", "GNP", "CPI", "PPI", "PCE", "PMI", "PPP", "ISM", "NFP",
    "FED", "FOMC", "ECB", "IMF", "WTO", "SEC", "CFTC", "FINRA",
    # currencies / regions
    "USD", "EUR", "GBP", "JPY", "CAD", "AUD", "CHF", "CNY", "CNH",
    "USA", "US", "UK", "EU", "EM", "DM",
    # time / generic
    "ATH", "ATL", "YOY", "QOQ", "MOM", "EOD", "APY", "APR",
    "FY", "Q1", "Q2", "Q3", "Q4", "YTD",
    # AI / tech buzzwords often capitalized
    "AI", "ML", "LLM", "API", "SaaS", "IaaS", "PaaS",
    # common words that look like tickers
    "DEEP", "HIGH", "JUST", "ALSO", "MANY", "SOME", "WILL", "SAYS",
    "DATA", "NEAR", "OVER", "BACK", "SAID", "HELP", "LONG", "CALL",
    "PUTS", "GOOD", "VERY", "PART", "BEST", "NEXT", "MOST", "LAST",
    "FROM", "YOUR", "HAVE", "BEEN", "DOES", "THEN", "WHEN", "WITH",
    "THIS", "THAT", "THEY", "ALSO", "INTO", "THAN", "MORE", "MUCH",
    "WANT", "NEED", "TAKE", "MAKE", "LIKE", "KNOW", "WORK", "TIME",
    "WELL", "ONLY", "JUST", "EVEN", "BOTH", "EACH", "HERE", "THERE",
    "ABOUT", "AGAIN", "READY", "STOCK", "TRADE", "SPACE", "FUNDS",
    "THEIR", "BANK", "HURT", "FIRED", "MIKE", "CNBC", "NEWS",
    # country/index codes
    "FTSE", "DAX", "NIKKEI", "KOSPI", "HANG",
    # other common false positives
    "GAAP", "IFRS", "CAGR", "WACC", "DCF", "CAPM", "LBO", "MBO",
    "MUSK", "TRUMP", "BIDEN",
    # crypto abbreviations
    "BTC", "ETH", "XRP", "SOL", "DOT", "ADA",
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
