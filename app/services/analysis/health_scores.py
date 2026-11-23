"""The three accounting scores of the balance-sheet analysis: Piotroski F (0–9, financial strength), Altman Z / Z''
(bankruptcy risk: safe / grey / distress zone) and Beneish M (above −1.78 = possible earnings manipulation), plus the
small arithmetic helpers they share with financial_health.py."""

from __future__ import annotations

import math
from typing import Any

FINANCIAL_SECTORS = {"Financial Services", "Real Estate"}
MANUFACTURING_SECTORS = {"Industrials", "Basic Materials", "Energy", "Consumer Cyclical",
                         "Consumer Defensive", "Utilities"}


def _num(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(result) or math.isinf(result) else result


def _div(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or b == 0:
        return None
    return a / b


def _pct(value: float | None) -> float | None:
    return None if value is None else value * 100


def _avg(current: float | None, previous: float | None) -> float | None:
    if current is None:
        return None
    return (current + previous) / 2 if previous is not None else current


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


# ── Situații financiare → perioade ───────────────────────────────────────────


def piotroski(t: dict[str, Any], t1: dict[str, Any] | None, t2: dict[str, Any] | None) -> dict[str, Any]:
    """F-Score cu activele de la începutul anului, ca în lucrarea originală (dacă există)."""
    t1, t2 = t1 or {}, t2 or {}

    def roa(year: dict, begin: dict) -> float | None:
        return _div(year.get("net_income"), begin.get("total_assets") or year.get("total_assets"))

    def leverage(year: dict, begin: dict) -> float | None:
        if year.get("long_term_debt") is None:
            return None
        return _div(year["long_term_debt"], _avg(year.get("total_assets"), begin.get("total_assets")))

    def turnover(year: dict, begin: dict) -> float | None:
        return _div(year.get("revenue"), begin.get("total_assets") or year.get("total_assets"))

    def gross_margin(year: dict) -> float | None:
        return _div(year.get("gross_profit"), year.get("revenue"))

    roa_t, roa_t1 = roa(t, t1), roa(t1, t2) if t1 else None
    ocf_ratio = _div(t.get("ocf"), t1.get("total_assets") or t.get("total_assets"))
    lev_t, lev_t1 = leverage(t, t1), leverage(t1, t2) if t1 else None
    cr_t = _div(t.get("current_assets"), t.get("current_liabilities"))
    cr_t1 = _div(t1.get("current_assets"), t1.get("current_liabilities"))
    gm_t, gm_t1 = gross_margin(t), gross_margin(t1)
    at_t, at_t1 = turnover(t, t1), turnover(t1, t2) if t1 else None

    def cmp(a: float | None, b: float | None, better: str) -> bool | None:
        if a is None or b is None:
            return None
        return a > b if better == "up" else a <= b

    def fmt(value: float | None, pct: bool = True) -> str:
        if value is None:
            return "—"
        return f"{value * 100:.1f}%" if pct else f"{value:.2f}"

    # grupul, numele și verdictul sunt etichete englezești (traduse la afișare); detaliile sunt cifre
    criteria = [
        ("Profitability", "Positive ROA", None if roa_t is None else roa_t > 0, f"ROA {fmt(roa_t)}"),
        ("Profitability", "Positive operating cash flow",
         None if t.get("ocf") is None else t["ocf"] > 0, "OCF > 0" if (t.get("ocf") or 0) > 0 else "OCF ≤ 0"),
        ("Profitability", "Rising ROA", cmp(roa_t, roa_t1, "up"), f"{fmt(roa_t1)} → {fmt(roa_t)}"),
        ("Profitability", "Cash flow above net income (low accruals)", cmp(ocf_ratio, roa_t, "up"),
         f"OCF/assets {fmt(ocf_ratio)} vs ROA {fmt(roa_t)}"),
        ("Leverage and liquidity", "Falling long-term leverage", cmp(lev_t, lev_t1, "down"),
         f"{fmt(lev_t1)} → {fmt(lev_t)}"),
        ("Leverage and liquidity", "Rising current ratio", cmp(cr_t, cr_t1, "up"),
         f"{fmt(cr_t1, False)} → {fmt(cr_t, False)}"),
        ("Leverage and liquidity", "No new share issuance", cmp(t.get("shares"), t1.get("shares"), "down"),
         _shares_detail(t.get("shares"), t1.get("shares"))),
        ("Operating efficiency", "Rising gross margin", cmp(gm_t, gm_t1, "up"), f"{fmt(gm_t1)} → {fmt(gm_t)}"),
        ("Operating efficiency", "Rising asset turnover", cmp(at_t, at_t1, "up"),
         f"{fmt(at_t1, False)} → {fmt(at_t, False)}"),
    ]
    evaluated = [c for c in criteria if c[2] is not None]
    score = sum(1 for c in evaluated if c[2])
    if len(evaluated) < 9:
        verdict = "partial (incomplete data)"
    elif score >= 8:
        verdict = "strong"
    elif score >= 5:
        verdict = "moderate"
    else:
        verdict = "weak"
    return {
        "score": score, "evaluated": len(evaluated), "max": 9, "verdict": verdict,
        "criteria": [{"group": g, "name": n, "ok": ok, "detail": d} for g, n, ok, d in criteria],
    }


def _shares_detail(current: float | None, previous: float | None) -> str:
    change = _div(current, previous)
    if change is None:
        return "—"
    return f"{(change - 1) * 100:+.1f}% shares"


def _zone(value: float | None, safe: float, distress: float) -> str | None:
    """safe / grey / distress (analizele mai vechi au „sigură" / „gri" / „risc")."""
    if value is None:
        return None
    if value > safe:
        return "safe"
    if value < distress:
        return "distress"
    return "grey"


def altman(t: dict[str, Any], market_cap: float | None, sector: str | None) -> dict[str, Any]:
    if sector in FINANCIAL_SECTORS:
        return {"applicable": False, "note": "Not applicable to banks and financial / real-estate companies."}
    assets, liabilities = t.get("total_assets"), t.get("total_liabilities")
    working_capital = t.get("working_capital")
    if working_capital is None and t.get("current_assets") is not None and t.get("current_liabilities") is not None:
        working_capital = t["current_assets"] - t["current_liabilities"]
    x1, x2, x3 = _div(working_capital, assets), _div(t.get("retained_earnings"), assets), _div(t.get("ebit"), assets)
    x4_market, x4_book, x5 = _div(market_cap, liabilities), _div(t.get("equity"), liabilities), _div(t.get("revenue"), assets)
    z = (1.2 * x1 + 1.4 * x2 + 3.3 * x3 + 0.6 * x4_market + 1.0 * x5
         if None not in (x1, x2, x3, x4_market, x5) else None)
    z2 = (6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * x4_book if None not in (x1, x2, x3, x4_book) else None)
    primary = "z" if sector in MANUFACTURING_SECTORS else "z2"
    return {
        "applicable": True,
        "z": _round(z), "zone": _zone(z, 2.99, 1.81),
        "z2": _round(z2), "zone2": _zone(z2, 2.6, 1.1),
        "primary": primary,
        "inputs": {"x1": _round(x1, 3), "x2": _round(x2, 3), "x3": _round(x3, 3),
                   "x4_market": _round(x4_market, 3), "x4_book": _round(x4_book, 3), "x5": _round(x5, 3)},
    }


def _with_cogs(year: dict[str, Any]) -> dict[str, Any]:
    if year.get("cogs") is None and year.get("revenue") is not None and year.get("gross_profit") is not None:
        return {**year, "cogs": year["revenue"] - year["gross_profit"]}
    return year


def beneish(t: dict[str, Any], t1: dict[str, Any] | None, sector: str | None) -> dict[str, Any]:
    if sector in FINANCIAL_SECTORS:
        return {"applicable": False, "note": "The model excludes financial companies."}
    t, t1 = _with_cogs(t), _with_cogs(t1 or {})
    needed_both = ("receivables", "revenue", "cogs", "current_assets", "net_ppe", "total_assets", "depreciation",
                   "sga", "current_liabilities")
    needed_current = ("net_income_cont", "ocf")  # TATA folosește doar anul curent
    missing = sorted({k for k in needed_both for year in (t, t1) if year.get(k) is None}
                     | {k for k in needed_current if t.get(k) is None})
    if missing:
        return {"applicable": True, "m": None, "missing": missing}

    def sec(year: dict) -> float:
        return year.get("securities") or 0.0

    def ltd(year: dict) -> float:
        return year.get("long_term_debt") or 0.0

    try:
        dsri = (t["receivables"] / t["revenue"]) / (t1["receivables"] / t1["revenue"])
        gmi = ((t1["revenue"] - t1["cogs"]) / t1["revenue"]) / ((t["revenue"] - t["cogs"]) / t["revenue"])
        aqi = ((1 - (t["current_assets"] + t["net_ppe"] + sec(t)) / t["total_assets"])
               / (1 - (t1["current_assets"] + t1["net_ppe"] + sec(t1)) / t1["total_assets"]))
        sgi = t["revenue"] / t1["revenue"]
        depi = ((t1["depreciation"] / (t1["net_ppe"] + t1["depreciation"]))
                / (t["depreciation"] / (t["net_ppe"] + t["depreciation"])))
        sgai = (t["sga"] / t["revenue"]) / (t1["sga"] / t1["revenue"])
        lvgi = (((t["current_liabilities"] + ltd(t)) / t["total_assets"])
                / ((t1["current_liabilities"] + ltd(t1)) / t1["total_assets"]))
        tata = (t["net_income_cont"] - t["ocf"]) / t["total_assets"]
    except ZeroDivisionError:
        return {"applicable": True, "m": None, "missing": ["division by zero"]}
    m = (-4.84 + 0.920 * dsri + 0.528 * gmi + 0.404 * aqi + 0.892 * sgi + 0.115 * depi
         - 0.172 * sgai + 4.679 * tata - 0.327 * lvgi)
    return {
        "applicable": True,
        "m": round(m, 2),
        "flag": m > -1.78,
        "high_growth": sgi > 1.25,  # creșterea rapidă ridică scorul fără să indice manipulare
        "indices": {"DSRI": round(dsri, 3), "GMI": round(gmi, 3), "AQI": round(aqi, 3), "SGI": round(sgi, 3),
                    "DEPI": round(depi, 3), "SGAI": round(sgai, 3), "LVGI": round(lvgi, 3), "TATA": round(tata, 4)},
    }


# ── Asamblare ────────────────────────────────────────────────────────────────
