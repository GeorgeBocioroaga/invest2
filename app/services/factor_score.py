"""What every factor of the score returns, and the arithmetic they share (pure, no database, no network)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class FactorScore:
    score: float  # 0–100
    explanation: dict[str, Any]
    components_used: int
    weight_coverage: float = 1.0  # 0–1: the share of the nominal weight backed by real data


def number(value: Any) -> float | None:
    """A finite float, or None (missing, text, NaN, infinity)."""
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def same_currency(extra: dict[str, Any]) -> bool:
    """Whether the quote and the financial statements are in the same currency (assumed when Yahoo does not say)."""
    quote, statements = extra.get("currency"), extra.get("financial_currency")
    return not quote or not statements or quote == statements


def scale(value: float, low: float, high: float) -> float:
    """Linear from 0 at `low` to 100 at `high`, flat outside."""
    if value <= low:
        return 0.0
    if value >= high:
        return 100.0
    return (value - low) / (high - low) * 100.0


def weighted(parts: list[tuple[float, float]], explanation: dict[str, Any]) -> FactorScore:
    """The average of (score, nominal weight) parts, with the weights of the missing ones shared among the present;
    the nominal weights of a factor add up to 1, so their sum here is the coverage. No part: score 0, coverage 0."""
    total = sum(weight for _score, weight in parts)
    if total <= 0:
        return FactorScore(0.0, {**explanation, "data_coverage_pct": 0.0}, 0, 0.0)
    coverage = min(1.0, total)
    return FactorScore(round(sum(score * weight for score, weight in parts) / total, 2),
                       {**explanation, "data_coverage_pct": round(coverage * 100, 1)}, len(parts), round(coverage, 3))
