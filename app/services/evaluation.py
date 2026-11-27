"""Is the score worth anything? The evaluation per capture date (SCR-05 / SCR-06, problem T10) of the outcomes the
backtest collects: the Spearman correlation (IC) of each score component with the excess return, computed per date
and averaged; the t-statistic on independent dates (at least one horizon apart); the partial IC controlling for the
return before the signal; the median return per quartile; the verdict; the IC decay over the horizons.
WP-03: the Newey-West (HAC) t on every date, a block-bootstrap 95% interval for the mean IC and for the Q4 − Q1
spread, the sector-neutral IC, the correlations between the components, and horizons in trading days."""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import SignalOutcome, Ticker
from app.services.backtest import (  # noqa: F401 - COMPONENTS / spearman are re-exported
    ALL_HORIZONS,
    COMPONENTS,
    TRADING_HORIZONS,
    _extra,
    outcome_return,
    spearman,
)
from app.services.eval_stats import block_bootstrap_ci, newey_west_t, sector_neutral_ic

BASES = {"calendar": ALL_HORIZONS, "trading": TRADING_HORIZONS}

# ── Evaluation per capture date (SCR-05 / SCR-06, problem T10) ───────────────
# All stocks scored on the same day share that day's market shock, so the unit of observation is the date, not the
# stock: the correlation (IC) is computed separately for each date, then averaged. Daily captures with a 30-day
# horizon overlap almost completely, so the t-statistic is also computed on dates at least one horizon apart.

MIN_PER_DATE = 5  # stocks needed on a date for its IC to count
MIN_DATES_FOR_T = 5
# independent periods before trusting a verdict; a rough estimate from the research: a real IC of 0.05 needs
# about 16–36 non-overlapping periods to reach t ≈ 2
MIN_INDEPENDENT = 20


def _partial(r_xy: float | None, r_xz: float | None, r_yz: float | None) -> float | None:
    """Correlation of x and y once z is held fixed (here: score vs. return, controlling for the prior return)."""
    if None in (r_xy, r_xz, r_yz):
        return None
    denominator = ((1 - r_xz ** 2) * (1 - r_yz ** 2)) ** 0.5
    return (r_xy - r_xz * r_yz) / denominator if denominator > 1e-9 else None


def _summary(values: list[float]) -> dict[str, Any]:
    n = len(values)
    if n == 0:
        return {"n": 0, "mean": None, "std": None, "t": None, "pct_positive": None}
    mean = sum(values) / n
    std = (sum((v - mean) ** 2 for v in values) / (n - 1)) ** 0.5 if n > 1 else None
    t = mean / (std / math.sqrt(n)) if std and n >= MIN_DATES_FOR_T else None  # with 2–4 dates t means nothing
    return {"n": n, "mean": round(mean, 3), "std": round(std, 3) if std is not None else None,
            "t": round(t, 2) if t is not None else None,
            "pct_positive": round(sum(1 for v in values if v > 0) / n * 100, 1)}


def independent_dates(dates: list[date], horizon: int) -> list[date]:
    """The earliest date, then each next date at least `horizon` days later (return windows do not overlap)."""
    chosen: list[date] = []
    for day in sorted(dates):
        if not chosen or (day - chosen[-1]).days >= horizon:
            chosen.append(day)
    return chosen


def _verdict(stats: dict[str, Any]) -> str:
    if stats["n"] < MIN_INDEPENDENT or stats["mean"] is None:
        return "not_enough"
    if stats["t"] is None:  # the same IC on every date (no spread): its sign is the answer
        return "positive" if stats["mean"] > 0 else "negative" if stats["mean"] < 0 else "no_signal"
    if stats["t"] >= 2:
        return "positive"
    if stats["t"] <= -2:
        return "negative"
    return "no_signal"


def _with_hac(stats: dict[str, Any], values: list[float], horizon: int) -> dict[str, Any]:
    """The plain summary plus the Newey-West t (lag = horizon − 1: the windows that overlap) and the bootstrap
    interval of the mean (blocks as long as the horizon)."""
    return {**stats, "t_nw": newey_west_t(values, max(1, horizon - 1)),
            "ci": block_bootstrap_ci(values, block=horizon)}


def _factor_correlations(usable: dict[date, list[tuple[SignalOutcome, float]]],
                         min_per_date: int) -> dict[str, dict[str, float | None]]:
    """The Spearman correlation between every two components on each date, averaged over the dates: two components
    near 1 measure the same thing."""
    sums: dict[tuple[str, str], list[float]] = {}
    for items in usable.values():
        for a, attr_a in COMPONENTS:
            for b, attr_b in COMPONENTS:
                if a >= b:
                    continue
                pairs = [(getattr(r, attr_a), getattr(r, attr_b)) for r, _v in items
                         if getattr(r, attr_a) is not None and getattr(r, attr_b) is not None]
                if len(pairs) < min_per_date:
                    continue
                value = spearman([x for x, _ in pairs], [y for _, y in pairs])
                if value is not None:
                    sums.setdefault((a, b), []).append(value)
    labels = [label for label, _ in COMPONENTS]
    matrix: dict[str, dict[str, float | None]] = {a: {} for a in labels}
    for a in labels:
        for b in labels:
            if a == b:
                matrix[a][b] = 1.0
                continue
            values = sums.get((min(a, b), max(a, b))) or []
            matrix[a][b] = round(sum(values) / len(values), 3) if values else None
    return matrix


