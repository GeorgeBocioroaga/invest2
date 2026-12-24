"""Do the classic price factors predict returns on the app's stocks? A backtest on the daily prices (daily_prices:
10 years, the stocks discussed on Reddit plus SPY), to decide whether a price component belongs in the score.

Each week (the last trading day), for every stock with enough history, the factors known from the research:
- mom_12_1  = the return from 12 months to 1 month ago (momentum; the last month is left out)     expected +
- mom_6_1   = the same over 6 months                                                               expected +
- high_52w  = the price over its 52-week high (stocks near their high keep rising: George & Hwang) expected +
- ret_1m    = the return of the last month (short-term reversal)                                    expected −
- vol_3m    = the volatility of the daily returns over 3 months (low volatility does better)       expected −
- mom_12_1_vol = mom_12_1 / vol_3m, the momentum per unit of risk (WP-08)                           expected +
and the excess return over SPY in the next 5, 20 and 60 trading days. Per week: the Spearman correlation (IC), then
the mean, the t-statistic on weeks far enough apart that the return windows do not overlap, the same for the first
and the second half of the period (a real effect shows in both), and the median spread between the top and the
bottom fifth. A factor counts only with |t| ≥ 2 on the independent weeks, the expected sign, and the same sign in both
halves: six factors × three horizons are 18 tests, so one "significant" result by chance is to be expected.

Limits, shown with the result: the universe is the stocks discussed on Reddit today (they lean to winners that still
exist: survivorship), adjusted prices, no costs. Heavy: `python -m app.cli price-factors` computes it and saves it in
settings_kv "price_factor_backtest"; the performance page only reads the cache.
"""

from __future__ import annotations

import bisect
import math
import statistics
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import kv
from app.db.models import DailyPrice
from app.services.backtest import spearman
from app.services.evaluation import MIN_INDEPENDENT, _summary, _verdict
from app.services.ticker_extractor import INDEX_ETFS

CACHE_KEY = "price_factor_backtest"
HORIZONS = (5, 20, 60)  # trading days
MIN_SYMBOLS = 20
FACTORS = ("mom_12_1", "mom_6_1", "high_52w", "ret_1m", "vol_3m", "mom_12_1_vol")
EXPECTED = {"mom_12_1": 1, "mom_6_1": 1, "high_52w": 1, "ret_1m": -1, "vol_3m": -1, "mom_12_1_vol": 1}
MIN_VOL = 0.15  # a very quiet stock (a pending takeover) must not get a huge momentum per unit of risk
LOOKBACK = 252  # trading days of history before the first week


def _prices(db: Session) -> dict[str, tuple[list[date], list[float]]]:
    rows: dict[str, list] = defaultdict(list)
    for symbol, day, close in db.execute(select(DailyPrice.symbol, DailyPrice.date, DailyPrice.close)
                                         .order_by(DailyPrice.symbol, DailyPrice.date)).all():
        if close:
            rows[symbol].append((day, float(close)))
    return {s: ([d for d, _ in pairs], [c for _, c in pairs]) for s, pairs in rows.items()}


def factors_at(closes: list[float], i: int) -> dict[str, float | None]:
    """The factors from the closes up to index i (inclusive); None where the history is too short."""
    def ret(a: int, b: int) -> float | None:
        return closes[b] / closes[a] - 1 if a >= 0 and closes[a] else None

    out: dict[str, float | None] = {
        "mom_12_1": ret(i - 252, i - 21),
        "mom_6_1": ret(i - 126, i - 21),
        "ret_1m": ret(i - 21, i),
        "high_52w": closes[i] / max(closes[i - 251:i + 1]) if i >= 251 else None,
        "vol_3m": None,
        "mom_12_1_vol": None,
    }
    if i >= 63:
        daily = [math.log(closes[k] / closes[k - 1]) for k in range(i - 62, i + 1) if closes[k - 1] > 0]
        out["vol_3m"] = statistics.pstdev(daily) * math.sqrt(252) if len(daily) > 20 else None
    if out["mom_12_1"] is not None and out["vol_3m"] is not None:
        out["mom_12_1_vol"] = out["mom_12_1"] / max(out["vol_3m"], MIN_VOL)
    return out


