"""Fact Registry v2 (WP-05): the figures of the newer calculations, with ids like the others (see facts.py).

3-year CAGRs (revenue, operating income, free cash flow), EV / FCF, the Rule of 40, the earnings yield, the
balance-sheet scores (Piotroski, Altman, Beneish, ROIC, Sloan accruals, stock compensation), the reaction to earnings
reports, the growth the price implies (reverse DCF), capex against depreciation with Burry's scenario, and the owner
earnings (buybacks that only offset the shares given to employees). All from the verified-data block: the prompt and
the substitution compute the same list, so the ids always match.
"""

from __future__ import annotations

from typing import Any


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _cagr(first: float | None, last: float | None, years: int) -> float | None:
    if first is None or last is None or first <= 0 or last <= 0 or years <= 0:
        return None
    return ((last / first) ** (1 / years) - 1) * 100


def add_valuation_extras(facts: Any, verified: dict[str, Any]) -> None:
    valuation = verified.get("valuation_and_price") or {}
    health = verified.get("profitability_and_health") or {}
    enterprise, fcf = _num(valuation.get("enterprise_value_usd")), _num(health.get("free_cashflow_ttm_usd"))
    if enterprise and fcf and fcf > 0:
        facts.add("EV / free cash flow (TTM)", enterprise / fcf, "x")
    pe = _num(valuation.get("pe_trailing"))
    if pe and pe > 0:
        facts.add("Earnings yield (1 / trailing P/E)", 100 / pe, "%", signed=False)


def add_growth_extras(facts: Any, verified: dict[str, Any]) -> None:
    annual = [a for a in ((verified.get("financial_health") or {}).get("annual") or []) if isinstance(a, dict)]
    if len(annual) >= 2:
        first, last = annual[0], annual[-1]
        years = len(annual) - 1
        span = f"{first.get('fiscal_year')}→{last.get('fiscal_year')} ({years} years)"
        for key, name in (("revenue_usd", "Revenue"), ("operating_income_usd", "Operating income"),
                          ("free_cashflow_usd", "Free cash flow")):
            facts.add(f"{name} CAGR {span}", _cagr(_num(first.get(key)), _num(last.get(key)), years), "%",
                      signed=False)
    health = verified.get("profitability_and_health") or {}
    growth, revenue, fcf = (_num(health.get(k)) for k in ("revenue_growth_yoy_pct", "revenue_ttm_usd",
                                                         "free_cashflow_ttm_usd"))
    if growth is not None and revenue and fcf is not None:
        margin = fcf / revenue * 100
        facts.add("Rule of 40 (revenue growth % + FCF margin %)", growth + margin, "%", signed=False,
                  basis=f"{growth:.1f} + {margin:.1f}")


def add_balance_scores(facts: Any, verified: dict[str, Any]) -> None:
    health = verified.get("financial_health") or {}
    ratios = health.get("ratios_last_year") or {}
    evaluated = health.get("piotroski_criteria_evaluated")
    facts.add("Piotroski F-score", _num(health.get("piotroski_f_score")), "score",
              basis=f"of {evaluated} criteria" if evaluated else "of 9")
    facts.add("Altman Z-score", _num(health.get("altman_z_original")), "num", basis="distress < 1.81, safe > 2.99")
    facts.add("Altman Z''-score (non-manufacturing)", _num(health.get("altman_z2_non_manufacturing")), "num",
              basis="distress < 1.1, safe > 2.6")
    facts.add("Beneish M-score", _num(health.get("beneish_m_score")), "num", basis="above -1.78 = possible manipulation")
    facts.add("ROIC (last fiscal year)", _num(ratios.get("roic_pct")), "%", signed=False)
    facts.add("Sloan accruals (last fiscal year)", _num(ratios.get("accruals_pct")), "%", signed=False)
    facts.add("Stock compensation as % of revenue (last fiscal year)", _num(ratios.get("sbc_pct_revenue")), "%",
              signed=False)


def add_signals(facts: Any, verified: dict[str, Any]) -> None:
    summary = (verified.get("earnings_reactions") or {}).get("summary") or {}
    reports, beats = _num(summary.get("reports")), _num(summary.get("beats"))
    if reports and beats is not None:
        facts.add(f"Earnings beat rate over the last {int(reports)} reports", beats / reports * 100, "%",
                  signed=False, basis=f"{int(beats)} of {int(reports)}")
    facts.add("Mean 1-day excess return after a beat (vs. SPY)", _num(summary.get("mean_excess_1d_after_beat_pct")),
              "%")
    facts.add("Mean absolute 1-day excess move after a report", _num(summary.get("mean_abs_excess_1d_pct")), "%",
              signed=False)

    implied = verified.get("implied_growth") or {}
    if implied.get("available"):
        for base in implied.get("bases") or []:
            if isinstance(base, dict):
                name = "TTM FCF" if base.get("basis") == "ttm" else f"{base.get('basis')} FCF"
                facts.add(f"Implied 10-year FCF growth priced in ({name})", _num(base.get("implied_fcf_growth_pct")),
                          "%", signed=False)
        facts.add("Discount rate of the reverse DCF", _num(implied.get("discount_rate_pct")), "%", signed=False)

    capex = verified.get("capex_depreciation") or {}
    if capex.get("available"):
        facts.add("Capex / depreciation (TTM)", _num((capex.get("ttm") or {}).get("capex_to_depreciation")), "x")
        latest = next((y for y in capex.get("years") or [] if isinstance(y, dict)), {})
        year = str(latest.get("fiscal_year_end") or "")[:4]
        facts.add(f"Capex as % of revenue (FY ending {year})", _num(latest.get("capex_pct_revenue")), "%",
                  signed=False)
        facts.add(f"Implied useful life of the assets (FY ending {year})", _num(latest.get("implied_useful_life_years")),
                  "years")
        realistic = (capex.get("scenario") or {}).get("realistic") or {}
        facts.add("Burry scenario (servers over 3 years): extra depreciation per year",
                  _num(realistic.get("extra_depreciation_usd")), "usd")
        facts.add("Burry scenario: extra depreciation as % of pretax income", _num(realistic.get("pct_of_pretax_income")),
                  "%", signed=False)
        facts.add("Burry scenario: EPS impact per share", _num(realistic.get("eps_impact_usd")), "usd_share")

    owner = verified.get("owner_earnings") or {}
    if owner.get("available"):
        total = owner.get("total") or {}
        facts.add("Buyback offset (share of buybacks that only offset employee shares, 3 years)",
                  _num(total.get("buyback_offset_pct")), "%", signed=False)
        facts.add("Market cost of employee shares vs. reported stock compensation", _num(total.get("cost_to_sbc")), "x")
        facts.add("Owner FCF at market cost as % of FCF", _num(total.get("owner_fcf_market_pct_of_fcf")), "%",
                  signed=False)
        facts.add("Owner FCF market yield", _num((owner.get("yields") or {}).get("owner_fcf_market_yield_pct")), "%",
                  signed=False)
