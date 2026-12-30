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

v3 (WP-06, ADR-5): the report's "watch" items also carry a structured predicate — {metric_key (from METRIC_KEYS),
operator (<, <=, >, >=), value, unit, period} — evaluated deterministically first; the free-text reading above stays
for older reports and for custom_qualitative.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Callable

_QUARTER_RE = re.compile(r"\bQ([1-4])\s*FY\s*'?(\d{2,4})\b", re.IGNORECASE)
_ANY_QUARTER_RE = re.compile(r"\bQ\s*[1-4]\b|\b[1-4]Q\b|\bT[1-4]\b|\btrimestrul\s+[1-4]\b", re.IGNORECASE)
_FISCAL_YEAR_RE = re.compile(r"FY\s*'?\d{2,4}", re.IGNORECASE)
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


def _metric(indicator: str, verified: dict[str, Any]) -> tuple[str, float | None, str, bool] | None:
    """(the metric read, the verified value, its unit, pending) for an indicator the app knows; None when it does not
    know it."""
    text = _norm(indicator)
    health = verified.get("profitability_and_health") or {}
    history = [q for q in verified.get("quarterly_history") or [] if isinstance(q, dict)]
    if "non-gaap" in text or "non gaap" in text or "segment" in text or "data center" in text or " ai " in f" {text} ":
        return None  # not in the verified data (adjusted figures, segments)
    if "gross margin" in text or "marja bruta" in text:
        if _QUARTER_RE.search(indicator):
            row, pending = _quarter(history, indicator)
            return "gross_margin_quarter", (row or {}).get("gross_margin_gaap_pct"), "%", pending
        value = health.get("gross_margin_ttm_pct")
        if value is None and history:
            return "gross_margin_quarter", history[-1].get("gross_margin_gaap_pct"), "%", False
        return "gross_margin_ttm_pct", value, "%", False
    if "operating margin" in text or "marja operationala" in text:
        return "operating_margin_ttm_pct", health.get("operating_margin_ttm_pct"), "%", False
    if "net debt to ebitda" in text or "datoria neta pe ebitda" in text or "net debt/ebitda" in text:
        return "net_debt_to_ebitda", health.get("net_debt_to_ebitda"), "x", False
    if "current ratio" in text:
        return "current_ratio", health.get("current_ratio"), "x", False
    if "net debt" in text or "datoria neta" in text:
        cash, debt = health.get("cash_usd"), health.get("total_debt_usd")
        return "net_debt_usd", (debt - cash if cash is not None and debt is not None else None), "usd", False
    if "operating cash flow" in text or "cashflow operational" in text or "flux de numerar operational" in text:
        return "operating_cashflow_ttm_usd", health.get("operating_cashflow_ttm_usd"), "usd", False
    if ("eps" in text and _QUARTER_RE.search(indicator)
            and not any(w in text for w in ("estimate", "estimar", "revizi", "revision", "consens"))):
        row, pending = _quarter(history, indicator)
        return "eps_actual_quarter", (row or {}).get("eps_actual_usd"), "usd_share", pending
    if ("venituri" in text or "revenue" in text) and _QUARTER_RE.search(indicator) and \
            not any(w in text for w in ("guidance", "ghidaj", "consens", "growth", "crestere")):
        row, pending = _quarter(history, indicator)
        return "revenue_quarter", (row or {}).get("revenue_usd"), "usd", pending
    if "insider" in text and ("sell" in text or "vanzar" in text):
        window = (verified.get("insiders") or {}).get("last_90_days") or {}
        return "insider_discretionary_sell_90d_usd", window.get("discretionary_sell_value_usd"), "usd", False
    return None


def _change_pct(now: float, before: float) -> float:
    """The change in percent; a smaller loss (−1.00 → −0.50) is a rise, +50%."""
    return (now / before - 1) * (100 if before > 0 else -100)


