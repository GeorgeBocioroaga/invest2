"""Checks the previous report's "what to watch" list against the new verified data (ANL-16), without AI.

An item is free text written by the model: an indicator ("Gross margin (GAAP)", "EPS Q4 FY26", "Net Debt to EBITDA"),
a threshold ("below 70%", "≥ 3,84 USD", "Positive", "negative revisions") and a time ("next quarterly report"), in
English or Romanian. The app recognises the indicators it has a verified value for, reads the threshold, and says:
- "met"         the new value is on the side the threshold describes ("below 70%" and it is 68%);
- "not_met"     it is not (the model writes thresholds both as risks and as targets, so the words stay neutral);
- "pending"     the quarter it names is not reported yet;
- "unknown"     an indicator the verified data does not hold (segment revenue, market share, a CEO, guidance…),
                or a threshold it cannot read.
Deliberately narrow: a wrong "met" is worse than an honest "unknown".
"""

from __future__ import annotations

import re
from typing import Any, Callable

_QUARTER_RE = re.compile(r"\bQ([1-4])\s*FY\s*'?(\d{2,4})\b", re.IGNORECASE)
_NUMBER_RE = re.compile(r"(-?\d+(?:[.,]\d+)?)\s*(%|x\b|×|mld\.?|miliarde?|billion|bn\b|mil\.?|milioane|million|mn\b)?",
                        re.IGNORECASE)
_BELOW = re.compile(r"\b(below|under|less than|sub|sc[aă]dere|decrease|drop|falls?)\b|<|≤", re.IGNORECASE)
_ABOVE = re.compile(r"\b(above|over|more than|exceeds?|peste|cre[sș]tere|increase|rise)\b|>|≥", re.IGNORECASE)


def _norm(text: str) -> str:
    return (text or "").lower().replace("ț", "t").replace("ș", "s").replace("ă", "a").replace("â", "a").replace("î", "i")


def _number(text: str) -> tuple[float, str] | None:
    """The first number of a threshold with its unit: (value, unit) — unit "%", "x", "usd" (scaled) or ""."""
    for match in _NUMBER_RE.finditer(text or ""):
        raw, unit = match.group(1), (match.group(2) or "").lower()
        if re.fullmatch(r"20\d\d", raw) or re.search(r"FY\s*$", text[:match.start()], re.IGNORECASE):
            continue  # a year or a fiscal-year label, not a threshold
        value = float(raw.replace(",", "."))
        if unit in ("mld.", "mld", "miliard", "miliarde", "billion", "bn"):
            return value * 1e9, "usd"
        if unit in ("mil.", "mil", "milioane", "million", "mn"):
            return value * 1e6, "usd"
        if unit == "%":
            return value, "%"
        if unit in ("x", "×"):
            return value, "x"
        return value, ""
    return None


def _quarter(history: list[dict[str, Any]], text: str) -> tuple[dict[str, Any] | None, bool]:
    """(the quarter row the indicator names, or the latest; True when it names a quarter not reported yet)."""
    match = _QUARTER_RE.search(text)
    if not match:
        return (history[-1] if history else None), False
    want_q, year = match.group(1), int(match.group(2)) % 100
    for row in history:
        got = _QUARTER_RE.search(str(row.get("quarter") or ""))
        if got and got.group(1) == want_q and int(got.group(2)) % 100 == year:
            return row, False
    return None, True


def _metric(indicator: str, verified: dict[str, Any]) -> tuple[float | None, str, bool] | None:
    """(the verified value, its unit, pending) for an indicator the app knows; None when it does not know it."""
    text = _norm(indicator)
    health = verified.get("profitability_and_health") or {}
    history = [q for q in verified.get("quarterly_history") or [] if isinstance(q, dict)]
    if "non-gaap" in text or "non gaap" in text or "segment" in text or "data center" in text or " ai " in f" {text} ":
        return None  # not in the verified data (adjusted figures, segments)
    if "gross margin" in text or "marja bruta" in text:
        if _QUARTER_RE.search(indicator):
            row, pending = _quarter(history, indicator)
            return (row or {}).get("gross_margin_gaap_pct"), "%", pending
        value = health.get("gross_margin_ttm_pct")
        if value is None and history:
            value = history[-1].get("gross_margin_gaap_pct")
        return value, "%", False
    if "operating margin" in text or "marja operationala" in text:
        return health.get("operating_margin_ttm_pct"), "%", False
    if "net debt to ebitda" in text or "datoria neta pe ebitda" in text or "net debt/ebitda" in text:
        return health.get("net_debt_to_ebitda"), "x", False
    if "current ratio" in text:
        return health.get("current_ratio"), "x", False
    if "net debt" in text or "datoria neta" in text:
        cash, debt = health.get("cash_usd"), health.get("total_debt_usd")
        return (debt - cash if cash is not None and debt is not None else None), "usd", False
    if "operating cash flow" in text or "cashflow operational" in text or "flux de numerar operational" in text:
        return health.get("operating_cashflow_ttm_usd"), "usd", False
    if ("eps" in text and _QUARTER_RE.search(indicator)
            and not any(w in text for w in ("estimate", "estimar", "revizi", "revision", "consens"))):
        row, pending = _quarter(history, indicator)
        return (row or {}).get("eps_actual_usd"), "usd_share", pending
    if ("venituri" in text or "revenue" in text) and _QUARTER_RE.search(indicator) and \
            not any(w in text for w in ("guidance", "ghidaj", "consens", "growth", "crestere")):
        row, pending = _quarter(history, indicator)
        return (row or {}).get("revenue_usd"), "usd", pending
    if "insider" in text and ("sell" in text or "vanzar" in text):
        insiders = verified.get("insiders") or {}
        return (insiders.get("last_90_days") or {}).get("discretionary_sell_value_usd"), "usd", False
    return None


