"""Extragerea simbolurilor bursiere din text Reddit.

Trei tipuri de potriviri, în ordinea încrederii:
- `exchange`: "NYSE:XYZ", "NASDAQ: XYZ"  → acceptat (inclusiv 1 literă)
- `cashtag`:  "$XYZ" / "$xyz"            → acceptat (inclusiv 1 literă)
- `plain`:    "XYZ" (2–5 majuscule)       → acceptat doar dacă:
    * nu e în EXCLUSIONS (acronime/cuvinte care nu sunt niciodată tickere aici)
    * nu e în AMBIGUOUS_WORDS (cuvinte uzuale care SUNT tickere valide — NOW, ALL, EV…),
      cu excepția cazului în care același text îl folosește și ca $cashtag
    * fraza nu e scrisă integral cu majuscule („WHY I'M BUYING MORE TODAY") — acolo
      potrivirile primesc tipul `shout` și sunt acceptate doar pentru tickere deja
      cunoscute în DB (decizia o ia process_posts, fără apeluri de rețea)

Validarea efectivă (există pe bursă?) se face ulterior în ticker_validator.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

EXCHANGE_PREFIXES = ("NYSE", "NASDAQ", "NYSEARCA", "AMEX", "BATS")

# Nu sunt tickere în contextul nostru, indiferent de formă (fără $).
EXCLUSIONS = {
    # articole / conjuncții / pronume
    "AN", "THE", "AND", "OR", "BUT", "FOR", "NOR", "YET", "SO",
    "IN", "IS", "IT", "BE", "TO", "DO", "GO", "NO", "ON", "AT",
    "BY", "AS", "OF", "IF", "MY", "WE", "HE", "ME", "UP", "AM", "US",
    # zgomot Reddit ("SI" = short interest, almost never the ticker)
    "SI", "LOL", "LMAO", "ROFL", "IMO", "IMHO", "TBH", "TLDR", "TL", "DR", "FAQ",
    "YOLO", "FOMO", "FUD", "DD", "OC", "OP", "EDIT", "PSA", "AMA", "ELI", "WSB",
    "OK", "OMG", "WTF", "IIRC", "AFAIK", "FYI", "ASAP", "NSFW", "BTW", "IDK",
    # acronime financiare
    "CEO", "CFO", "CTO", "COO", "CIO", "IPO", "ICO", "SPAC", "ETF", "ETN",
    "MF", "NAV", "AUM", "FCF", "EBIT", "EBITDA", "ROE", "ROA", "ROI", "ROIC",
    "PEG", "EPS", "PE", "PS", "PB", "IV", "OI", "ITM", "OTM", "ATM", "DTE",
    "IRA", "HSA", "LLC", "INC", "LTD", "CORP", "PLC", "REIT", "MOAT",
    "GAAP", "IFRS", "CAGR", "WACC", "DCF", "CAPM", "LBO", "MBO", "TAM",
    "ESG", "SMA", "EMA", "RSI", "MACD", "VWAP", "HODL", "BTFD", "DCA",
    # indicatori / instituții
    "GDP", "GNP", "CPI", "PPI", "PCE", "PMI", "PPP", "ISM", "NFP",
    "FED", "FOMC", "ECB", "IMF", "WTO", "SEC", "CFTC", "FINRA", "IRS", "FDA",
    "NATO", "OPEC", "WHO", "DOJ", "FTC",
    # valute / regiuni
    "USD", "EUR", "GBP", "JPY", "CAD", "AUD", "CHF", "CNY", "CNH",
    "USA", "UK", "EU", "EM", "DM", "UAE",
    # timp / generic
    "ATH", "ATL", "YOY", "QOQ", "MOM", "EOD", "EOW", "EOY", "APY", "APR",
    "FY", "YTD", "MTD", "AH", "PM", "EST", "PST", "UTC",
    # tehnologie
    "AI", "ML", "LLM", "API", "GPU", "CPU", "SAAS", "IAAS", "PAAS", "EV", "EVS",
    "AGI", "IOT", "VR", "AR", "IT", "PC", "OS", "TV", "USB",
    # indici / media
    "FTSE", "DAX", "NIKKEI", "KOSPI", "HANG", "CNBC", "WSJ", "NYT", "BBC",
    # persoane
    "MUSK", "TRUMP", "BIDEN", "POWELL",
    # crypto
    "BTC", "ETH", "XRP", "SOL", "DOT", "ADA", "DOGE", "NFT",
    # burse
    "NYSE", "NASDAQ", "NYSEARCA", "AMEX", "BATS", "OTC", "OTCMKTS", "LSE", "TSX", "ASX",
}

# Cuvinte uzuale (sau abrevieri) care sunt și tickere valide. Fără $ sunt
# aproape mereu cuvântul, nu acțiunea; cu $ (sau prefix de bursă) se acceptă.
AMBIGUOUS_WORDS = {
    "ALL", "ANY", "ARE", "BIG", "BUY", "CAN", "CAR", "CASH", "COST", "DRIP", "DRAM",
    "EAT", "FAST", "FUN", "GAIN", "GOOD", "HAS", "HOLD", "HOME", "HUGE", "JUST", "KEY",
    "LIFE", "LINK", "LOVE", "LOW", "MAIN", "MOST", "NEW", "NEXT", "NICE", "NOT", "NOW",
    "OLD", "ONE", "OPEN", "OUT", "OWN", "PAY", "PLAY", "PUMP", "REAL", "RUN", "SAFE",
    "SEE", "SELL", "TECH", "TOP", "TRUE", "TWO", "WAY", "WELL", "WIN", "WORK", "YOU",
    "BEST", "LAST", "LONG", "CALL", "PUT", "PUTS", "MOVE", "RISK", "SAVE", "SHOP", "TALK",
    "TEAM", "TELL", "TIME", "VERY", "WANT", "WOW", "ZERO", "FREE", "GO", "HE", "AM",
    "DEEP", "HIGH", "ALSO", "MANY", "SOME", "WILL", "SAYS", "DATA", "NEAR", "OVER",
    "BACK", "SAID", "HELP", "PART", "FROM", "YOUR", "HAVE", "BEEN", "DOES", "THEN",
    "WHEN", "WITH", "THIS", "THAT", "THEY", "INTO", "THAN", "MORE", "MUCH", "NEED",
    "TAKE", "MAKE", "LIKE", "KNOW", "ONLY", "EVEN", "BOTH", "EACH", "HERE", "THERE",
    "ABOUT", "AGAIN", "READY", "STOCK", "TRADE", "SPACE", "FUNDS", "THEIR", "BANK",
    "HURT", "FIRED", "MIKE", "NEWS", "BULL", "BEAR", "MOON", "PEAK", "RATE", "FEE",
    "FEES", "TAX", "TAXES", "LOAN", "DEBT", "EDGE", "CHAT", "TRIP", "POST", "MEME",
    "GOLD", "SILVER", "OIL", "GAS", "CHIP", "CHIPS", "AWAY", "LOT", "LOTS", "ELSE",
    "EASY", "HARD", "SURE", "FAN", "FANS", "HOPE", "BOOM", "DIP", "RIP", "OPTIONS", "WISH", "TRUST",
    # acronime frecvente pe Reddit care sunt și simboluri (observate în date reale)
    "SA", "SK", "AB", "AP", "BH", "HF", "IP", "MX", "NB", "VC", "WW", "CX", "PR", "HR",
    "RE", "IR", "CC", "CD", "AA", "BS", "GG", "OG", "PT", "QA", "UI", "UX", "DC", "LA",
    "NY", "SF", "TX", "CA", "FL", "NIM", "MSR", "FWD", "DYOR", "CAPE", "GLP", "ICE",
    "NXP", "IMC", "DTC", "RSU", "ESPP", "ROTH", "HYSA", "NII", "ARR", "TTM", "NTM",
    "BPS", "CPA", "MBA", "PHD", "USPS", "NASA", "UBI", "DOD", "DOE", "SPX", "NDX", "VIX",
    # TKR-03 (eval/ticker_precision.jsonl): SBC = stock-based compensation, ES = the E-mini S&P futures, BYD and
    # CATL = the Chinese companies (not Boyd Gaming / a US listing), BNY = the bank, whose ticker is BK
    "SBC", "ES", "BYD", "CATL", "BNY",
}

# ETF-uri populare acceptate și fără $. Restul ETF-urilor (care au simboluri scurte
# ce coincid des cu acronime: CAPE, FWD, AIA...) au nevoie de $cashtag.
POPULAR_ETFS = {
    "SPY", "VOO", "IVV", "SPLG", "VTI", "QQQ", "QQQM", "DIA", "IWM", "VT", "VXUS", "VEA", "VWO",
    "SCHD", "SCHG", "SCHB", "SCHX", "VUG", "VTV", "VYM", "VIG", "VGT", "XLK", "XLF", "XLE",
    "XLV", "XLY", "XLP", "XLI", "XLU", "SMH", "SOXX", "SOXL", "TQQQ", "SQQQ", "UPRO", "SPXL",
    "ARKK", "JEPI", "JEPQ", "BND", "AGG", "TLT", "SHY", "IEF", "SGOV", "BIL", "GLD", "IAU",
    "SLV", "USO", "IBIT", "FBTC", "ETHA", "VNQ", "RSP", "MGK", "FXAIX", "VTSAX", "VFIAX",
}

# Broad-market index funds: the benchmark, not an investment idea; they are extracted (the ticker page works) but
# left out of the ranking (requirement TKR-04), unless they are on the watchlist.
INDEX_ETFS = {
    "SPY", "VOO", "IVV", "SPLG", "VTI", "QQQ", "QQQM", "DIA", "IWM", "VT", "VXUS", "VEA", "VWO", "RSP",
    "TQQQ", "SQQQ", "UPRO", "SPXL", "FXAIX", "VTSAX", "VFIAX",
}

# Pentru $cashtag/prefix de bursă excludem doar ce nu e niciodată o acțiune vizată
# ($BTC pe Reddit = bitcoin, nu ETF-ul cu același simbol).
CASHTAG_EXCLUSIONS = {
    "A", "I",  # prea des greșeli de tastare; $F, $T, $C etc. rămân valide
    "USD", "EUR", "GBP", "JPY", "CAD", "AUD", "CHF", "CNY", "CNH",
    "BTC", "ETH", "XRP", "SOL", "DOT", "ADA", "DOGE", "SHIB", "USDT", "USDC",
    "XXX",  # "$xxx per year": a placeholder amount
}

_EXCHANGE_RE = re.compile(
    r"\b(?:" + "|".join(EXCHANGE_PREFIXES) + r")\s*[:\-]\s*([A-Za-z]{1,5}(?:\.[A-Za-z])?)\b"
)
# A suffix of two or more letters is a foreign listing ($WES.AX, RRU.DE, SHOP.TO): not the US ticker; one letter is a
# share class (BRK.B). A contraction after a cashtag ("$py'd" = paid) is a word; the possessive ($NVDA's) is kept.
_FOREIGN_SUFFIX = r"(?!\.[A-Za-z]{2,})"
_CASHTAG_RE = re.compile(r"(?<![\w$])\$([A-Za-z]{1,5}(?:\.[A-Za-z])?)\b" + _FOREIGN_SUFFIX + r"(?![’'][a-rt-z])")
_PLAIN_RE = re.compile(r"(?<![\w$.])([A-Z]{2,5}(?:\.[A-Z])?)\b" + _FOREIGN_SUFFIX)  # not ".AX" in "$WES.AX"
# Plain capitals that are a ticker only outside these contexts: "the 50-day MA" (moving average), "CL A" (share class)
_NOT_A_TICKER = {
    "MA": (re.compile(r"(?:\d|\bday|\bweek|\bhour|\bthe|\bits|\bEMA|\bSMA)\s*-?\s*$", re.IGNORECASE), None),
    "CL": (None, re.compile(r"^\s+[A-C]\b")),
}


def _in_context_not_a_ticker(symbol: str, before: str, after: str) -> bool:
    rule = _NOT_A_TICKER.get(symbol)
    if rule is None:
        return False
    prefix, suffix = rule
    return bool((prefix and prefix.search(before[-20:])) or (suffix and suffix.search(after[:6])))
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_WORD_RE = re.compile(r"[A-Za-z]{2,}")

# O frază e „strigată" dacă are ≥ 4 cuvinte și ≥ 70% din ele sunt integral majuscule
SHOUT_MIN_WORDS = 4
SHOUT_RATIO = 0.7

KIND_EXCHANGE = "exchange"
KIND_CASHTAG = "cashtag"
KIND_PLAIN = "plain"
KIND_SHOUT = "shout"  # majuscule într-o frază „strigată" — încredere mică
_KIND_RANK = {KIND_EXCHANGE: 0, KIND_CASHTAG: 1, KIND_PLAIN: 2, KIND_SHOUT: 3}


@dataclass(frozen=True)
class TickerMatch:
    symbol: str
    context: str
    kind: str = KIND_PLAIN


def _make_context(text: str, start: int, end: int, window: int = 40) -> str:
    return text[max(start - window, 0): min(end + window, len(text))]


def is_shouting(sentence: str) -> bool:
    words = _WORD_RE.findall(sentence)
    if len(words) < SHOUT_MIN_WORDS:
        return False
    upper = sum(1 for w in words if w.isupper())
    return upper / len(words) >= SHOUT_RATIO


def split_sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE_SPLIT_RE.split(text or "") if s and s.strip()]


def extract_tickers(text: str, extra_exclusions: Iterable[str] | None = None) -> list[TickerMatch]:
    if not text:
        return []

    user_exclusions = {e.strip().upper() for e in (extra_exclusions or []) if e and e.strip()}
    exclusions = EXCLUSIONS | user_exclusions
    explicit_exclusions = CASHTAG_EXCLUSIONS | user_exclusions

    matches: dict[str, TickerMatch] = {}

    def _add(symbol: str, kind: str, start: int, end: int) -> None:
        if kind in (KIND_EXCHANGE, KIND_CASHTAG) and symbol in explicit_exclusions:
            return
        current = matches.get(symbol)
        if current is None or _KIND_RANK[kind] < _KIND_RANK[current.kind]:
            matches[symbol] = TickerMatch(symbol=symbol, context=_make_context(text, start, end), kind=kind)

    for m in _EXCHANGE_RE.finditer(text):
        _add(m.group(1).upper(), KIND_EXCHANGE, m.start(1), m.end(1))
    for m in _CASHTAG_RE.finditer(text):
        _add(m.group(1).upper(), KIND_CASHTAG, m.start(1), m.end(1))

    explicit = set(matches)
    offset = 0
    for sentence in split_sentences(text):
        start = text.find(sentence, offset)
        offset = start + len(sentence) if start >= 0 else offset
        kind = KIND_SHOUT if is_shouting(sentence) else KIND_PLAIN
        for m in _PLAIN_RE.finditer(sentence):
            symbol = m.group(1)
            if symbol in explicit:
                continue
            if symbol in exclusions or symbol in AMBIGUOUS_WORDS:
                continue
            if _in_context_not_a_ticker(symbol, sentence[:m.start()], sentence[m.end():]):
                continue
            base = max(start, 0)
            _add(symbol, kind, base + m.start(1), base + m.end(1))

    return list(matches.values())