def _named_quarter(rows: dict[str, Any], text: str) -> tuple[bool, str | None]:
    """(whether the text names a quarter, the row of the estimate table for it). None when the table does not have that
    quarter, or when it is written another way ("FY27 Q1", "T1 FY27")."""
    quarter = _QUARTER_RE.search(text)
    if not quarter:
        return bool(_ANY_QUARTER_RE.search(text)), None
    wanted = (quarter.group(1), int(quarter.group(2)) % 100)
    named = ((key, _QUARTER_RE.fullmatch(str(key).strip())) for key in rows)
    return True, next((key for key, got in named if got and (got.group(1), int(got.group(2)) % 100) == wanted), None)


def _estimate_period(indicator: str, rows: dict[str, Any]) -> str | None:
    """The row of the estimate table the indicator names: a quarter ("Q1 FY27") or a fiscal year ("FY27"), never one for
    the other."""
    is_quarter, key = _named_quarter(rows, indicator)
    if is_quarter:
        return key
    year = re.search(r"\bFY\s*'?(\d{2})\b", indicator, re.IGNORECASE)
    return next((key for key in fiscal_years(rows)
                 if year and key.replace(" ", "").upper().endswith(f"FY{year.group(1)}")), None)


def _revisions(indicator: str, threshold: str, verified: dict[str, Any]) -> dict[str, Any] | None:
    """EPS estimate revisions: "negative revisions" / "revizii în jos" → the 30-day change of the consensus."""
    text, rule = _norm(indicator), _norm(threshold)
    if not ("revizi" in text or "revision" in text):
        return None
    rows = verified.get("eps_estimate_revisions") or {}
    key = _estimate_period(indicator, rows)
    row = rows.get(key) if key else None
    read = {"matched_metric": "eps_rev_30d_pct", "matched_period": key}
    if not row or row.get("current") is None or row.get("days_ago_30") in (None, 0):
        return {**read, "status": "unknown"}
    found = _number(threshold)
    if found and found[1] in ("", "usd") and (_BELOW.search(threshold) or _ABOVE.search(threshold)):
        # "the mean FY28 EPS falls below 15.00 USD": the consensus itself against the level
        level = found[0]
        met = row["current"] < level if _BELOW.search(threshold) else row["current"] > level
        return {**read, "status": "met" if met else "not_met", "value": row["current"], "unit": "usd_share"}
    change = _change_pct(row["current"], row["days_ago_30"])
    negative_rule = any(w in rule for w in ("negativ", "in jos", "down", "negative", "scadere"))
    positive_rule = any(w in rule for w in ("in sus", "upward", "positive", "continuarea"))
    if negative_rule == positive_rule:
        return {**read, "status": "unknown"}
    met = change < 0 if negative_rule else change > 0
    return {**read, "status": "met" if met else "not_met", "value": round(change, 1), "unit": "%"}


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


# ── Structured predicates (v3) ──────────────────────────────────────────────

METRIC_KEYS = ("price_usd", "pe_forward", "ev_ebitda", "gross_margin_ttm_pct", "operating_margin_ttm_pct",
               "fcf_margin_pct", "revenue_growth_yoy_pct", "net_debt_to_ebitda", "current_ratio", "eps_rev_30d_pct",
               "eps_consensus_0y", "eps_consensus_1y", "eps_actual_quarter", "revenue_quarter", "gross_margin_quarter",
               "capex_to_depreciation_ttm", "buyback_offset_pct", "insider_discretionary_sell_90d_usd", "piotroski_f",
               "custom_qualitative")
OPERATORS = {"<": lambda v, t: v < t, "<=": lambda v, t: v <= t, ">": lambda v, t: v > t,
             ">=": lambda v, t: v >= t}
