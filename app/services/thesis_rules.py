"""The user's own rules of a thesis (WP-09): structured conditions on the metrics of services/analysis/watch.py, such as
"gross margin (TTM) < 70". Checking them when they are written and reading the saved ones; watch.py evaluates them."""

from __future__ import annotations

import json
import logging
import math
import re
from typing import Any

from app.core.i18n import _
from app.db.models import InvestmentThesis
from app.services.analysis import watch

logger = logging.getLogger(__name__)

MAX_INDICATOR = 120
RULE_METRICS = tuple(key for key in watch.METRIC_KEYS if key != "custom_qualitative")
QUARTER_METRICS = ("eps_actual_quarter", "revenue_quarter", "gross_margin_quarter")
YEAR_METRICS = ("eps_rev_30d_pct", "eps_consensus_0y", "eps_consensus_1y")
_QUARTER = re.compile(r"Q([1-4])\s*FY\s*'?(?:20)?(\d{2})", re.IGNORECASE)
_YEAR = re.compile(r"FY\s*'?(?:20)?(\d{2})", re.IGNORECASE)

# English names, translated where they are shown (app/locales/ro/thesis.json)
METRIC_LABELS = {
    "price_usd": "Share price", "pe_forward": "Forward P/E", "ev_ebitda": "EV/EBITDA",
    "gross_margin_ttm_pct": "Gross margin (TTM)", "operating_margin_ttm_pct": "Operating margin (TTM)",
    "fcf_margin_pct": "FCF margin", "revenue_growth_yoy_pct": "Revenue growth (YoY)",
    "net_debt_to_ebitda": "Net debt / EBITDA", "current_ratio": "Current ratio",
    "eps_rev_30d_pct": "EPS consensus change in 30 days", "eps_consensus_0y": "EPS consensus, current year",
    "eps_consensus_1y": "EPS consensus, next year", "eps_actual_quarter": "Reported EPS (quarter)",
    "revenue_quarter": "Revenue (quarter, USD)", "gross_margin_quarter": "Gross margin (quarter)",
    "capex_to_depreciation_ttm": "Capex / depreciation (TTM)", "buyback_offset_pct": "Buybacks that only offset dilution",
    "insider_discretionary_sell_90d_usd": "Insider sales without a plan, 90 days (USD)",
    "piotroski_f": "Piotroski F-score",
}


def finite_number(value: Any, message: str) -> float | None:
    """None for an empty field; a number otherwise. "1,5" is refused: it can mean 1.5 as well as 15."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(message) from None
    if isinstance(value, bool) or not math.isfinite(number):
        raise ValueError(message)
    return number


def _period(metric: str, value: Any) -> str | None:
    """"Q3 FY26" for the quarterly figures, "FY27" for the EPS estimates; the other metrics have only a latest value."""
    text = str(value or "").strip()
    if not text or text.lower() == "latest" or metric not in QUARTER_METRICS + YEAR_METRICS:
        return None
    if metric in QUARTER_METRICS and (match := _QUARTER.fullmatch(text)):
        return f"Q{match.group(1)} FY{match.group(2)}"
    if metric in YEAR_METRICS and (match := _YEAR.fullmatch(text)):
        return f"FY{match.group(1)}"
    raise ValueError(_("The period must look like Q3 FY26 (quarterly figures) or FY27 (EPS estimates)"))


def validate_rule(raw: Any) -> dict[str, Any]:
    """{"metric_key", "operator", "value", "indicator"} plus "period" when the rule names one."""
    if not isinstance(raw, dict) or raw.get("metric_key") not in RULE_METRICS:
        raise ValueError(_("Unknown metric in a rule"))
    if str(raw.get("operator")) not in watch.OPERATORS:
        raise ValueError(_("The operator must be one of: < <= > >="))
    message = _("The threshold of a rule must be a number (use a point for decimals)")
    value = finite_number(raw.get("value"), message)
    if value is None:
        raise ValueError(message)
    metric = raw["metric_key"]
    indicator = str(raw.get("indicator") or "").strip()[:MAX_INDICATOR] or METRIC_LABELS[metric]
    period = _period(metric, raw.get("period"))
    rule = {"metric_key": metric, "operator": raw["operator"], "value": value, "indicator": indicator}
    return {**rule, "period": period} if period else rule


def load_rules(thesis: InvestmentThesis | None) -> list[dict[str, Any]]:
    """The saved rules that are still valid; a damaged one is left out and logged, the others work."""
    if thesis is None or not thesis.custom_rules_json:
        return []
    try:
        saved = json.loads(thesis.custom_rules_json)
    except ValueError:
        saved = None
    if not isinstance(saved, list):
        logger.warning("thesis_rules_unreadable", extra={"symbol": thesis.symbol})
        return []
    rules = []
    for raw in saved:
        try:
            rules.append(validate_rule(raw))
        except ValueError as exc:
            logger.warning("thesis_rule_ignored", extra={"symbol": thesis.symbol, "error": str(exc)})
    return rules


def rule_id(rule: dict[str, Any]) -> str:
    """The same condition for another period is another rule."""
    return f"{watch.rule_signature({'predicate': rule})}:{(rule.get('period') or 'latest').replace(' ', '')}"
