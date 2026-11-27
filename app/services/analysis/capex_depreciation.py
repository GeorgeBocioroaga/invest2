"""Investment (capex) and depreciation: the test of Michael Burry's argument that the AI cloud providers stretch the
useful life of their servers (5-6 years instead of 2-3), which understates depreciation and inflates earnings
(CNBC, 11.11.2025). From the yearly and quarterly statements yfinance already returns; no extra network calls.

Per fiscal year:
- capex / revenue, capex / operating cash flow, capex / depreciation (above 1 the asset base grows; far above it, a
  wave of depreciation is coming as the new servers and buildings enter service);
- implied useful life = the average depreciable base (gross PP&E − land − construction in progress, which is not
  depreciated yet) / the year's depreciation. It blends buildings (~30 years) with servers (~5-6), so the level says
  less than the trend: a life that lengthens while capex climbs is the warning sign;
- the share already depreciated (accumulated depreciation / depreciable base): low = young assets, most of their
  depreciation still ahead; and the construction in progress, depreciated only once in service.
The last 4 quarters (TTM): capex, depreciation and their ratio, since 2026 capex moved faster than any fiscal year.

Two what-if scenarios (not facts), each as extra yearly depreciation, a share of pre-tax income and per share after
a 21% tax, with 3 years instead of the server life the company discloses (6 when unknown):
- realistic: only the servers bought in the last 3 fiscal years — SERVER_SHARE of that capex (Microsoft's CFO: about
  half of capex goes to CPUs/GPUs and other short-lived assets, two-thirds in the quarter to December 2025). For the
  five large cloud providers this gives about Burry's own estimate ($176 billion over 2026-2028);
- upper bound: the whole equipment line (gross PP&E minus land, buildings, leases and construction in progress;
  Yahoo's lines are coarse: Alphabet's "technical infrastructure" also holds data-centre buildings).
The server lives and their changes come from the annual reports (re-checked on 26.11.2026); since 2020 almost every
change lengthened them. WP-07: the life read from the newest 10-K / 10-Q / 20-F (sec_filings_text, the property and
equipment note) completes this table for the other companies (with_disclosed_life); where the table has the company it
wins (checked by hand) and a different disclosed life is flagged.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

SCENARIO_LIFE = 3.0  # years, Burry's "2-3"
COMPANY_LIFE = 6.0  # years: the server life most large cloud providers disclose
# server lives from the annual reports (re-checked 26.11.2026)
SERVER_LIFE = {"MSFT": 6.0, "GOOGL": 6.0, "GOOG": 6.0, "AMZN": 5.0, "META": 5.5, "ORCL": 6.0, "CRWV": 6.0,
               "NBIS": 5.0}
# the declared changes behind them (shown on the page; English, translated on display)
POLICY_CHANGES = {
    "MSFT": ["servers: 4 → 6 years (fiscal 2023)",
             "data centres and offices: 15 → 25 years from fiscal 2027 (July 2026): the blended life rises for buildings"],
    "GOOGL": ["servers: 4 → 6 years (2023)"], "GOOG": ["servers: 4 → 6 years (2023)"],
    "AMZN": ["part of the servers: 6 → 5 years (2025), the only shortening"],
    "META": ["servers and network: 5 → 5.5 years (2025)"],
    "ORCL": ["servers and network: 5 → 6 years (fiscal 2025)"],
    "CRWV": ["technology equipment: 5 → 6 years (2023)"],
    "NBIS": ["servers and network: 4 → 5 years (2026)"],
}
SERVER_SHARE = 0.5  # of capex, for the realistic scenario
TAX_RATE = 0.21
YEARS = 4
WAVE_RATIO = 2.5  # TTM capex / depreciation above this: a wave of depreciation is coming


def _row(frame: Any, *names: str) -> list[float | None]:
    if frame is None or getattr(frame, "empty", True):
        return []
    for name in names:
        if name in frame.index:
            return [None if v != v else float(v) for v in frame.loc[name].tolist()]  # NaN → None
    return []


def _at(values: list[float | None], i: int) -> float | None:
    return values[i] if i < len(values) else None


def _ratio(a: float | None, b: float | None, scale: float = 1.0, digits: int = 2) -> float | None:
    return round(a / b * scale, digits) if a is not None and b else None


def _equipment(balance: Any) -> float | None:
    """Gross PP&E minus land, buildings, leases, "properties" and construction in progress (latest year); None when
    Yahoo gives no breakdown at all (the whole base would include the buildings)."""
    parts = {name: _at(_row(balance, name), 0) for name in (
        "Land And Improvements", "Buildings And Improvements", "Construction In Progress", "Leases", "Properties",
        "Machinery Furniture Equipment", "Other Properties")}
    gross = _at(_row(balance, "Gross PPE"), 0)
    if not gross or not any(parts[k] for k in ("Buildings And Improvements", "Machinery Furniture Equipment",
                                               "Other Properties")):
        return None
    removed = sum(parts[k] or 0 for k in ("Land And Improvements", "Buildings And Improvements",
                                          "Construction In Progress", "Leases", "Properties"))
    value = gross - removed
    return value if value > 0 else None


def _impact(extra: float, pretax: float | None, shares: float | None) -> dict[str, Any]:
    return {"extra_depreciation_usd": round(extra),
            "pct_of_pretax_income": _ratio(extra, pretax, 100, 1) if pretax and pretax > 0 else None,
            "eps_impact_usd": round(extra * (1 - TAX_RATE) / shares, 2) if shares else None}


def _apply_life(scenario: dict[str, Any], life: float) -> dict[str, Any]:
    """The scenario's impacts for a company life of `life` years (none when it is already ≤ 3 years)."""
    step = max(1 / SCENARIO_LIFE - 1 / life, 0.0)
    pretax, shares = scenario.get("pretax_income_usd"), scenario.get("diluted_shares")
    result = {**scenario, "company_life_years": life}
    if "realistic" in scenario:
        servers = scenario["realistic"]["servers_bought_usd"]
        result["realistic"] = {"servers_bought_usd": servers, **_impact(servers * step, pretax, shares)}
    if "upper_bound" in scenario:
        base = scenario["upper_bound"]["equipment_gross_usd"]
        result["upper_bound"] = {"equipment_gross_usd": base, **_impact(base * step, pretax, shares)}
    return result