_UNITS = {"price_usd": "usd_share", "pe_forward": "x", "ev_ebitda": "x", "net_debt_to_ebitda": "x", "current_ratio": "x",
          "eps_consensus_0y": "usd_share", "eps_consensus_1y": "usd_share", "eps_actual_quarter": "usd_share",
          "revenue_quarter": "usd", "capex_to_depreciation_ttm": "x", "insider_discretionary_sell_90d_usd": "usd",
          "piotroski_f": ""}


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def fiscal_years(rows: dict[str, Any]) -> list[str]:
    return [k for k in rows if _FISCAL_YEAR_RE.fullmatch(str(k).strip())]


def _period_key(rows: dict[str, Any], period: str, offset: int) -> str | None:
    """The row name of `period` (FY27, Q2 FY27) when given, else the fiscal year `offset` (0 = current, 1 = next). A
    fiscal year or a quarter that is not in the table has none: another period must not answer for it."""
    if period and period in rows:
        return period
    is_quarter, key = _named_quarter(rows, period or "")
    if is_quarter or _FISCAL_YEAR_RE.fullmatch(period or ""):
        return key
    years = fiscal_years(rows)
    return years[offset] if len(years) > offset else None


def _period_row(rows: dict[str, Any], period: str, offset: int) -> dict[str, Any] | None:
    key = _period_key(rows, period, offset)
    return rows[key] if key is not None else None


def metric_value(key: str, verified: dict[str, Any], period: str = "latest") -> tuple[float | None, str, bool]:
    """(the verified value of a metric_key, its unit, pending: the quarter named is not reported yet)."""
    valuation = verified.get("valuation_and_price") or {}
    health = verified.get("profitability_and_health") or {}
    history = [q for q in verified.get("quarterly_history") or [] if isinstance(q, dict)]
    unit = _UNITS.get(key, "%")
    quarterly = {"eps_actual_quarter": "eps_actual_usd", "revenue_quarter": "revenue_usd",
                 "gross_margin_quarter": "gross_margin_gaap_pct"}
    if key in quarterly:
        if period and period != "latest" and _QUARTER_RE.search(period):
            row, pending = _quarter(history, period)
        else:
            row, pending = (history[-1] if history else None), False
        return _num((row or {}).get(quarterly[key])), unit, pending
    if key in ("price_usd", "pe_forward", "ev_ebitda"):
        return _num(valuation.get(key)), unit, False
    if key in ("gross_margin_ttm_pct", "operating_margin_ttm_pct", "revenue_growth_yoy_pct", "net_debt_to_ebitda",
               "current_ratio"):
        return _num(health.get(key)), unit, False
    if key == "fcf_margin_pct":
        fcf, revenue = _num(health.get("free_cashflow_ttm_usd")), _num(health.get("revenue_ttm_usd"))
        return (fcf / revenue * 100 if fcf is not None and revenue else None), unit, False
    if key == "eps_rev_30d_pct":
        row = _period_row(verified.get("eps_estimate_revisions") or {}, period, 0) or {}
        now, before = _num(row.get("current")), _num(row.get("days_ago_30"))
        return (_change_pct(now, before) if now is not None and before else None), unit, False
    if key in ("eps_consensus_0y", "eps_consensus_1y"):
        rows = (verified.get("consensus_estimates") or {}).get("eps_usd") or {}
        row = _period_row(rows, period, 0 if key.endswith("0y") else 1) or {}
        return _num(row.get("mean")), unit, False
    if key == "capex_to_depreciation_ttm":
        return _num(((verified.get("capex_depreciation") or {}).get("ttm") or {}).get("capex_to_depreciation")), unit, False
    if key == "buyback_offset_pct":
        return _num(((verified.get("owner_earnings") or {}).get("total") or {}).get("buyback_offset_pct")), unit, False
    if key == "insider_discretionary_sell_90d_usd":
        window = (verified.get("insiders") or {}).get("last_90_days") or {}
        return _num(window.get("discretionary_sell_value_usd")), unit, False
    if key == "piotroski_f":
        return _num((verified.get("financial_health") or {}).get("piotroski_f_score")), unit, False
    return None, unit, False


