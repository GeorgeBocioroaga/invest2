"""Analiza bilanțului și a calității rezultatelor, din situațiile financiare anuale (yfinance).

Indicatori pe fiecare an fiscal (lichiditate, îndatorare, rentabilitate, eficiență, calitatea
profitului, diluare) și trei scoruri clasice:
- Piotroski F-Score (0–9): sănătatea financiară, 9 criterii binare (Piotroski, 2000)
- Altman Z / Z'': riscul de faliment (Z original pentru producători, Z'' pentru non-producători)
- Beneish M-Score: probabilitatea de manipulare a profitului (prag −1,78)
Toate se calculează doar din date raportate; un criteriu fără date rămâne „neevaluat", nu ghicit.
"""

from __future__ import annotations

from typing import Any

from app.services.analysis.health_scores import (  # noqa: F401 - re-exported (tests, older imports)
    FINANCIAL_SECTORS,
    MANUFACTURING_SECTORS,
    _avg,
    _div,
    _num,
    _pct,
    _round,
    altman,
    beneish,
    piotroski,
)
from app.services.analysis.quarters import fiscal_quarter

# linie din raport → denumiri yfinance posibile (prima găsită câștigă)
LINES: dict[str, tuple[str, ...]] = {
    # bilanț
    "total_assets": ("Total Assets",),
    "current_assets": ("Current Assets",),
    "cash": ("Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"),
    "receivables": ("Accounts Receivable", "Receivables"),
    "inventory": ("Inventory",),
    "net_ppe": ("Net PPE",),
    "goodwill_intangibles": ("Goodwill And Other Intangible Assets",),
    "securities": ("Investments And Advances", "Long Term Equity Investment", "Other Investments"),
    "total_liabilities": ("Total Liabilities Net Minority Interest",),
    "current_liabilities": ("Current Liabilities",),
    "payables": ("Accounts Payable", "Payables"),
    "total_debt": ("Total Debt",),
    "long_term_debt": ("Long Term Debt", "Long Term Debt And Capital Lease Obligation"),
    "equity": ("Stockholders Equity", "Common Stock Equity"),
    "retained_earnings": ("Retained Earnings",),
    "working_capital": ("Working Capital",),
    "shares": ("Ordinary Shares Number", "Share Issued"),
    "invested_capital": ("Invested Capital",),
    # contul de profit și pierdere
    "revenue": ("Total Revenue", "Operating Revenue"),
    "cogs": ("Cost Of Revenue", "Reconciled Cost Of Revenue"),
    "gross_profit": ("Gross Profit",),
    "sga": ("Selling General And Administration",),
    "ebit": ("EBIT", "Operating Income"),
    "ebitda": ("EBITDA", "Normalized EBITDA"),
    "interest_expense": ("Interest Expense", "Interest Expense Non Operating"),
    "net_income": ("Net Income", "Net Income Common Stockholders"),
    "net_income_cont": ("Net Income Continuous Operations",
                        "Net Income From Continuing Operation Net Minority Interest", "Net Income"),
    "tax_rate": ("Tax Rate For Calcs",),
    # fluxuri de numerar
    "ocf": ("Operating Cash Flow", "Cash Flow From Continuing Operating Activities"),
    "capex": ("Capital Expenditure",),
    "fcf": ("Free Cash Flow",),
    "sbc": ("Stock Based Compensation",),
    "buybacks": ("Repurchase Of Capital Stock", "Common Stock Payments"),
    "dividends": ("Cash Dividends Paid", "Common Stock Dividend Paid"),
    "depreciation": ("Depreciation", "Depreciation And Amortization", "Depreciation Amortization Depletion"),
}
QUARTER_LINES = ("cash", "total_debt", "equity", "current_assets", "current_liabilities", "total_assets")