def with_disclosed_life(capex: dict[str, Any], disclosure: dict[str, Any] | None, symbol: str = "") -> dict[str, Any]:
    """`capex` with the server life disclosed in the newest periodic report (sec_filings_text.useful_lives plus the
    form and date). Without SERVER_LIFE for the company the disclosed life replaces the usual 6 years and the scenario
    is recomputed; with it, the table wins and a difference of half a year or more is flagged. Pure: a new dict."""
    life = (disclosure or {}).get("server_life_years")
    if not capex.get("available") or not life:
        return capex
    source = " ".join(str(disclosure[k]) for k in ("form", "filed") if disclosure.get(k))
    result = deepcopy(capex)
    servers = [e for e in disclosure.get("entries") or [] if e.get("category") == "servers"]
    result["disclosed_life"] = {"years": life, "source": source, "text": servers[0]["text"] if servers else None}
    scenario = result.get("scenario")
    if scenario and not scenario.get("company_life_known") and symbol.upper() not in SERVER_LIFE:
        result["scenario"] = {**_apply_life(scenario, float(life)), "company_life_known": True, "life_source": source}
    elif abs(SERVER_LIFE.get(symbol.upper(), (scenario or {}).get("company_life_years") or life) - life) >= 0.5:
        result["flags"] = [*result.get("flags", []), "life_disclosure_differs"]
    return result


