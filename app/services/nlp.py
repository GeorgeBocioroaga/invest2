from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

TICKER_REGEX = re.compile(r"\$?[A-Z]{1,5}(?:\.[A-Z])?\b")

DEFAULT_EXCLUSIONS = {
    "A",
    "I",
    "US",
    "USA",
    "CEO",
    "CFO",
    "AI",
    "DD",
    "ETF",
    "IPO",
    "ATH",
    "USD",
    "SEC",
    "FED",
    "YOLO",
}

_analyzer = SentimentIntensityAnalyzer()


@dataclass(frozen=True)
class SentimentResult:
    compound: float
    label: str


def extract_tickers(text: str, extra_exclusions: Iterable[str] | None = None) -> list[str]:
    if not text:
        return []

    exclusions = set(DEFAULT_EXCLUSIONS)
    if extra_exclusions:
        exclusions.update({e.upper() for e in extra_exclusions})

    tickers = set()
    for match in TICKER_REGEX.findall(text.upper()):
        symbol = match.lstrip("$")
        if len(symbol) < 2:
            continue
        if symbol in exclusions:
            continue
        tickers.add(symbol)

    return sorted(tickers)


def analyze_sentiment(text: str) -> SentimentResult:
    scores = _analyzer.polarity_scores(text or "")
    compound = float(scores.get("compound", 0.0))
    if compound >= 0.05:
        label = "positive"
    elif compound <= -0.05:
        label = "negative"
    else:
        label = "neutral"
    return SentimentResult(compound=compound, label=label)
