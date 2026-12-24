"""The price momentum component of the score (0–100), from the daily closes in daily_prices.

Why: on the app's stocks over 9 years (price_factors.py, 474 weeks), the 12-month momentum without the last month
(IC +0.052 at 20 days, t 2.9) and the distance to the 52-week high (IC +0.049, t 2.2) predicted the excess return
over SPY, with the same sign in both halves of the period; Reddit attention and tone did not (history_backtest.py).

The score: each stock's percentile among the stocks ranked in the same run, for the 12-month momentum, for the same
divided by the 3-month volatility (WP-08) and for the price over its 52-week high, averaged (a stock with less than a
year of prices: the 6-month momentum alone). Stocks without ~6 months of prices get no momentum score; the score then
uses the neutral middle, 50 (ranking.py). `sector_pct` places the momentum score among the stocks of the same sector
in the run; it is shown, not scored.

The prices: the fundamentals job (daily) brings daily_prices up to date for the candidates and SPY
(`refresh_prices`, one yfinance download per 40 symbols); the ranking only reads the table.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import DailyPrice, Ticker
from app.services.price_factors import factors_at

HISTORY_DAYS = 400  # calendar days of closes kept for each candidate (> 252 trading days)
MIN_TRADING_DAYS = 127  # the 6-month momentum needs 126 days before the last close
YEAR_FACTORS = ("mom_12_1", "mom_12_1_vol", "high_52w")  # averaged in the score of a stock with a year of prices
SHORT_FACTOR = "mom_6_1"  # alone, between 6 and 12 months
FACTORS = (*YEAR_FACTORS, SHORT_FACTOR)
MIN_SECTOR_STOCKS = 3


def _last_weekday(today: date) -> date:
    day = today - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def refresh_prices(db: Session, symbols: list[str], today: date | None = None,
                   download: Callable | None = None) -> dict[str, Any]:
    """Brings the daily closes of the symbols (and SPY) up to the last weekday: symbols without enough history get
    HISTORY_DAYS, the others only the days since their last close (minus a few, for corrections)."""
    from app.services.reddit_history import import_prices

    today = today or date.today()
    wanted = sorted({s.upper() for s in symbols} | {"SPY"})
    rows = db.execute(select(DailyPrice.symbol, func.min(DailyPrice.date), func.max(DailyPrice.date))
                      .where(DailyPrice.symbol.in_(wanted)).group_by(DailyPrice.symbol)).all()
    known = {symbol: (first, last) for symbol, first, last in rows}
    fresh_until = _last_weekday(today)
    full = [s for s in wanted if s not in known or known[s][0] > today - timedelta(days=HISTORY_DAYS - 10)]
    stale = [s for s in wanted if s not in full and known[s][1] < fresh_until]
    result: dict[str, Any] = {"full": len(full), "update": len(stale), "rows": 0}
    kwargs = {"download": download} if download else {}
    if full:
        result["rows"] += import_prices(db, [s for s in full if s != "SPY"], today - timedelta(days=HISTORY_DAYS),
                                        today, **kwargs).get("rows", 0)
    if stale:
        since = min(known[s][1] for s in stale) - timedelta(days=5)
        result["rows"] += import_prices(db, [s for s in stale if s != "SPY"], since, today, **kwargs).get("rows", 0)
    return result


def _closes(db: Session, symbols: list[str], today: date) -> dict[str, list[float]]:
    series: dict[str, list[float]] = defaultdict(list)
    since = today - timedelta(days=HISTORY_DAYS)
    for symbol, close in db.execute(select(DailyPrice.symbol, DailyPrice.close)
                                    .where(DailyPrice.symbol.in_(symbols), DailyPrice.date >= since)
                                    .order_by(DailyPrice.symbol, DailyPrice.date)).all():
        if close:
            series[symbol].append(float(close))
    return series


def _percentiles(values: dict[str, float]) -> dict[str, float]:
    """0–100: the share of the other stocks with a lower value (ties share the middle)."""
    ordered = sorted(values.values())
    n = len(ordered)
    if n == 1:
        return {k: 50.0 for k in values}
    out = {}
    for key, value in values.items():
        below = sum(1 for v in ordered if v < value)
        equal = sum(1 for v in ordered if v == value) - 1
        out[key] = (below + equal / 2) / (n - 1) * 100
    return out


def _sector_percentiles(db: Session, scores: dict[str, float]) -> dict[str, float]:
    """The percentile of each momentum score among the stocks of its sector, where at least MIN_SECTOR_STOCKS of
    them have one."""
    sectors = dict(db.execute(select(Ticker.symbol, Ticker.sector)
                              .where(Ticker.symbol.in_([s.upper() for s in scores]))).all())
    groups: dict[str, dict[str, float]] = defaultdict(dict)
    for symbol, score in scores.items():
        sector = sectors.get(symbol.upper())
        if sector:
            groups[sector][symbol] = score
    return {symbol: round(pct, 1) for group in groups.values() if len(group) >= MIN_SECTOR_STOCKS
            for symbol, pct in _percentiles(group).items()}


def _score(symbol: str, ranks: dict[str, dict[str, float]]) -> float | None:
    parts = [ranks[k][symbol] for k in YEAR_FACTORS if symbol in ranks[k]]
    if not parts and symbol in ranks[SHORT_FACTOR]:
        parts = [ranks[SHORT_FACTOR][symbol]]
    return round(sum(parts) / len(parts), 2) if parts else None


def compute(db: Session, symbols: list[str], today: date | None = None) -> dict[str, dict[str, Any]]:
    """{symbol: {"score": 0–100 or None, "sector_pct": 0–100 or None, "days", and the FACTORS}} for the symbols of one
    run (a stock without ~6 months of prices has only the first three)."""
    today = today or date.today()
    closes = _closes(db, [s.upper() for s in symbols], today)
    series = {symbol: closes.get(symbol.upper(), []) for symbol in symbols}
    factors = {symbol: factors_at(prices, len(prices) - 1) for symbol, prices in series.items()
               if len(prices) >= MIN_TRADING_DAYS}
    ranks = {key: _percentiles({s: f[key] for s, f in factors.items() if f[key] is not None}) for key in FACTORS}
    scores = {symbol: _score(symbol, ranks) for symbol in factors}
    sector_pct = _sector_percentiles(db, {s: score for s, score in scores.items() if score is not None})
    return {symbol: {"score": scores.get(symbol), "sector_pct": sector_pct.get(symbol), "days": len(prices),
                     **{key: round(value, 4) if value is not None else None
                        for key, value in factors.get(symbol, {}).items() if key in FACTORS}}
            for symbol, prices in series.items()}
