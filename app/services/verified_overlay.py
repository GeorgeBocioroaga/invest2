"""The verified data of the last analysis with the newer numbers of the daily jobs written over it (WP-09), so the
"what to watch" thresholds and the user's own rules can be checked between two reports. In memory only; no network.

Taken from the newest fundamentals snapshot and daily close: price, forward P/E, EV/EBITDA, the margins, the revenue
growth, the current ratio and the EPS estimate revisions. A stored number older than the analysis changes nothing, and a
price without a date is never written. The result keeps the day of each number (WP-09.1): a snapshot taken today makes
current only what it brought.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.db.models import FundamentalsSnapshot
from app.services.analysis.watch import METRIC_KEYS, fiscal_years, metric_value
from app.services.factor_score import number, same_currency
from app.services.finance_provider import snapshot_to_dict
from app.services.latest_data import PricePoint

PERCENT_FIELDS = {"gross_margin": "gross_margin_ttm_pct", "operating_margin": "operating_margin_ttm_pct",
                  "revenue_growth_yoy": "revenue_growth_yoy_pct"}
VALUATION_FIELDS = {"forward_pe": "pe_forward", "ev_ebitda": "ev_ebitda"}
TREND_FIELDS = {"current": "current", "7daysAgo": "days_ago_7", "30daysAgo": "days_ago_30", "90daysAgo": "days_ago_90"}
# the fiscal years of a company without an analysis: Yahoo says "this one" and "the next one", not which they are
UNNAMED_YEARS = ("FY00", "FY01")
SAME_YEAR_TOLERANCE = 0.02


class OverlayDict(dict):
    """verified_data with the day each number in it is from: `metric_dates` by metric_key, `period_dates` by the fiscal
    year of the EPS estimate revisions. A plain copy of it loses the days."""

    def __init__(self, data: dict[str, Any], metric_dates: dict[str, date], period_dates: dict[str, date]) -> None:
        super().__init__(data)
        self.metric_dates = metric_dates
        self.period_dates = period_dates


def _known(values: dict[str, float | None]) -> dict[str, float]:
    return {key: value for key, value in values.items() if value is not None}


def _year_labels(verified: dict[str, Any], metrics: dict[str, Any]) -> tuple[str, ...]:
    """The names of Yahoo's 0y and +1y in this analysis; none when a fiscal year ended since then (the EPS of the year
    before is no longer the same), because its FY27 is now another row."""
    estimates = (verified.get("consensus_estimates") or {}).get("eps_usd") or {}
    years = fiscal_years(verified.get("eps_estimate_revisions") or {}) or fiscal_years(estimates)
    if not years:
        return UNNAMED_YEARS
    then = number((estimates.get(years[0]) or {}).get("year_ago"))
    now = number(((metrics.get("estimates") or {}).get("0y") or {}).get("yearAgoEps"))
    if then is not None and now is not None and abs(now - then) > SAME_YEAR_TOLERANCE * max(abs(then), 0.05):
        return ()
    return tuple(years[:2])


def _revisions(verified: dict[str, Any], metrics: dict[str, Any]) -> dict[str, Any]:
    """The rows of the estimate table the snapshot renews, by fiscal year."""
    trend = (metrics.get("revisions") or {}).get("trend") or {}
    fresh: dict[str, Any] = {}
    if not trend or not same_currency(metrics.get("extra") or {}):
        return fresh
    for label, period in zip(_year_labels(verified, metrics), ("0y", "+1y")):
        row = _known({name: number((trend.get(period) or {}).get(source)) for source, name in TREND_FIELDS.items()})
        if "current" in row and "days_ago_30" in row:
            fresh[label] = row
    return fresh


def _tables_day(metrics: dict[str, Any], snapshot: FundamentalsSnapshot) -> date:
    """The day the estimate tables were read: a snapshot can repeat those of an earlier one (keep_last_tables)."""
    read_on = metrics.get("tables_at")
    return date.fromisoformat(read_on) if isinstance(read_on, str) else snapshot.as_of_date


def _analysis_dates(verified: dict[str, Any], analysed_on: date | None) -> tuple[dict[str, date], dict[str, date]]:
    """The days of what the analysis itself holds (metric_dates, period_dates)."""
    if analysed_on is None:
        return {}, {}
    metrics = {key: analysed_on for key in METRIC_KEYS if metric_value(key, verified)[0] is not None}
    return metrics, dict.fromkeys(verified.get("eps_estimate_revisions") or {}, analysed_on)


def overlay(verified: dict[str, Any] | None, snapshot: FundamentalsSnapshot | None, price: PricePoint | None,
            analysed_on: date | None = None) -> OverlayDict:
    """A new dict; `verified` is not changed. `analysed_on`: the day of the analysis it comes from."""
    result = dict(verified or {})
    metric_dates, period_dates = _analysis_dates(result, analysed_on)
    valuation = dict(result.get("valuation_and_price") or {})
    health = dict(result.get("profitability_and_health") or {})
    if snapshot is not None and (analysed_on is None or snapshot.as_of_date >= analysed_on):
        metrics = snapshot_to_dict(snapshot)
        multiples = _known({name: number(metrics.get(source)) for source, name in VALUATION_FIELDS.items()})
        ratios = {name: round(value * 100, 4) for source, name in PERCENT_FIELDS.items()
                  if (value := number(metrics.get(source))) is not None}
        ratios |= _known({"current_ratio": number((metrics.get("extra") or {}).get("current_ratio"))})
        read_on = _tables_day(metrics, snapshot)
        rows = _revisions(result, metrics) if analysed_on is None or read_on >= analysed_on else {}
        valuation.update(multiples)
        health.update(ratios)
        result["eps_estimate_revisions"] = {**(result.get("eps_estimate_revisions") or {}), **rows}
        metric_dates.update(dict.fromkeys([*multiples, *ratios], snapshot.as_of_date))
        period_dates.update(dict.fromkeys(rows, read_on))
    if price is not None and price.as_of is not None:
        if analysed_on is None or price.as_of >= analysed_on or valuation.get("price_usd") is None:
            valuation["price_usd"] = price.value
            metric_dates["price_usd"] = price.as_of
    data = {**result, "valuation_and_price": valuation, "profitability_and_health": health}
    return OverlayDict(data, metric_dates, period_dates)
