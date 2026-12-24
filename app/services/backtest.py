from __future__ import annotations

import json
import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import ScoreSnapshot, SignalOutcome
from app.services.outcome_prices import (
    GIVE_UP_DAYS,
    NEEDED_DAYS,
    TRADING_HORIZONS,
    download_missing,
    fill_trading,
    load_closes,
    missing_symbols,
)

logger = logging.getLogger(__name__)
BENCHMARK_SYMBOL = "SPY"
HORIZONS = (7, 30)  # stored in their own columns
# Shorter horizons (attention effects are short-lived; the research suggests testing 1–20 days), kept in extra_json
EXTRA_HORIZONS = (1, 5, 10, 20)
ALL_HORIZONS = tuple(sorted(HORIZONS + EXTRA_HORIZONS))
PRIOR_DAYS = 20  # the return before the signal: mentions follow price run-ups, so the evaluation controls for it
BACKFILL_SYMBOLS_PER_RUN = 60  # at most this many symbols downloaded per run when daily_prices lacks their closes
CAPTURE_LOOKBACK_DAYS = 7  # the capture reads this many days of snapshots (more after a longer pause)


def _close_on_or_before(hist: dict, target: date) -> float | None:
    """Ultimul preț de închidere la/înainte de data țintă (max 7 zile în urmă)."""
    for offset in range(7):
        p = hist.get(target - timedelta(days=offset))
        if p is not None:
            return p
    return None


def _extra(outcome: SignalOutcome) -> dict[str, Any]:
    try:
        data = json.loads(outcome.extra_json or "{}")
    except ValueError:
        data = {}
    data.setdefault("returns", {})
    return data


def outcome_return(outcome: SignalOutcome, horizon: int, excess: bool = True,
                   basis: str = "calendar") -> float | None:
    """The return at a horizon (excess over SPY when available and asked for, else the raw return). `basis`:
    "calendar" days (the +7 / +30 columns and the extra horizons) or "trading" days on SPY's calendar (WP-03)."""
    if basis == "trading":
        entry = (_extra(outcome).get("trading_returns") or {}).get(str(horizon)) or {}
        value = entry.get("excess") if excess else None
        return value if value is not None else entry.get("ret")
    if horizon in HORIZONS:
        value = getattr(outcome, f"excess_{horizon}d_pct") if excess else None
        return value if value is not None else getattr(outcome, f"return_{horizon}d_pct")
    entry = _extra(outcome)["returns"].get(str(horizon)) or {}
    value = entry.get("excess") if excess else None
    return value if value is not None else entry.get("ret")


def _close_on_or_after(hist: dict, target: date) -> float | None:
    """Primul preț de închidere la/după data țintă (sare weekenduri/sărbători, max 7 zile)."""
    for offset in range(7):
        p = hist.get(target + timedelta(days=offset))
        if p is not None:
            return p
    return None


def capture_signals(db: Session, today: date | None = None,
                    lookback_days: int = CAPTURE_LOOKBACK_DAYS) -> dict[str, Any]:
    """One SignalOutcome (pending) per (symbol, day): the day's latest snapshot (the highest id), read only for the
    last `lookback_days` days, or since the last captured day after a longer pause (WP-03, F-05: before, the whole
    table with its explanation JSON was loaded every day). The entry price stays empty: update_outcomes takes the
    adjusted close of the signal day from daily_prices (the current price was unadjusted and intraday)."""
    today = today or datetime.now(tz=timezone.utc).date()
    first_day = today - timedelta(days=lookback_days)
    last = db.scalar(select(func.max(SignalOutcome.as_of_date)))
    if last is not None and last < first_day:
        first_day = last
    since = datetime.combine(first_day, time.min, tzinfo=timezone.utc)
    latest = (select(func.max(ScoreSnapshot.id)).where(ScoreSnapshot.as_of_ts >= since)
              .group_by(ScoreSnapshot.symbol, func.date(ScoreSnapshot.as_of_ts)))
    snapshots = db.execute(
        select(ScoreSnapshot.symbol, ScoreSnapshot.as_of_ts, ScoreSnapshot.total_score,
               ScoreSnapshot.reddit_trend_score, ScoreSnapshot.reddit_sentiment_score,
               ScoreSnapshot.fundamental_score, ScoreSnapshot.momentum_score, ScoreSnapshot.revision_score,
               ScoreSnapshot.quality_score, ScoreSnapshot.insider_score)
        .where(ScoreSnapshot.as_of_ts >= since, ScoreSnapshot.id.in_(latest))).all()
    existing = set(db.execute(select(SignalOutcome.symbol, SignalOutcome.as_of_date)
                              .where(SignalOutcome.as_of_date >= first_day)).tuples())

    captured = 0
    for snap in snapshots:
        key = (snap.symbol, snap.as_of_ts.date())
        if key in existing:
            continue
        existing.add(key)
        db.add(SignalOutcome(
            symbol=snap.symbol, as_of_date=key[1], as_of_ts=snap.as_of_ts,
            total_score=snap.total_score, trend_score=snap.reddit_trend_score,
            sentiment_score=snap.reddit_sentiment_score, fundamental_score=snap.fundamental_score,
            momentum_score=snap.momentum_score, revision_score=snap.revision_score,
            quality_score=snap.quality_score, insider_score=snap.insider_score, entry_price=None, status="pending",
        ))
        captured += 1

    db.commit()
    return {"captured": captured, "date": today.isoformat(), "since": first_day.isoformat()}


