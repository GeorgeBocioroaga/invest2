"""Is the score worth anything? The evaluation per capture date (SCR-05 / SCR-06, problem T10) of the outcomes the
backtest collects: the Spearman correlation (IC) of each score component with the excess return, computed per date
and averaged; the t-statistic on independent dates (at least one horizon apart); the partial IC controlling for the
return before the signal; the median return per quartile; the verdict; the IC decay over the horizons."""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import SignalOutcome
from app.services.backtest import (  # noqa: F401 - COMPONENTS / spearman are re-exported
    ALL_HORIZONS,
    COMPONENTS,
    _extra,
    outcome_return,
    spearman,
)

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


def evaluate_by_date(db: Session, horizon: int = 30, min_per_date: int = MIN_PER_DATE) -> dict[str, Any]:
    """Per-date IC for each component, its t-statistic (all dates and independent ones), the IC after controlling for
    the prior return, and the excess return by score quartile averaged over dates."""
    rows = db.execute(select(SignalOutcome)).scalars().all()
    by_date: dict[date, list[tuple[SignalOutcome, float]]] = {}
    for row in rows:
        value = outcome_return(row, horizon)
        if value is not None:
            by_date.setdefault(row.as_of_date, []).append((row, value))
    usable = {d: items for d, items in by_date.items() if len(items) >= min_per_date}
    independent = set(independent_dates(list(usable), horizon))

    components: dict[str, Any] = {}
    for label, attr in COMPONENTS:
        ics, ics_independent, partials = [], [], []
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
        all_stats, independent_stats = _summary(ics), _summary(ics_independent)
        components[label] = {"all": all_stats, "independent": independent_stats, "controlled": _summary(partials),
                             "verdict": _verdict(independent_stats)}

    quartiles: list[list[float]] = [[], [], [], []]
    for items in usable.values():
        scored = sorted((r.total_score, value) for r, value in items if r.total_score is not None)
        if len(scored) < 4:
            continue
        size = len(scored) / 4
        for q in range(4):
            chunk = scored[int(round(q * size)): int(round((q + 1) * size)) if q < 3 else len(scored)]
            if chunk:  # the median: one penny stock up 400% must not decide the quartile
                values = sorted(v for _, v in chunk)
                middle = len(values) // 2
                quartiles[q].append(values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2)
    buckets = [{"bucket": f"Q{q + 1}", "avg": round(sum(v) / len(v), 3) if v else None, "dates": len(v)}
               for q, v in enumerate(quartiles)]
    spread = (round(buckets[3]["avg"] - buckets[0]["avg"], 3)
              if buckets[3]["avg"] is not None and buckets[0]["avg"] is not None else None)
    return {"horizon": horizon, "dates": len(usable), "independent": len(independent),
            "outcomes": sum(len(items) for items in usable.values()), "components": components,
            "quartiles": buckets, "spread": spread, "min_independent": MIN_INDEPENDENT, "min_per_date": min_per_date}


def ic_decay(db: Session, horizons: tuple[int, ...] = ALL_HORIZONS) -> list[dict[str, Any]]:
    """Mean per-date IC of each component at every horizon (how fast a signal fades)."""
    rows = []
    for horizon in horizons:
        result = evaluate_by_date(db, horizon)
        rows.append({"horizon": horizon, "dates": result["dates"],
                     **{label: result["components"][label]["all"]["mean"] for label, _ in COMPONENTS}})
    return rows