# Rândurile tabelului: cheie, etichetă, unitate, direcția „mai bine" (up/down/None), grup.
# Etichetele și grupurile sunt în engleză; traducerea e în app/locales/ro/analysis_labels.json.
ROWS: list[tuple[str, str, str, str | None, str]] = [
    ("revenue", "Revenue", "usd", "up", "Results"),
    ("revenue_growth_pct", "Revenue growth", "pct", "up", "Results"),
    ("gross_margin_pct", "Gross margin", "pct", "up", "Results"),
    ("operating_margin_pct", "Operating margin (EBIT)", "pct", "up", "Results"),
    ("net_margin_pct", "Net margin", "pct", "up", "Results"),
    ("fcf_margin_pct", "FCF margin", "pct", "up", "Results"),
    ("current_ratio", "Current ratio", "x", "up", "Liquidity"),
    ("quick_ratio", "Quick ratio", "x", "up", "Liquidity"),
    ("cash_ratio", "Cash ratio", "x", "up", "Liquidity"),
    ("cash", "Cash + short-term investments", "usd", "up", "Liquidity"),
    ("total_debt", "Total debt", "usd", "down", "Leverage"),
    ("net_debt", "Net debt", "usd", "down", "Leverage"),
    ("debt_to_equity", "Debt / equity", "x", "down", "Leverage"),
    ("net_debt_to_ebitda", "Net debt / EBITDA", "x", "down", "Leverage"),
    ("interest_coverage", "Interest coverage (EBIT / interest)", "x", "up", "Leverage"),
    ("equity_ratio_pct", "Equity / assets", "pct", "up", "Leverage"),
    ("goodwill_pct_assets", "Goodwill + intangibles / assets", "pct", "down", "Leverage"),
    ("roe_pct", "ROE", "pct", "up", "Returns"),
    ("roa_pct", "ROA", "pct", "up", "Returns"),
    ("roic_pct", "ROIC", "pct", "up", "Returns"),
    ("asset_turnover", "Asset turnover", "x", "up", "Returns"),
    ("dso", "Days sales outstanding (DSO)", "days", "down", "Efficiency"),
    ("dio", "Days inventory outstanding (DIO)", "days", "down", "Efficiency"),
    ("dpo", "Days payables outstanding (DPO)", "days", None, "Efficiency"),
    ("ccc", "Cash conversion cycle", "days", "down", "Efficiency"),
    ("fcf_conversion_pct", "FCF conversion (FCF / net income)", "pct", "up", "Earnings quality"),
    ("accruals_pct", "Accruals (net income − OCF) / assets", "pct", "down", "Earnings quality"),
    ("sbc_pct_revenue", "Stock-based compensation / revenue", "pct", "down", "Earnings quality"),
    ("shares_change_pct", "Change in share count", "pct", "down", "Shareholders"),
    ("buybacks", "Share buybacks", "usd", None, "Shareholders"),
    ("dividends", "Dividends paid", "usd", None, "Shareholders"),
]


def frames_to_periods(frames: list[Any], fy_end_month: int, quarterly: bool = False) -> list[dict[str, Any]]:
    """Coloanele (date) din bilanț / cont de profit / cash-flow → perioade cu liniile din LINES, crescător."""
    by_label: dict[str, dict[str, Any]] = {}
    for frame in frames:
        if frame is None or getattr(frame, "empty", True):
            continue
        for column in frame.columns:
            if not hasattr(column, "date"):
                continue
            fq = fiscal_quarter(column.date(), fy_end_month)
            label = fq.label if quarterly else f"FY{fq.fiscal_year % 100:02d}"
            period = by_label.setdefault(label, {"label": label, "end": column.date().isoformat(),
                                                 "_sort": (fq.fiscal_year, fq.quarter)})
            for key, names in LINES.items():
                if period.get(key) is not None:
                    continue
                for name in names:
                    if name in frame.index:
                        value = _num(frame.at[name, column])
                        if value is not None:
                            period[key] = value
                            break
    periods = [p for p in by_label.values() if p.get("total_assets") is not None or p.get("revenue") is not None]
    periods.sort(key=lambda p: p["_sort"])
    for p in periods:
        p.pop("_sort", None)
    return periods


# ── Indicatori ───────────────────────────────────────────────────────────────