def capex_depreciation(balance: Any, cashflow: Any, income: Any, quarterly_cashflow: Any = None,
                       symbol: str = "") -> dict[str, Any]:
    columns = list(getattr(balance, "columns", None) if balance is not None else [])
    gross = _row(balance, "Gross PPE")
    if not columns or not any(v for v in gross):
        return {"available": False}
    land = _row(balance, "Land And Improvements")
    cip = _row(balance, "Construction In Progress")
    accumulated = _row(balance, "Accumulated Depreciation")
    capex = [abs(v) if v is not None else None for v in _row(cashflow, "Capital Expenditure")]
    # depreciation alone when Yahoo splits it from the amortization of intangibles; otherwise D&A
    depreciation = _row(cashflow, "Depreciation")
    combined = _row(cashflow, "Depreciation And Amortization", "Depreciation Amortization Depletion",
                    "Reconciled Depreciation")
    ocf = _row(cashflow, "Operating Cash Flow")
    revenue = _row(income, "Total Revenue", "Operating Revenue")
    pretax = _row(income, "Pretax Income")
    shares = _row(income, "Diluted Average Shares")

    def base(i: int) -> float | None:
        g = _at(gross, i)
        return g - (_at(land, i) or 0) - (_at(cip, i) or 0) if g else None

    years = []
    for i in range(min(YEARS, len(columns))):
        dep = _at(depreciation, i) or _at(combined, i)
        bases = [b for b in (base(i), base(i + 1)) if b]
        average_base = sum(bases) / len(bases) if bases else None
        years.append({
            "fiscal_year_end": str(columns[i])[:10],
            "revenue_usd": _at(revenue, i),
            "capex_usd": _at(capex, i),
            "depreciation_usd": dep,
            "capex_pct_revenue": _ratio(_at(capex, i), _at(revenue, i), 100, 1),
            "capex_pct_ocf": _ratio(_at(capex, i), _at(ocf, i), 100, 1),
            "capex_to_depreciation": _ratio(_at(capex, i), dep),
            "implied_useful_life_years": _ratio(average_base, dep, digits=1),
            "share_depreciated_pct": _ratio(abs(_at(accumulated, i) or 0) or None, base(i), 100, 1),
            "construction_in_progress_usd": _at(cip, i),
            # Yahoo sometimes drops this line for the recent years: the base then holds assets not yet depreciated,
            # so the implied life is overstated and that year cannot be compared with one that has the line
            "construction_known": _at(cip, i) is not None,
            "gross_ppe_usd": _at(gross, i),
        })

    ttm: dict[str, Any] | None = None
    q_capex = [abs(v) if v is not None else None for v in _row(quarterly_cashflow, "Capital Expenditure")]
    q_dep = _row(quarterly_cashflow, "Depreciation And Amortization", "Depreciation Amortization Depletion",
                 "Reconciled Depreciation")
    if len([v for v in q_capex[:4] if v is not None]) == 4 and len([v for v in q_dep[:4] if v is not None]) == 4:
        capex_ttm, dep_ttm = sum(q_capex[:4]), sum(q_dep[:4])
        ttm = {"capex_usd": capex_ttm, "depreciation_usd": dep_ttm,
               "capex_to_depreciation": _ratio(capex_ttm, dep_ttm),
               "latest_quarter_capex_usd": q_capex[0], "latest_quarter_depreciation_usd": q_dep[0],
               "quarter_end": str(list(quarterly_cashflow.columns)[0])[:10]}

    scenario = None
    equipment_base = _equipment(balance)
    company_life = SERVER_LIFE.get(symbol.upper(), COMPANY_LIFE)
    recent_capex = [y["capex_usd"] for y in years[:3] if y["capex_usd"]]
    if equipment_base or len(recent_capex) == 3:
        scenario = {"company_life_years": company_life, "company_life_known": symbol.upper() in SERVER_LIFE,
                    "scenario_life_years": SCENARIO_LIFE, "server_share": SERVER_SHARE,
                    # kept so that a life disclosed in the filings can recompute the impacts (with_disclosed_life)
                    "pretax_income_usd": _at(pretax, 0), "diluted_shares": _at(shares, 0)}
        if len(recent_capex) == 3:
            scenario["realistic"] = {"servers_bought_usd": round(SERVER_SHARE * sum(recent_capex))}
        if equipment_base:
            scenario["upper_bound"] = {"equipment_gross_usd": equipment_base}
        scenario = _apply_life(scenario, company_life)

    latest, older = years[0], years[min(2, len(years) - 1)]
    life_now, life_before = latest["implied_useful_life_years"], older["implied_useful_life_years"]
    flags = []
    if ttm and (ttm["capex_to_depreciation"] or 0) >= WAVE_RATIO:
        flags.append("depreciation_wave")
    comparable = latest["construction_known"] == older["construction_known"]
    if comparable and life_now and life_before and life_now - life_before >= 0.5 and (
            latest["capex_pct_revenue"] or 0) > (older["capex_pct_revenue"] or 0):
        flags.append("life_lengthening")
    if (latest["share_depreciated_pct"] or 100) < 30:
        flags.append("young_assets")
    construction_gaps = any(y["construction_known"] for y in years) and not all(y["construction_known"] for y in years)
    return {"available": True, "years": years, "ttm": ttm, "scenario": scenario, "flags": flags,
            "construction_gaps": construction_gaps, "policy_changes": POLICY_CHANGES.get(symbol.upper(), [])}
