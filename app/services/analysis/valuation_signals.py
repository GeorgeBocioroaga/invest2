"""Two calculations for the company page and the verified data (no network, no model):

1. How the stock reacted to its last earnings reports: for each report with a known announcement time, the price move
   on the first trading day after it (a report after the close moves the next day; one before the open, the same
   day) and over the next 5 trading days, both against SPY, next to the EPS surprise. Summary: the average size of
   the move, how often a beat was followed by a rise, the mean reaction after beats and after misses.

2. The growth the price implies (a reverse DCF): the constant yearly growth of the free cash flow over 10 years that,
   with a discount rate of risk-free + beta × equity premium (kept between 7% and 13%) and 3% growth afterwards,
   gives today's enterprise value (market cap + debt − cash). Also at ±1 point of discount rate, because the answer
   depends on it. Not for banks and insurers (their cash flow is not a free cash flow) or a negative cash flow.
"""

from __future__ import annotations

import bisect
from datetime import date, datetime
from typing import Any

RISK_FREE_PCT = 4.3  # 10-year US Treasury, late 2026 (approximate; the ±1 point line shows the sensitivity)
EQUITY_PREMIUM_PCT = 5.0
TERMINAL_GROWTH_PCT = 3.0
YEARS = 10
REACTIONS = 8


# ── 1. Reactions to earnings reports ─────────────────────────────────────────

