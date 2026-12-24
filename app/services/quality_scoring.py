"""Quality of the business and of its balance sheet, 0–100, from the fundamentals snapshot (WP-08).

  1. FCF yield (free cash flow / market cap)               30%   −2% → 0, +8% → 100
  2. profitability: operating margin and ROE, averaged     30%   −5% … +30% and 0% … +30%
  3. balance sheet: net debt / EBITDA                      20%   4.0x → 0, −0.5x (net cash) → 100;
     without it the current ratio, then debt to equity
  4. cash conversion: FCF / operating cash flow            20%   0 → 20, 0.85 → 100, negative FCF below 20;
     without FCF, the operating cash flow margin minus the net margin

Banks and insurers borrow and lend as their business, so free cash flow and net debt mean nothing for them: they are
scored on ROE (55%) and net margin (45%) alone. A missing part is left out and the weights are shared among the others.

Yahoo gives the cash flow in the currency of the statements and the market cap in that of the quote: for a foreign
issuer quoted in USD the two differ, and the FCF yield is left out rather than mixing currencies.
"""

from __future__ import annotations

from typing import Any

from app.services.factor_score import FactorScore, number, same_currency, scale, weighted

FINANCIAL_SECTORS = {"Financial Services", "Financials"}
W_FCF_YIELD = 0.30
W_PROFITABILITY = 0.30
W_BALANCE_SHEET = 0.20
W_CASH_CONVERSION = 0.20
W_FINANCIAL_ROE = 0.55
W_FINANCIAL_NET_MARGIN = 0.45
ACCRUAL_RANGE_PCT = 15.0  # operating cash flow margin − net margin: −15 points → 0, +15 → 100

_Part = tuple[float, dict[str, Any]]  # (score, what it was computed from)


def _fcf_yield(fcf: float | None, market_cap: float | None, extra: dict[str, Any]) -> _Part | None:
    if fcf is None or market_cap is None or market_cap <= 0 or not same_currency(extra):
        return None
    value = fcf / market_cap * 100.0
    return scale(value, -2.0, 8.0), {"value_pct": round(value, 2)}


def _profitability(metrics: dict[str, Any]) -> _Part | None:
    margin, roe = number(metrics.get("operating_margin")), number(metrics.get("roe"))
    leverage = number(metrics.get("debt_to_equity"))
    scores, used = [], {}
    if margin is not None:
        scores.append(scale(margin * 100.0, -5.0, 30.0))
        used["operating_margin_pct"] = round(margin * 100.0, 1)
    if roe is not None and not (leverage is not None and leverage < 0):  # negative equity: ROE is meaningless
        scores.append(scale(roe * 100.0, 0.0, 30.0))
        used["roe_pct"] = round(roe * 100.0, 1)
    return (sum(scores) / len(scores), used) if scores else None


def _balance_sheet(metrics: dict[str, Any], extra: dict[str, Any]) -> _Part | None:
    debt, cash, ebitda = (number(extra.get(key)) for key in ("total_debt", "total_cash", "ebitda"))
    if debt is not None and cash is not None and ebitda is not None and ebitda > 0:
        ratio = (debt - cash) / ebitda
        return 100.0 - scale(ratio, -0.5, 4.0), {"net_debt_ebitda": round(ratio, 2)}
    current = number(extra.get("current_ratio"))
    if current is not None:
        return scale(current, 0.7, 2.5), {"current_ratio": round(current, 2)}
    leverage = number(metrics.get("debt_to_equity"))  # Yahoo gives percent: 85.0 = 0.85x
    if leverage is not None and leverage >= 0:
        return 100.0 - scale(leverage, 0.0, 250.0), {"debt_to_equity_pct": round(leverage, 1)}
    return None


def _cash_conversion(metrics: dict[str, Any], extra: dict[str, Any], fcf: float | None) -> _Part | None:
    operating = number(extra.get("operating_cashflow"))
    if operating is None:
        return None
    if operating <= 0:  # the business itself uses cash: nothing is converted, whatever the ratios say
        return 0.0, {"operating_cashflow": operating}
    if fcf is not None:
        ratio = fcf / operating
        score = 20.0 + scale(ratio, 0.0, 0.85) * 0.8 if ratio >= 0 else scale(ratio, -1.0, 0.0) * 0.2
        return score, {"fcf_to_operating_cashflow": round(ratio, 2)}
    revenue, margin = number(extra.get("total_revenue")), number(metrics.get("net_margin"))
    if revenue is None or revenue <= 0 or margin is None:
        return None
    gap = (operating / revenue - margin) * 100.0
    return scale(gap, -ACCRUAL_RANGE_PCT, ACCRUAL_RANGE_PCT), {"cash_margin_minus_net_margin_pct": round(gap, 1)}


def _ratio(value: Any, low: float, high: float) -> _Part | None:
    ratio = number(value)
    return (scale(ratio * 100.0, low, high), {"value_pct": round(ratio * 100.0, 1)}) if ratio is not None else None


def compute_quality_score(metrics: dict[str, Any], market_cap: float | None = None) -> FactorScore:
    extra = metrics.get("extra") or {}
    financial = metrics.get("sector") in FINANCIAL_SECTORS
    if financial:
        components = (("roe", W_FINANCIAL_ROE, _ratio(metrics.get("roe"), 0.0, 22.0)),
                      ("net_margin", W_FINANCIAL_NET_MARGIN, _ratio(metrics.get("net_margin"), 5.0, 35.0)))
    else:
        fcf = number(metrics.get("fcf"))
        cap = number(market_cap) or number(extra.get("market_cap"))
        components = (("fcf_yield", W_FCF_YIELD, _fcf_yield(fcf, cap, extra)),
                      ("profitability", W_PROFITABILITY, _profitability(metrics)),
                      ("balance_sheet", W_BALANCE_SHEET, _balance_sheet(metrics, extra)),
                      ("cash_conversion", W_CASH_CONVERSION, _cash_conversion(metrics, extra, fcf)))
    explanation: dict[str, Any] = {"financial_sector": financial}
    parts = []
    for name, weight, part in components:
        if part is None:
            continue
        score, used = part
        parts.append((score, weight))
        explanation[name] = {**used, "score": round(score, 1), "weight": f"{weight:.0%}"}
    return weighted(parts, explanation)