def _fill_extra(o: SignalOutcome, sym_hist: dict, bench_hist: dict, today: date) -> bool:
    """The extra horizons (1/5/10/20 days) and the return of the PRIOR_DAYS before the signal."""
    if not o.entry_price:
        if o.status == "complete" and o.extra_json is None:
            o.extra_json = json.dumps({"returns": {}, "unavailable": True})
            return True
        return False
    extra = _extra(o)
    changed = False
    for horizon in EXTRA_HORIZONS:
        key = str(horizon)
        target = o.as_of_date + timedelta(days=horizon)
        if key in extra["returns"] or today < target:
            continue
        future_close = _close_on_or_after(sym_hist, target)
        if not future_close:
            continue
        ret_pct = (future_close - o.entry_price) / o.entry_price * 100.0
        entry: dict[str, Any] = {"ret": round(ret_pct, 3)}
        bench_entry, bench_future = _close_on_or_after(bench_hist, o.as_of_date), _close_on_or_after(bench_hist, target)
        if bench_entry and bench_future:
            entry["excess"] = round(ret_pct - (bench_future - bench_entry) / bench_entry * 100.0, 3)
        extra["returns"][key] = entry
        changed = True
    if "prior_pct" not in extra:
        before = _close_on_or_before(sym_hist, o.as_of_date - timedelta(days=PRIOR_DAYS))
        if before:
            extra["prior_pct"] = round((o.entry_price - before) / before * 100.0, 3)
            changed = True
    finished = all(str(h) in extra["returns"] for h in EXTRA_HORIZONS) or today >= o.as_of_date + timedelta(days=60)
    if changed or (o.extra_json is None and finished):
        o.extra_json = json.dumps(extra)
        return True
    return False


def _work(db: Session) -> list[SignalOutcome]:
    """The outcomes with something left to fill: not complete yet, complete but from before the extra horizons, or
    still without every trading-day horizon."""
    pending = db.execute(select(SignalOutcome).where(SignalOutcome.status != "complete")).scalars().all()
    unfinished = db.execute(select(SignalOutcome).where(
        SignalOutcome.status == "complete",
        (SignalOutcome.extra_json.is_(None)) | (SignalOutcome.extra_json.not_like('%"trading_done": true%'))
    )).scalars().all()
    return [*pending, *unfinished]


def _fill_calendar(o: SignalOutcome, sym_hist: dict, bench_hist: dict, today: date) -> bool:
    """The +7 / +30 calendar-day columns of an outcome not complete yet (a complete one keeps its history)."""
    changed = False
    for horizon in HORIZONS:
        target = o.as_of_date + timedelta(days=horizon)
        ret_attr = f"return_{horizon}d_pct"
        if getattr(o, ret_attr) is not None or today < target:
            continue
        future_close = _close_on_or_after(sym_hist, target)
        if future_close and o.entry_price:
            ret_pct = (future_close - o.entry_price) / o.entry_price * 100.0
            setattr(o, ret_attr, round(ret_pct, 3))
            bench_entry = _close_on_or_after(bench_hist, o.as_of_date)
            bench_future = _close_on_or_after(bench_hist, target)
            if bench_entry and bench_future:
                bench_pct = (bench_future - bench_entry) / bench_entry * 100.0
                setattr(o, f"bench_return_{horizon}d_pct", round(bench_pct, 3))
                setattr(o, f"excess_{horizon}d_pct", round(ret_pct - bench_pct, 3))
            changed = True
    return changed


