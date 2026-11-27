"""Prices for the live backtest (WP-03, defect F-05): every return is measured on the adjusted daily closes in
daily_prices (the same basis for the entry and the exit; splits and dividends cannot distort it), and also in
trading days on SPY's calendar (+1, +5, +10, +20, +60 sessions).

- load_closes(): the closes of the symbols from one query.
- missing_symbols() / download_missing(): yfinance only for the symbols without the closes the outcomes need, in one
  batched download that is stored in daily_prices at once (reddit_history.import_prices), so it is never repeated.
- fill_trading(): the trading-day returns of one outcome, kept in its extra_json ("trading_returns", with the entry
  day and close in "trading_entry"); "trading_done" once every horizon is known or the outcome is too old.
"""

from __future__ import annotations

import logging
from bisect import bisect_left
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import DailyPrice

logger = logging.getLogger(__name__)

BENCHMARK = "SPY"
TRADING_HORIZONS = (1, 5, 10, 20, 60)
GIVE_UP_DAYS = 120  # an outcome this old without every trading horizon (delisted, no prices) is left as it is
NEEDED_DAYS = 95  # calendar days after a signal that its longest horizon (60 sessions) needs
_GAP = 7  # a close is looked for at most this many days around a date (weekends, holidays, halts)


def load_closes(db: Session, symbols: set[str] | list[str], since: date) -> dict[str, dict[date, float]]:
    wanted = sorted(set(symbols))
    closes: dict[str, dict[date, float]] = defaultdict(dict)
    for start in range(0, len(wanted), 800):  # SQLite: at most ~999 parameters per query
        chunk = wanted[start:start + 800]
        for symbol, day, close in db.execute(select(DailyPrice.symbol, DailyPrice.date, DailyPrice.close)
                                             .where(DailyPrice.symbol.in_(chunk), DailyPrice.date >= since)).all():
            closes[symbol][day] = close
    return dict(closes)


def last_weekday(today: date) -> date:
    day = today - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def missing_symbols(closes: dict[str, dict[date, float]], needed_until: dict[str, date], today: date) -> list[str]:
    """The symbols whose closes stop before the day their outcomes need (never later than the last weekday)."""
    newest_possible = last_weekday(today)
    missing = []
    for symbol, until in sorted(needed_until.items()):
        have = closes.get(symbol)
        if not have or max(have) < min(until, newest_possible):
            missing.append(symbol)
    return missing


def download_missing(db: Session, symbols: list[str], closes: dict[str, dict[date, float]], start: date,
                     today: date, download: Callable[..., Any] | None = None) -> int:
    """One batched yfinance download for `symbols` (from their last stored close, or `start`), stored in
    daily_prices; `closes` is reloaded for them. Returns how many symbols were asked for."""
    from app.services.reddit_history import import_prices

    if not symbols:
        return 0
    since = min((max(closes[s]) - timedelta(days=5)) if closes.get(s) else start for s in symbols)
    others = [s for s in symbols if s != BENCHMARK]
    try:
        kwargs = {"download": download} if download is not None else {}
        import_prices(db, others, since, today, **kwargs)  # SPY is always part of the download
    except Exception as exc:  # no network: the outcomes wait for the next run
        logger.warning("outcome_prices_download_failed", extra={"symbols": len(symbols), "error": str(exc)[:200]})
        return 0
    closes.update(load_closes(db, set(symbols) | {BENCHMARK}, start))
    return len(others)


def close_on_or_after(closes: dict[date, float], day: date) -> float | None:
    for offset in range(_GAP):
        value = closes.get(day + timedelta(days=offset))
        if value is not None:
            return value
    return None


def close_on_or_before(closes: dict[date, float], day: date) -> float | None:
    for offset in range(_GAP):
        value = closes.get(day - timedelta(days=offset))
        if value is not None:
            return value
    return None


def fill_trading(extra: dict[str, Any], symbol_closes: dict[date, float], bench_closes: dict[date, float],
                 calendar: list[date], as_of: date, today: date) -> bool:
    """Adds the trading-day returns that are due to `extra` (in place). The entry is the close of the first SPY
    session on or after the signal day; +h is the close h sessions later. True when something changed."""
    returns: dict[str, Any] = extra.setdefault("trading_returns", {})
    changed = False
    first = bisect_left(calendar, as_of)
    entry_day = calendar[first] if first < len(calendar) and calendar[first] <= today else None
    entry = close_on_or_after(symbol_closes, entry_day) if entry_day else None
    bench_entry = bench_closes.get(entry_day) if entry_day else None
    if entry and "trading_entry" not in extra:
        extra["trading_entry"] = {"date": entry_day.isoformat(), "close": entry}
        changed = True
    for horizon in TRADING_HORIZONS:
        key = str(horizon)
        if key in returns or not entry or first + horizon >= len(calendar):
            continue
        target_day = calendar[first + horizon]
        if target_day > today:
            continue
        target = close_on_or_before(symbol_closes, target_day)
        if not target:
            continue
        ret = (target - entry) / entry * 100.0
        row: dict[str, float] = {"ret": round(ret, 3)}
        bench_target = bench_closes.get(target_day)
        if bench_entry and bench_target:
            row["excess"] = round(ret - (bench_target - bench_entry) / bench_entry * 100.0, 3)
        returns[key] = row
        changed = True
    done = all(str(h) in returns for h in TRADING_HORIZONS) or today > as_of + timedelta(days=GIVE_UP_DAYS)
    if done and not extra.get("trading_done"):
        extra["trading_done"] = True
        changed = True
    return changed