def compute_ratios(current: dict[str, Any], previous: dict[str, Any] | None) -> dict[str, float | None]:
    c, p = current, previous or {}
    revenue, cogs = c.get("revenue"), c.get("cogs")
    if cogs is None and revenue is not None and c.get("gross_profit") is not None:
        cogs = revenue - c["gross_profit"]
    cash, debt = c.get("cash"), c.get("total_debt")
    inventory = c.get("inventory") or 0.0
    avg_assets = _avg(c.get("total_assets"), p.get("total_assets"))
    avg_equity = _avg(c.get("equity"), p.get("equity"))
    avg_invested = _avg(c.get("invested_capital"), p.get("invested_capital"))
    tax_rate = c.get("tax_rate") if c.get("tax_rate") is not None and 0 <= c["tax_rate"] < 0.5 else 0.21
    net_debt = debt - cash if debt is not None and cash is not None else None
    ebitda, ebit, ni = c.get("ebitda"), c.get("ebit"), c.get("net_income")
    interest = abs(c["interest_expense"]) if c.get("interest_expense") else None
    dso = _div(c.get("receivables"), revenue)
    dio = _div(c.get("inventory"), cogs)
    dpo = _div(c.get("payables"), cogs)
    ratios = {
        "revenue": revenue,
        "revenue_growth_pct": _pct(_div(revenue, p.get("revenue")) - 1) if _div(revenue, p.get("revenue")) else None,
        "gross_margin_pct": _pct(_div(c.get("gross_profit"), revenue)),
        "operating_margin_pct": _pct(_div(ebit, revenue)),
        "net_margin_pct": _pct(_div(ni, revenue)),
        "fcf_margin_pct": _pct(_div(c.get("fcf"), revenue)),
        "current_ratio": _div(c.get("current_assets"), c.get("current_liabilities")),
        "quick_ratio": (_div(c["current_assets"] - inventory, c.get("current_liabilities"))
                        if c.get("current_assets") is not None else None),
        "cash_ratio": _div(cash, c.get("current_liabilities")),
        "cash": cash,
        "total_debt": debt,
        "net_debt": net_debt,
        "debt_to_equity": _div(debt, c["equity"]) if (c.get("equity") or 0) > 0 else None,
        "net_debt_to_ebitda": _div(net_debt, ebitda) if (ebitda or 0) > 0 else None,
        "interest_coverage": _div(ebit, interest) if interest else None,
        "equity_ratio_pct": _pct(_div(c.get("equity"), c.get("total_assets"))),
        "goodwill_pct_assets": _pct(_div(c.get("goodwill_intangibles"), c.get("total_assets"))),
        "roe_pct": _pct(_div(ni, avg_equity)) if (avg_equity or 0) > 0 else None,
        "roa_pct": _pct(_div(ni, avg_assets)),
        "roic_pct": _pct(_div(ebit * (1 - tax_rate), avg_invested)) if ebit is not None and (avg_invested or 0) > 0 else None,
        "asset_turnover": _div(revenue, avg_assets),
        "dso": dso * 365 if dso is not None else None,
        "dio": dio * 365 if dio is not None else None,
        "dpo": dpo * 365 if dpo is not None else None,
        "fcf_conversion_pct": _pct(_div(c.get("fcf"), ni)) if (ni or 0) > 0 else None,
        # Sloan: acumulări mari (profit mult peste numerar) = profit de calitate mai slabă
        "accruals_pct": (_pct(_div(ni - c["ocf"], avg_assets)) if ni is not None and c.get("ocf") is not None else None),
        "sbc_pct_revenue": _pct(_div(c.get("sbc"), revenue)),
        "shares_change_pct": _pct(_div(c.get("shares"), p.get("shares")) - 1) if _div(c.get("shares"), p.get("shares")) else None,
        "buybacks": abs(c["buybacks"]) if c.get("buybacks") is not None else None,
        "dividends": abs(c["dividends"]) if c.get("dividends") is not None else None,
    }
    if ratios["dso"] is not None and ratios["dpo"] is not None:
        ratios["ccc"] = ratios["dso"] + (ratios["dio"] or 0.0) - ratios["dpo"]
    else:
        ratios["ccc"] = None
    return {k: (_round(v) if isinstance(v, float) and k not in ("revenue", "cash", "total_debt", "net_debt",
                                                                   "buybacks", "dividends") else v)
            for k, v in ratios.items()}


# ── Scoruri ──────────────────────────────────────────────────────────────────

def quarterly_trend(periods: list[dict[str, Any]]) -> list[dict[str, Any]]:
    trend = []
    for q in periods:
        cash, debt = q.get("cash"), q.get("total_debt")
        trend.append({
            "label": q["label"], "end": q["end"],
            "cash": cash, "total_debt": debt,
            "net_debt": debt - cash if debt is not None and cash is not None else None,
            "equity": q.get("equity"),
            "current_ratio": _round(_div(q.get("current_assets"), q.get("current_liabilities"))),
            "debt_to_equity": _round(_div(debt, q["equity"])) if (q.get("equity") or 0) > 0 else None,
        })
    return trend


def analyze_financial_health(balance: Any, income: Any, cashflow: Any, quarterly_balance: Any,
                             fy_end_month: int, market_cap: float | None, sector: str | None) -> dict[str, Any]:
    annual = frames_to_periods([balance, income, cashflow], fy_end_month)
    if not annual:
        return {"available": False}
    periods = []
    for i, period in enumerate(annual):
        previous = annual[i - 1] if i > 0 else None
        periods.append({"label": period["label"], "end": period["end"], "ratios": compute_ratios(period, previous)})
    t = annual[-1]
    t1 = annual[-2] if len(annual) >= 2 else None
    t2 = annual[-3] if len(annual) >= 3 else None
    quarters = frames_to_periods([quarterly_balance], fy_end_month, quarterly=True)
    return {
        "available": True,
        "latest_label": t["label"],
        "periods": periods,
        "quarters": quarterly_trend(quarters),
        "scores": {
            "piotroski": piotroski(t, t1, t2) if t1 else None,
            "altman": altman(t, market_cap, sector),
            "beneish": beneish(t, t1, sector) if t1 else None,
        },
        "financial_sector": sector in FINANCIAL_SECTORS,
    }
