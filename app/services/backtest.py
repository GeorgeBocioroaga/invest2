from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

import yfinance as yf
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import ScoreSnapshot, SignalOutcome, Ticker

logger = logging.getLogger(__name__)
BENCHMARK_SYMBOL = "SPY"
HORIZONS = (7, 30)  # stored in their own columns
# Shorter horizons (attention effects are short-lived; the research suggests testing 1–20 days), kept in extra_json
EXTRA_HORIZONS = (1, 5, 10, 20)
ALL_HORIZONS = tuple(sorted(HORIZONS + EXTRA_HORIZONS))
PRIOR_DAYS = 20  # the return before the signal: mentions follow price run-ups, so the evaluation controls for it
BACKFILL_SYMBOLS_PER_RUN = 60  # older outcomes without the extra horizons are filled in gradually (yfinance calls)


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


def outcome_return(outcome: SignalOutcome, horizon: int, excess: bool = True) -> float | None:
    """The return at a horizon (excess over SPY when available and asked for, else the raw return)."""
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


def capture_signals(db: Session) -> dict[str, Any]:
    """Salvează un SignalOutcome(pending) per (simbol, zi) din toate ScoreSnapshot-urile."""
    today = datetime.now(tz=timezone.utc).date()
    snapshots = db.execute(select(ScoreSnapshot).order_by(ScoreSnapshot.as_of_ts.desc())).scalars().all()

    latest_per_key: dict[tuple, ScoreSnapshot] = {}
    for snap in snapshots:
        key = (snap.symbol, snap.as_of_ts.date())
        if key not in latest_per_key:
            latest_per_key[key] = snap

    existing = {(r[0], r[1]) for r in db.execute(select(SignalOutcome.symbol, SignalOutcome.as_of_date)).all()}

    captured = 0
    for (symbol, snap_date), snap in latest_per_key.items():
        if (symbol, snap_date) in existing:
            continue
        entry_price = None
        if snap_date == today:
            ticker = db.get(Ticker, symbol)
            if ticker and ticker.current_price:
                entry_price = float(ticker.current_price)

        db.add(SignalOutcome(
            symbol=symbol, as_of_date=snap_date, as_of_ts=snap.as_of_ts,
            total_score=snap.total_score, trend_score=snap.reddit_trend_score,
            sentiment_score=snap.reddit_sentiment_score, fundamental_score=snap.fundamental_score,
            momentum_score=snap.momentum_score,
            entry_price=entry_price, status="pending",
        ))
        captured += 1

    db.commit()
    return {"captured": captured, "date": today.isoformat()}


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


def update_outcomes(db: Session) -> dict[str, Any]:
    """Completează randamentele când fereastra +7/+30 zile s-a maturat."""
    today = datetime.now(tz=timezone.utc).date()
    pending = list(db.execute(select(SignalOutcome).where(SignalOutcome.status != "complete")).scalars().all())
    # complete outcomes from before the extra horizons: filled in a few symbols per run
    backfill = db.execute(select(SignalOutcome).where(SignalOutcome.status == "complete",
                                                      SignalOutcome.extra_json.is_(None))).scalars().all()
    backfill_symbols = sorted({o.symbol for o in backfill})[:BACKFILL_SYMBOLS_PER_RUN]
    pending += [o for o in backfill if o.symbol in backfill_symbols]
    if not pending:
        return {"updated": 0, "completed": 0}

    earliest = min(o.as_of_date for o in pending) - timedelta(days=PRIOR_DAYS + 10)
    bench_hist = {}
    try:
        hist = yf.Ticker(BENCHMARK_SYMBOL).history(start=earliest.isoformat(), auto_adjust=True)
        if hist is not None and not hist.empty:
            bench_hist = {idx.date(): round(float(c), 4) for idx, c in hist["Close"].items()}
    except Exception:
        pass

    by_symbol: dict[str, list] = {}
    for o in pending:
        by_symbol.setdefault(o.symbol, []).append(o)

    updated = completed = 0
    for symbol, outcomes in by_symbol.items():
        sym_start = min(o.as_of_date for o in outcomes) - timedelta(days=PRIOR_DAYS + 10)
        sym_hist = {}
        try:
            h = yf.Ticker(symbol).history(start=sym_start.isoformat(), auto_adjust=True)
            if h is not None and not h.empty:
                sym_hist = {idx.date(): round(float(c), 4) for idx, c in h["Close"].items()}
        except Exception:
            pass
        if not sym_hist:
            for o in outcomes:  # a backfill that cannot be done must not be retried forever
                if o.status == "complete" and o.extra_json is None:
                    o.extra_json = json.dumps({"returns": {}, "unavailable": True})
            continue

        for o in outcomes:
            changed = False
            if not o.entry_price:
                ep = _close_on_or_after(sym_hist, o.as_of_date)
                if ep:
                    o.entry_price = ep
                    changed = True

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

            if _fill_extra(o, sym_hist, bench_hist, today):
                changed = True
            if changed:
                updated += 1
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
    return {"updated": updated, "completed": completed}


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


def _raw_return(outcome: SignalOutcome, horizon: int) -> float | None:
    if horizon in HORIZONS:
        return getattr(outcome, f"return_{horizon}d_pct")
    return (_extra(outcome)["returns"].get(str(horizon)) or {}).get("ret")


def _excess_return(outcome: SignalOutcome, horizon: int) -> float | None:
    if horizon in HORIZONS:
        return getattr(outcome, f"excess_{horizon}d_pct")
    return (_extra(outcome)["returns"].get(str(horizon)) or {}).get("excess")


COMPONENTS = (("total", "total_score"), ("trend", "trend_score"), ("sentiment", "sentiment_score"),
              ("fundamental", "fundamental_score"), ("momentum", "momentum_score"))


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


def compute_performance(db: Session, horizon: int = 30, buckets: int = 4) -> dict[str, Any]:
    """Pooled view: Spearman score→return over all outcomes together + return by quartile (with excess vs SPY).

    Pooling treats stocks from the same day as independent, which overstates precision; evaluate_by_date() is the
    sound evaluation. Kept for the overview numbers (average return, hit rate)."""
    rows = [r for r in db.execute(select(SignalOutcome)).scalars().all() if _raw_return(r, horizon) is not None]
    returns = [_raw_return(r, horizon) for r in rows]
    excess = [e for r in rows if (e := _excess_return(r, horizon)) is not None]

    correlations = {}
    for label, attr in COMPONENTS:
        pairs = [(getattr(r, attr), _raw_return(r, horizon)) for r in rows if getattr(r, attr) is not None]
        value = spearman([p[0] for p in pairs], [p[1] for p in pairs])
        correlations[label] = round(value, 3) if value is not None else None

    scored = sorted([r for r in rows if r.total_score is not None], key=lambda r: r.total_score)
    bucket_rows = []
    if len(scored) >= buckets:
        size = len(scored) / buckets
        for b in range(buckets):
            lo, hi = int(round(b * size)), int(round((b + 1) * size)) if b < buckets - 1 else len(scored)
            chunk = scored[lo:hi]
            chunk_excess = [e for r in chunk if (e := _excess_return(r, horizon)) is not None]
            st = _stats([_raw_return(r, horizon) for r in chunk])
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