def _period_read(key: str, verified: dict[str, Any], period: str) -> str | None:
    """The period of the number metric_value() read; None for the latest figure, or when the estimate table does not have
    the period. An EPS revision always has one: the first fiscal year of the table when the period names none."""
    if key == "eps_rev_30d_pct":
        return _period_key(verified.get("eps_estimate_revisions") or {}, period, 0)
    if period == "latest":
        return None
    if key in ("eps_consensus_0y", "eps_consensus_1y"):
        rows = (verified.get("consensus_estimates") or {}).get("eps_usd") or {}
        return _period_key(rows, period, 0 if key.endswith("0y") else 1)
    return period


def metric_unit(key: str) -> str:
    return _UNITS.get(key, "%")


def named_period(period: str) -> str | None:
    """"Q3FY26" / "FY27" when the text names one quarter or fiscal year; None for "latest", "next report"…"""
    match = re.search(r"\b(?:Q([1-4])\s*)?FY\s*'?(?:20)?(\d{2})\b", period or "", re.IGNORECASE)
    return f"{f'Q{match.group(1)}' if match.group(1) else ''}FY{match.group(2)}" if match else None


def rule_signature(item: dict[str, Any]) -> str:
    """Names the condition itself, whatever the words around it: the same metric, operator and threshold give the same
    signature in two reports; an item without a predicate is named by its text."""
    predicate = item.get("predicate") if isinstance(item.get("predicate"), dict) else {}
    key, operator, level = predicate.get("metric_key"), predicate.get("operator"), _num(predicate.get("value"))
    if key in METRIC_KEYS and key != "custom_qualitative" and operator in OPERATORS and level is not None:
        text = f"{key}|{operator}|{level!r}"
    else:
        text = f"{_norm(str(item.get('indicator') or '')).strip()}|{_norm(str(item.get('threshold') or '')).strip()}"
    return hashlib.sha1(text.encode("utf-8"), usedforsecurity=False).hexdigest()[:12]


def check_predicate(predicate: Any, verified: dict[str, Any]) -> dict[str, Any] | None:
    """The deterministic check of a structured predicate; None when there is none to check (no predicate,
    custom_qualitative, an unknown key or operator, no numeric threshold): then the text is read instead."""
    if not isinstance(predicate, dict):
        return None
    key, operator, level = predicate.get("metric_key"), predicate.get("operator"), _num(predicate.get("value"))
    if key not in METRIC_KEYS or key == "custom_qualitative" or operator not in OPERATORS or level is None:
        return None
    period = str(predicate.get("period") or "latest")
    value, unit, pending = metric_value(key, verified, period)
    read = {"value": None, "unit": unit, "checked_by": "predicate", "matched_metric": key,
            "matched_period": _period_read(key, verified, period)}
    if pending:
        return {**read, "status": "pending"}
    if value is None:
        return {**read, "status": "unknown"}
    return {**read, "status": "met" if OPERATORS[operator](value, level) else "not_met", "value": value}


def check_watch(items: list[dict[str, Any]], verified: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Every item with {status, value, unit} added (value = the new verified value, when known): the structured
    predicate when the item has one, else the reading of its text. matched_metric and matched_period name the number
    that was read, so its age can be checked."""
    verified = verified or {}
    checked = []
    for item in items or []:
        structured = check_predicate(item.get("predicate"), verified)
        if structured is not None:
            checked.append({**item, **structured})
            continue
        indicator, threshold = str(item.get("indicator") or ""), str(item.get("threshold") or "")
        result: dict[str, Any] = {"status": "unknown", "value": None, "unit": None}
        revisions = _revisions(indicator, threshold, verified)
        if revisions is not None:
            result.update(revisions)
        else:
            metric = _metric(indicator, verified)
            if metric is not None:
                key, value, unit, pending = metric
                result.update(matched_metric=key, matched_period=named_period(indicator))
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
