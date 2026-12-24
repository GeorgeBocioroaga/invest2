"""EPS estimate revisions, 0–100: is the analysts' consensus being raised or cut? (WP-08)

From Yahoo's tables stored in the fundamentals snapshot (`fundamentals_extra.py`), for the current and the next fiscal
year (0y, +1y):
  1. the change of the consensus EPS against 30 days ago   45%   −10% → 0, unchanged → 50, +10% → 100
  2. the same against 90 days ago                          25%   ±15%
  3. breadth: analysts who raised vs. cut in 30 days       30%   shrunk to 50 when only a few revised

50 is neutral. A missing part is left out and the weights are shared among the others.
"""

from __future__ import annotations

from typing import Any

from app.services.factor_score import FactorScore, number, scale, weighted

W_REV_30D = 0.45
W_REV_90D = 0.25
W_BREADTH = 0.30
PERIODS = ("0y", "+1y")
MIN_EPS = 0.05  # below this a percentage change says nothing
RANGE_30D_PCT = 10.0
RANGE_90D_PCT = 15.0
BREADTH_PRIOR = 2  # as if two more analysts had no opinion


def _table(revisions: dict[str, Any], name: str, period: str) -> dict[str, Any]:
    return ((revisions.get(name) or {}).get(period)) or {}


def _change_pct(row: dict[str, Any], ago: str) -> float | None:
    """The change in percent of the older estimate's size: a smaller loss (−1.00 → −0.50) is a rise, +50%."""
    current, before = number(row.get("current")), number(row.get(ago))
    if current is None or before is None or abs(before) <= MIN_EPS:
        return None
    return (current - before) / abs(before) * 100.0


def _mean_change(revisions: dict[str, Any], ago: str) -> tuple[float | None, dict[str, float]]:
    changes = {period: change for period in PERIODS
               if (change := _change_pct(_table(revisions, "trend", period), ago)) is not None}
    mean = sum(changes.values()) / len(changes) if changes else None
    return mean, {period: round(change, 2) for period, change in changes.items()}


def compute_revision_score(metrics: dict[str, Any]) -> FactorScore:
    revisions = metrics.get("revisions") or {}
    parts: list[tuple[float, float]] = []
    explanation: dict[str, Any] = {}

    for name, ago, limit, weight in (("change_30d", "30daysAgo", RANGE_30D_PCT, W_REV_30D),
                                     ("change_90d", "90daysAgo", RANGE_90D_PCT, W_REV_90D)):
        change, by_period = _mean_change(revisions, ago)
        if change is None:
            continue
        score = scale(change, -limit, limit)
        parts.append((score, weight))
        explanation[name] = {"value_pct": round(change, 2), "by_period": by_period, "score": round(score, 1),
                             "weight": f"{weight:.0%}"}

    rows = [_table(revisions, "revisions", period) for period in PERIODS]
    up = sum(number(row.get("upLast30days")) or 0.0 for row in rows)
    down = sum(number(row.get("downLast30days")) or 0.0 for row in rows)
    count = up + down
    if count > 0:
        score = 50.0 + 50.0 * (up - down) / (count + BREADTH_PRIOR)
        parts.append((score, W_BREADTH))
        explanation["breadth_30d"] = {"up": int(up), "down": int(down), "score": round(score, 1),
                                      "weight": f"{W_BREADTH:.0%}"}
    return weighted(parts, explanation)