def _forward(dates: list[date], closes: list[float], i: int, h: int) -> float | None:
    return closes[i + h] / closes[i] - 1 if i + h < len(closes) and closes[i] else None


def _independent(pairs: list[tuple[date, float]], h: int) -> list[float]:
    chosen, last = [], None
    for day, value in pairs:  # h trading days ≈ h * 7 / 5 calendar days apart
        if last is None or (day - last).days >= math.ceil(h * 7 / 5):
            chosen.append(value)
            last = day
    return chosen


def compute(db: Session) -> dict[str, Any]:
    prices = _prices(db)
    spy = prices.get("SPY")
    if not spy or len(spy[0]) <= LOOKBACK + 60:
        return {"available": False}
    spy_dates, spy_closes = spy
    weeks: dict[tuple[int, int], int] = {}
    for k, d in enumerate(spy_dates[LOOKBACK:], start=LOOKBACK):
        weeks[d.isocalendar()[:2]] = k  # the last trading day of each week
    week_idx = sorted(weeks.values())
    stocks = {s: v for s, v in prices.items() if s != "SPY" and s not in INDEX_ETFS}

    ics: dict[tuple[str, int], list[tuple[date, float]]] = defaultdict(list)
    spreads: dict[tuple[str, int], list[tuple[date, float]]] = defaultdict(list)
    observations = 0
    for k in week_idx:
        day = spy_dates[k]
        spy_fwd = {h: _forward(spy_dates, spy_closes, k, h) for h in HORIZONS}
        rows = []
        for dates, closes in stocks.values():
            i = bisect.bisect_right(dates, day) - 1
            if i < 63 or dates[i] != day:  # traded that day, with some history
                continue
            row = factors_at(closes, i)
            for h in HORIZONS:
                fwd = _forward(dates, closes, i, h)
                row[f"r{h}"] = (fwd - spy_fwd[h]) * 100 if fwd is not None and spy_fwd[h] is not None else None
            rows.append(row)
        observations += len(rows)
        for h in HORIZONS:
            for factor in FACTORS:
                usable = [r for r in rows if r[factor] is not None and r[f"r{h}"] is not None]
                if len(usable) < MIN_SYMBOLS:
                    continue
                ic = spearman([r[factor] for r in usable], [r[f"r{h}"] for r in usable])
                if ic is not None:
                    ics[(factor, h)].append((day, ic))
                ordered = sorted(usable, key=lambda r: r[factor])
                fifth = max(1, len(ordered) // 5)
                spreads[(factor, h)].append((day, statistics.median(r[f"r{h}"] for r in ordered[-fifth:])
                                             - statistics.median(r[f"r{h}"] for r in ordered[:fifth])))

    results = []
    for factor in FACTORS:
        for h in HORIZONS:
            pairs = ics.get((factor, h), [])
            half = len(pairs) // 2
            indep = _summary(_independent(pairs, h))
            first, second = _summary(_independent(pairs[:half], h)), _summary(_independent(pairs[half:], h))
            verdict = _verdict(indep)
            sign = EXPECTED[factor]
            holds = (verdict in ("positive", "negative") and (indep["mean"] or 0) * sign > 0
                     and (first["mean"] or 0) * sign > 0 and (second["mean"] or 0) * sign > 0)
            results.append({"factor": factor, "horizon": h, "expected": sign, "all": _summary([v for _, v in pairs]),
                            "independent": indep, "first_half": first, "second_half": second,
                            "spread": _summary([v for _, v in spreads.get((factor, h), [])]),
                            "verdict": verdict, "holds": holds})
    return {
        "available": True,
        "generated_at": datetime.now(tz=timezone.utc).isoformat(timespec="minutes"),
        "start": spy_dates[week_idx[0]].isoformat() if week_idx else None,
        "end": spy_dates[week_idx[-1]].isoformat() if week_idx else None,
        "weeks": len(week_idx),
        "symbols": len(stocks),
        "observations": observations,
        "results": results,
        "min_independent": MIN_INDEPENDENT,
    }


def run_and_store(db: Session) -> dict[str, Any]:
    result = compute(db)
    kv.set_json(db, CACHE_KEY, result)
    db.commit()
    return result


def cached(db: Session) -> dict[str, Any] | None:
    return kv.get_json(db, CACHE_KEY)
