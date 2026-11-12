from __future__ import annotations

from dataclasses import dataclass

from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

# ─────────────────────────────────────────────────────────────────────────────
# Lexicon financiar WSB (2026-06)
#
# VADER nu înțelege limbajul specific subreddit-urilor de investiții:
# "tendies", "mooning", "bagholder", "guh" sunt invizibile pentru lexiconul de bază.
# Adăugăm un strat de termeni financiari cu valențe în scala VADER (-4..+4).
# Doar token-uri simple (VADER funcționează pe cuvinte, nu fraze) și doar termeni
# cu sens clar în context financiar, pentru a evita zgomotul.
#
# Dezactivare: WSB_LEXICON_ENABLED=false în .env
# ─────────────────────────────────────────────────────────────────────────────

WSB_LEXICON: dict[str, float] = {
    # Bullish / pozitiv
    "tendies": 2.6,
    "moon": 2.3,
    "mooning": 2.6,
    "rocket": 2.4,
    "stonks": 1.8,
    "hodl": 1.6,
    "hodling": 1.6,
    "brrr": 1.4,
    "undervalued": 2.0,
    "breakout": 1.7,
    "squeeze": 1.6,
    "moass": 2.2,
    "rally": 1.8,
    "rallying": 1.8,
    "upgrade": 1.9,
    "upgraded": 1.9,
    "gains": 1.9,
    "printing": 1.3,
    "bull": 1.5,
    "bullish": 2.4,
    "calls": 0.8,
    # Bearish / negativ
    "bagholder": -2.6,
    "bagholders": -2.6,
    "bagholding": -2.5,
    "guh": -2.8,
    "drilling": -2.2,
    "drilled": -2.2,
    "tanking": -2.4,
    "tanked": -2.4,
    "nuked": -2.6,
    "dump": -2.0,
    "dumping": -2.2,
    "rugpull": -3.0,
    "overvalued": -2.0,
    "downgrade": -1.9,
    "downgraded": -1.9,
    "selloff": -2.0,
    "bankruptcy": -3.0,
    "dilution": -1.8,
    "halted": -1.5,
    "bear": -1.5,
    "bearish": -2.4,
    "puts": -0.8,
    "delisted": -2.8,
    "capitulation": -1.8,
}


def _wsb_enabled() -> bool:
    try:
        from app.core.config import get_settings

        return bool(get_settings().WSB_LEXICON_ENABLED)
    except Exception:
        return True


_analyzer = SentimentIntensityAnalyzer()
if _wsb_enabled():
    _analyzer.lexicon.update(WSB_LEXICON)


@dataclass(frozen=True)
class SentimentResult:
    compound: float
    label: str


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