def _revisions(indicator: str, threshold: str, verified: dict[str, Any]) -> dict[str, Any] | None:
    """EPS estimate revisions: "negative revisions" / "revizii în jos" → the 30-day change of the consensus."""
    text, rule = _norm(indicator), _norm(threshold)
    if not ("revizi" in text or "revision" in text):
        return None
    period = re.search(r"\bFY\s*'?(\d{2})\b", indicator, re.IGNORECASE)
    rows = verified.get("eps_estimate_revisions") or {}
    key = next((k for k in rows if period and k.replace(" ", "").upper().endswith(f"FY{period.group(1)}")), None)
    row = rows.get(key) if key else None
    if not row or row.get("current") is None or row.get("days_ago_30") in (None, 0):
        return {"status": "unknown"}
    found = _number(threshold)
    if found and found[1] in ("", "usd") and (_BELOW.search(threshold) or _ABOVE.search(threshold)):
        # "the mean FY28 EPS falls below 15.00 USD": the consensus itself against the level
        level = found[0]
        met = row["current"] < level if _BELOW.search(threshold) else row["current"] > level
        return {"status": "met" if met else "not_met", "value": row["current"], "unit": "usd_share"}
    change = (row["current"] / row["days_ago_30"] - 1) * 100
    negative_rule = any(w in rule for w in ("negativ", "in jos", "down", "negative", "scadere"))
    positive_rule = any(w in rule for w in ("in sus", "upward", "positive", "continuarea"))
    if negative_rule == positive_rule:
        return {"status": "unknown"}
    met = change < 0 if negative_rule else change > 0
    return {"status": "met" if met else "not_met", "value": round(change, 1), "unit": "%"}


def _condition(threshold: str, unit: str) -> Callable[[float], bool] | None:
    rule = _norm(threshold)
    if rule.strip() in ("positive", "pozitiv", "pozitiva", "> 0", ">0"):
        return lambda v: v > 0
    if rule.strip() in ("negative", "negativ", "negativa"):
        return lambda v: v < 0
    found = _number(threshold)
    if not found:
        return None
    level, level_unit = found
    compatible = level_unit == unit or (level_unit == "" and unit in ("x", "usd_share", "%"))
    if not compatible:
        return None
    below, above = bool(_BELOW.search(threshold)), bool(_ABOVE.search(threshold))
    if below == above:  # neither or both: "34.91 bn (median)" says no direction
        return None
    # the condition as written ("below 70%", "≥ 3.84 USD"): met when the new value is on that side
    return (lambda v: v < level) if below else (lambda v: v > level)


def check_watch(items: list[dict[str, Any]], verified: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Every item with {status, value, unit} added (value = the new verified value, when known)."""
    verified = verified or {}
    checked = []
    for item in items or []:
        indicator, threshold = str(item.get("indicator") or ""), str(item.get("threshold") or "")
        result: dict[str, Any] = {"status": "unknown", "value": None, "unit": None}
        revisions = _revisions(indicator, threshold, verified)
        if revisions is not None:
            result.update(revisions)
        else:
            metric = _metric(indicator, verified)
            if metric is not None:
                value, unit, pending = metric
                condition = _condition(threshold, unit)
                if pending:
                    result.update(status="pending", unit=unit)
                elif value is not None and condition is not None:
                    result.update(status="met" if condition(value) else "not_met", value=value, unit=unit)
        checked.append({**item, **result})
    return checked


def format_value(value: float | None, unit: str | None) -> str:
    if value is None:
        return "—"
    if unit == "%":
        return f"{value:.1f}%"
    if unit == "x":
        return f"{value:.2f}"
    if unit == "usd_share":
        return f"${value:,.2f}"
    if unit == "usd":
        return f"${value / 1e9:,.2f} B" if abs(value) >= 1e9 else f"${value / 1e6:,.0f} M"
    return f"{value:g}"