def evaluate_by_date(db: Session, horizon: int = 30, min_per_date: int = MIN_PER_DATE, basis: str = "calendar",
                     detailed: bool = True) -> dict[str, Any]:
    """Per-date IC for each component, its t-statistic (all dates and independent ones), the IC after controlling for
    the prior return, and the excess return by score quartile averaged over dates. `basis`: the horizon in
    "calendar" or "trading" days. `detailed` adds the HAC t, the bootstrap intervals, the sector-neutral IC and the
    correlations between the components (left out by ic_decay, which needs only the means)."""
    rows = db.execute(select(SignalOutcome)).scalars().all()
    by_date: dict[date, list[tuple[SignalOutcome, float]]] = {}
    for row in rows:
        value = outcome_return(row, horizon, basis=basis)
        if value is not None:
            by_date.setdefault(row.as_of_date, []).append((row, value))
    usable = {d: items for d, items in by_date.items() if len(items) >= min_per_date}
    # independence is judged in calendar days; a trading-day horizon spans about 7/5 as many
    span = horizon if basis == "calendar" else math.ceil(horizon * 7 / 5)
    independent = set(independent_dates(list(usable), span))
    sectors: dict[str, str | None] = {}
    if detailed and usable:
        symbols = {r.symbol for items in usable.values() for r, _v in items}
        sectors = dict(db.execute(select(Ticker.symbol, Ticker.sector).where(Ticker.symbol.in_(symbols))).all())

    components: dict[str, Any] = {}
    for label, attr in COMPONENTS:
        ics, ics_independent, partials, neutral = [], [], [], []
        for day, items in sorted(usable.items()):
            pairs = [(getattr(r, attr), value, _extra(r).get("prior_pct")) for r, value in items
                     if getattr(r, attr) is not None]
            if len(pairs) < min_per_date:
                continue
            xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
            ic = spearman(xs, ys)
            if ic is None:
                continue
            ics.append(ic)
            if day in independent:
                ics_independent.append(ic)
            with_prior = [p for p in pairs if p[2] is not None]
            if len(with_prior) >= min_per_date:
                x, y, z = ([p[i] for p in with_prior] for i in range(3))
                controlled = _partial(spearman(x, y), spearman(x, z), spearman(y, z))
                if controlled is not None:
                    partials.append(controlled)
            if detailed:
                residual = sector_neutral_ic([(getattr(r, attr), value, sectors.get(r.symbol)) for r, value in items
                                              if getattr(r, attr) is not None], spearman)
                if residual is not None:
                    neutral.append(residual)
        all_stats, independent_stats = _summary(ics), _summary(ics_independent)
        components[label] = {"all": _with_hac(all_stats, ics, horizon) if detailed else all_stats,
                             "independent": independent_stats, "controlled": _summary(partials),
                             "sector_neutral": _summary(neutral), "verdict": _verdict(independent_stats)}

    quartiles: list[list[float]] = [[], [], [], []]
    spreads: list[float] = []
    for _day, items in sorted(usable.items()):
        scored = sorted((r.total_score, value) for r, value in items if r.total_score is not None)
        if len(scored) < 4:
            continue
        size = len(scored) / 4
        medians = []
        for q in range(4):
            chunk = scored[int(round(q * size)): int(round((q + 1) * size)) if q < 3 else len(scored)]
            values = sorted(v for _, v in chunk)
            middle = len(values) // 2  # the median: one penny stock up 400% must not decide the quartile
            medians.append((values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2)
                           if values else None)
        for q, value in enumerate(medians):
            if value is not None:
                quartiles[q].append(value)
        if medians[0] is not None and medians[3] is not None:
            spreads.append(medians[3] - medians[0])
    buckets = [{"bucket": f"Q{q + 1}", "avg": round(sum(v) / len(v), 3) if v else None, "dates": len(v)}
               for q, v in enumerate(quartiles)]
    spread = (round(buckets[3]["avg"] - buckets[0]["avg"], 3)
              if buckets[3]["avg"] is not None and buckets[0]["avg"] is not None else None)
    result = {"horizon": horizon, "basis": basis, "dates": len(usable), "independent": len(independent),
              "outcomes": sum(len(items) for items in usable.values()), "components": components,
              "quartiles": buckets, "spread": spread, "min_independent": MIN_INDEPENDENT,
              "min_per_date": min_per_date}
    if detailed:
        result["spread_ci"] = block_bootstrap_ci(spreads, block=horizon)
        result["factor_correlations"] = _factor_correlations(usable, min_per_date)
    return result


def ic_decay(db: Session, horizons: tuple[int, ...] | None = None, basis: str = "calendar") -> list[dict[str, Any]]:
    """Mean per-date IC of each component at every horizon (how fast a signal fades)."""
    rows = []
    for horizon in horizons or BASES.get(basis, ALL_HORIZONS):
        result = evaluate_by_date(db, horizon, basis=basis, detailed=False)
        rows.append({"horizon": horizon, "dates": result["dates"],
                     **{label: result["components"][label]["all"]["mean"] for label, _ in COMPONENTS}})
    return rows