def update_outcomes(db: Session, today: date | None = None,
                    download: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Fills the returns that are due, from the adjusted closes in daily_prices (WP-03, F-05): the entry is the
    close of the signal day (or the next session), the exits the closes at +1…+30 calendar days and at +1…+60 trading
    days. yfinance is asked only for the symbols whose closes are missing, in one batch that is stored."""
    today = today or datetime.now(tz=timezone.utc).date()
    work = _work(db)
    if not work:
        return {"updated": 0, "completed": 0, "downloaded": 0}

    start = min(o.as_of_date for o in work) - timedelta(days=PRIOR_DAYS + 10)
    needed: dict[str, date] = {}
    for o in work:
        until = min(o.as_of_date + timedelta(days=NEEDED_DAYS), today)
        needed[o.symbol] = max(needed.get(o.symbol, until), until)
    needed[BENCHMARK_SYMBOL] = max(needed.values())
    closes = load_closes(db, set(needed), start)
    missing = missing_symbols(closes, needed, today)[:BACKFILL_SYMBOLS_PER_RUN]
    downloaded = download_missing(db, missing, closes, start, today, download) if missing else 0
    bench_hist = closes.get(BENCHMARK_SYMBOL, {})
    calendar = sorted(bench_hist)

    by_symbol: dict[str, list[SignalOutcome]] = {}
    for o in work:
        by_symbol.setdefault(o.symbol, []).append(o)

    updated = completed = 0
    for symbol, outcomes in by_symbol.items():
        sym_hist = closes.get(symbol) or {}
        for o in outcomes:
            changed = False
            if not sym_hist:  # no closes at all (delisted, never downloaded): give up once the outcome is old
                extra = _extra(o)
                if today > o.as_of_date + timedelta(days=GIVE_UP_DAYS) and not extra.get("trading_done"):
                    extra.update(trading_done=True, unavailable=True)
                    o.extra_json = json.dumps(extra)
                    changed = True
                elif o.status == "complete" and o.extra_json is None:
                    o.extra_json = json.dumps({"returns": {}, "unavailable": True})
                    changed = True
            else:
                if not o.entry_price and o.status != "complete":
                    entry = _close_on_or_after(sym_hist, o.as_of_date)
                    if entry:
                        o.entry_price = entry
                        changed = True
                if o.status != "complete" and _fill_calendar(o, sym_hist, bench_hist, today):
                    changed = True
                if _fill_extra(o, sym_hist, bench_hist, today):
                    changed = True
                extra = _extra(o)
                if fill_trading(extra, sym_hist, bench_hist, calendar, o.as_of_date, today):
                    o.extra_json = json.dumps(extra)
                    changed = True
            updated += changed
            if o.status == "complete":
                continue  # a backfilled outcome keeps its status
            if all(getattr(o, f"return_{h}d_pct") is not None for h in HORIZONS):
                o.status = "complete"
                completed += 1
            elif today >= o.as_of_date + timedelta(days=max(HORIZONS) + 6):
                o.status = "complete"
            else:
                o.status = "partial"

    db.commit()
    return {"updated": updated, "completed": completed, "downloaded": downloaded}


def _stats(lst: list[float]) -> dict[str, Any]:
    n = len(lst)
    if n == 0:
        return {"count": 0, "avg": None, "median": None, "hit_rate": None}
    s = sorted(lst)
    median = s[n // 2] if n % 2 == 1 else (s[n // 2 - 1] + s[n // 2]) / 2.0
    return {
        "count": n,
        "avg": round(sum(lst) / n, 3),
        "median": round(median, 3),
        "hit_rate": round(sum(1 for x in lst if x > 0) / n * 100, 1),
    }


def _raw_return(outcome: SignalOutcome, horizon: int, basis: str = "calendar") -> float | None:
    if basis == "trading":
        return ((_extra(outcome).get("trading_returns") or {}).get(str(horizon)) or {}).get("ret")
    if horizon in HORIZONS:
        return getattr(outcome, f"return_{horizon}d_pct")
    return (_extra(outcome)["returns"].get(str(horizon)) or {}).get("ret")


def _excess_return(outcome: SignalOutcome, horizon: int, basis: str = "calendar") -> float | None:
    if basis == "trading":
        return ((_extra(outcome).get("trading_returns") or {}).get(str(horizon)) or {}).get("excess")
    if horizon in HORIZONS:
        return getattr(outcome, f"excess_{horizon}d_pct")
    return (_extra(outcome)["returns"].get(str(horizon)) or {}).get("excess")


COMPONENTS = (("total", "total_score"), ("trend", "trend_score"), ("sentiment", "sentiment_score"),
              ("fundamental", "fundamental_score"), ("momentum", "momentum_score"),
              # NULL before migration 0013: the evaluation skips the dates with too few values
              ("revisions", "revision_score"), ("quality", "quality_score"), ("insider", "insider_score"))


def spearman(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 3 or n != len(ys):
        return None

    def ranks(values: list[float]) -> list[float]:
        order = sorted(range(n), key=lambda i: values[i])
        result = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and values[order[j + 1]] == values[order[i]]:
                j += 1
            for k in range(i, j + 1):
                result[order[k]] = (i + j) / 2.0 + 1.0
            i = j + 1
        return result

    rx, ry = ranks(xs), ranks(ys)
    mx, my = sum(rx) / n, sum(ry) / n
    cov = sum((rx[i] - mx) * (ry[i] - my) for i in range(n))
    vx = sum((r - mx) ** 2 for r in rx)
    vy = sum((r - my) ** 2 for r in ry)
    return cov / (vx * vy) ** 0.5 if vx and vy else None


def compute_performance(db: Session, horizon: int = 30, buckets: int = 4,
                        basis: str = "calendar") -> dict[str, Any]:
    """Pooled view: Spearman score→return over all outcomes together + return by quartile (with excess vs SPY).

    Pooling treats stocks from the same day as independent, which overstates precision; evaluate_by_date() is the
    sound evaluation. Kept for the overview numbers (average return, hit rate)."""
    rows = [r for r in db.execute(select(SignalOutcome)).scalars().all() if _raw_return(r, horizon, basis) is not None]
    returns = [_raw_return(r, horizon, basis) for r in rows]
    excess = [e for r in rows if (e := _excess_return(r, horizon, basis)) is not None]

    correlations = {}
    for label, attr in COMPONENTS:
        pairs = [(getattr(r, attr), _raw_return(r, horizon, basis)) for r in rows if getattr(r, attr) is not None]
        value = spearman([p[0] for p in pairs], [p[1] for p in pairs])
        correlations[label] = round(value, 3) if value is not None else None

    scored = sorted([r for r in rows if r.total_score is not None], key=lambda r: r.total_score)
    bucket_rows = []
    if len(scored) >= buckets:
        size = len(scored) / buckets
        for b in range(buckets):
            lo, hi = int(round(b * size)), int(round((b + 1) * size)) if b < buckets - 1 else len(scored)
            chunk = scored[lo:hi]
            chunk_excess = [e for r in chunk if (e := _excess_return(r, horizon, basis)) is not None]
            st = _stats([_raw_return(r, horizon, basis) for r in chunk])
            st["avg_excess"] = round(sum(chunk_excess) / len(chunk_excess), 3) if chunk_excess else None
            bucket_rows.append({"bucket": f"Q{b + 1}", "score_min": round(chunk[0].total_score, 1),
                                "score_max": round(chunk[-1].total_score, 1), **st})

    overall = _stats(returns)
    overall["avg_excess"] = round(sum(excess) / len(excess), 3) if excess else None
    pending_count = db.execute(
        select(func.count()).select_from(SignalOutcome).where(SignalOutcome.status != "complete")
    ).scalar() or 0
    return {"horizon": horizon, "overall": overall, "correlations": correlations,
            "buckets": bucket_rows, "total_outcomes": len(rows), "pending_count": pending_count,
            "dates": len({r.as_of_date for r in rows})}


def run_backtest_cycle(db: Session) -> dict[str, Any]:
    return {"capture": capture_signals(db), "update": update_outcomes(db)}