def _parse_when(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _index(dates: list[date], day: date) -> int:
    """The position of the last trading day on or before `day` (-1 if none)."""
    return bisect.bisect_right(dates, day) - 1


def earnings_reactions(eps_history: dict[Any, dict[str, Any]], prices: dict[str, list] | None,
                       spy: dict[str, list] | None, limit: int = REACTIONS) -> dict[str, Any]:
    prices, spy = prices or {}, spy or {}
    dates = [date.fromisoformat(d) for d in prices.get("dates") or []]
    closes = prices.get("prices") or []
    spy_dates = [date.fromisoformat(d) for d in spy.get("dates") or []]
    spy_closes = spy.get("prices") or []
    rows = []
    for quarter, item in sorted(eps_history.items(), key=lambda kv: str(kv[1].get("announced") or ""), reverse=True):
        when = _parse_when(item.get("announced"))
        if when is None or not dates:
            continue
        # before the open (morning) the reaction is that day's close vs. the day before; after the close (afternoon
        # or evening) it is the next day's close vs. that day's
        after_close = when.hour >= 12
        i = _index(dates, when.date())
        if i < 0:
            continue
        if after_close:
            base, react = i, i + 1
        else:
            base, react = (i - 1, i) if dates[i] == when.date() else (i, i + 1)
        if base < 0 or react + 5 >= len(dates):
            continue

        def move(a: int, b: int) -> float | None:
            if not closes[a]:
                return None
            own = closes[b] / closes[a] - 1
            sa, sb = _index(spy_dates, dates[a]), _index(spy_dates, dates[b])
            if sa < 0 or sb < 0 or not spy_closes[sa]:
                return round(own * 100, 2)
            return round((own - (spy_closes[sb] / spy_closes[sa] - 1)) * 100, 2)

        rows.append({
            "quarter": getattr(quarter, "label", str(quarter)),
            "announced": when.date().isoformat(),
            "timing": "after_close" if after_close else "before_open",
            "eps_surprise_pct": item.get("surprise_pct"),
            "move_1d_pct": round((closes[react] / closes[base] - 1) * 100, 2) if closes[base] else None,
            "excess_1d_pct": move(base, react),
            "excess_5d_pct": move(base, react + 5),
        })
        if len(rows) >= limit:
            break
    moves = [r["excess_1d_pct"] for r in rows if r["excess_1d_pct"] is not None]
    beats = [r for r in rows if (r["eps_surprise_pct"] or 0) > 0 and r["excess_1d_pct"] is not None]
    misses = [r for r in rows if r["eps_surprise_pct"] is not None and r["eps_surprise_pct"] < 0
              and r["excess_1d_pct"] is not None]

    def mean(values: list[float]) -> float | None:
        return round(sum(values) / len(values), 2) if values else None

    return {
        "reports": rows,
        "summary": {
            "reports": len(rows),
            "mean_abs_excess_1d_pct": mean([abs(m) for m in moves]),
            "beats": len(beats),
            "beats_followed_by_rise": sum(1 for r in beats if r["excess_1d_pct"] > 0),
            "mean_excess_1d_after_beat_pct": mean([r["excess_1d_pct"] for r in beats]),
            "misses": len(misses),
            "mean_excess_1d_after_miss_pct": mean([r["excess_1d_pct"] for r in misses]),
        } if rows else None,
    }


# ── 2. The growth implied by the price ───────────────────────────────────────

def _present_value(fcf: float, growth: float, rate: float, terminal: float, years: int) -> float:
    value, flow = 0.0, fcf
    for t in range(1, years + 1):
        flow *= 1 + growth
        value += flow / (1 + rate) ** t
    return value + flow * (1 + terminal) / (rate - terminal) / (1 + rate) ** years


def solve_growth(fcf: float, enterprise_value: float, rate: float, terminal: float = TERMINAL_GROWTH_PCT / 100,
                 years: int = YEARS) -> float | None:
    """The constant yearly FCF growth that makes the discounted flows equal the enterprise value (bisection)."""
    if fcf <= 0 or enterprise_value <= 0 or rate <= terminal:
        return None
    low, high = -0.5, 1.5
    if not _present_value(fcf, low, rate, terminal, years) <= enterprise_value <= _present_value(
            fcf, high, rate, terminal, years):
        return None
    for _ in range(100):
        mid = (low + high) / 2
        if _present_value(fcf, mid, rate, terminal, years) < enterprise_value:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def discount_rate(beta: float | None) -> float:
    beta = beta if isinstance(beta, (int, float)) and beta > 0 else 1.0
    return min(13.0, max(7.0, RISK_FREE_PCT + beta * EQUITY_PREMIUM_PCT))


def last_fiscal_fcf(financial_health: dict[str, Any] | None) -> tuple[float | None, str | None]:
    """The free cash flow of the last fiscal year (revenue × FCF margin, from the annual statements)."""
    for period in reversed((financial_health or {}).get("periods") or []):
        ratios = period.get("ratios") or {}
        if ratios.get("revenue") and ratios.get("fcf_margin_pct") is not None:
            return ratios["revenue"] * ratios["fcf_margin_pct"] / 100, period.get("label")
    return None, None


def _basis(fcf: float | None, enterprise: float, rate: float) -> dict[str, Any]:
    out: dict[str, Any] = {"free_cashflow_usd": round(fcf) if fcf is not None else None}
    if fcf is None:
        return {**out, "reason": "missing_data"}
    if fcf <= 0:
        return {**out, "reason": "negative_fcf"}
    out["fcf_yield_pct"] = round(fcf / enterprise * 100, 2)
    for key, r in (("implied_fcf_growth_pct", rate), ("at_rate_minus_1_pct", rate - 1), ("at_rate_plus_1_pct", rate + 1)):
        growth = solve_growth(fcf, enterprise, r / 100)
        out[key] = round(growth * 100, 1) if growth is not None else None
    if out["implied_fcf_growth_pct"] is None:
        out["reason"] = "out_of_range"
    return out


def implied_growth(valuation: dict[str, Any], health: dict[str, Any], financial_health: dict[str, Any] | None,
                   ) -> dict[str, Any]:
    """On two bases: the last 12 months (Yahoo; current, but a year of heavy investment can make it ~0) and the last
    fiscal year (the annual statements; steadier, but up to a year old)."""
    if (financial_health or {}).get("financial_sector"):
        return {"available": False, "reason": "financial_sector"}
    market_cap = valuation.get("market_cap_usd")
    if not market_cap:
        return {"available": False, "reason": "missing_data"}
    enterprise = market_cap + (health.get("total_debt_usd") or 0) - (health.get("cash_usd") or 0)
    if enterprise <= 0:
        return {"available": False, "reason": "missing_data"}
    rate = discount_rate(valuation.get("beta"))
    annual, label = last_fiscal_fcf(financial_health)
    bases = [{"basis": "ttm", **_basis(health.get("free_cashflow_ttm_usd"), enterprise, rate)},
             {"basis": label or "fiscal_year", **_basis(annual, enterprise, rate)}]
    return {
        "available": any(b.get("implied_fcf_growth_pct") is not None for b in bases),
        "enterprise_value_usd": round(enterprise),
        "discount_rate_pct": round(rate, 2),
        "terminal_growth_pct": TERMINAL_GROWTH_PCT,
        "years": YEARS,
        "bases": bases,
    }
