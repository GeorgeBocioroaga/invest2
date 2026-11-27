"""The code calculates, the model writes (ANL-18).

The derived figures a report needs (growth rates, the upside to the analyst targets, the distance from the 52-week
range, margins, consensus growth, estimate revisions, the comparison with the peer median, net cash, net insider
trading) are computed here from the verified data and get an id: F1, F2, … The prompt lists them (section 1c) and
asks the model to write the id in braces, e.g. "{F3}", instead of the number; after generation, `substitute`
replaces every id with the exact value, formatted for the report language. A model that writes the number itself
is still checked by the verifier as before, so the ids only add accuracy, never break a report.

Computed from the verified-data block with English keys (build_verified_data), deterministically: the prompt and the
substitution compute the same list, so the ids always match.

Fact Registry v2 (WP-05): up to 120 facts (was 45: the last groups were cut when a company had full estimates), each
with a category, a unit and whether its sign is part of it; the newer calculations (CAGRs, scores, reverse DCF,
Burry's capex scenario, owner earnings) live in facts_extra.py; the prompt lists them grouped by category.
"""

from __future__ import annotations

import re
from typing import Any

from app.services.analysis import facts_extra  # noqa: E402

MAX_FACTS = 120
CATEGORIES = (("valuation", "Valuation & targets"), ("growth", "Growth & CAGRs"),
              ("estimates", "Estimates & revisions"), ("balance", "Balance sheet & quality"),
              ("signals", "Valuation signals & Burry checks"), ("peers", "Peers & insiders"))
_DIGITS = {"%": 1, "pp": 1, "x": 2, "num": 2, "usd_share": 2, "years": 1, "score": 0, "usd": 0}
_FACT_RE = re.compile(r"\{\{?\s*(F\d{1,3})\s*\}?\}|\[\s*(F\d{1,3})\s*\]")
_QUARTER_RE = re.compile(r"Q([1-4])\s*FY\s*(\d{2,4})", re.IGNORECASE)
UNKNOWN = "[?]"
METRIC_NAMES = {
    "pe_forward": "Forward P/E", "pe_trailing": "Trailing P/E", "peg": "PEG", "ev_ebitda": "EV/EBITDA",
    "revenue_growth_yoy_pct": "Revenue growth (YoY)", "earnings_growth_yoy_pct": "Earnings growth (YoY)",
    "eps_growth_forward_vs_trailing_pct": "Forward vs. trailing EPS growth", "gross_margin_ttm_pct": "Gross margin",
    "operating_margin_ttm_pct": "Operating margin", "net_margin_ttm_pct": "Net margin", "roe_pct": "ROE",
}


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _change(new: Any, old: Any) -> float | None:
    new, old = _num(new), _num(old)
    if new is None or old is None or old == 0:
        return None
    return (new / old - 1) * 100 if old > 0 else None  # a change from a negative base has no clear meaning


class _Facts:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []
        self.category = "valuation"

    def add(self, label: str, value: float | None, unit: str, basis: str = "", signed: bool = True) -> None:
        """`signed`: a change, written with + / - (a share such as a margin is written without a plus). Units: "%",
        "pp" (percentage points), "usd", "usd_share", "x" (a multiple), "years", "score", "num" (a plain number)."""
        if value is None or len(self.items) >= MAX_FACTS:
            return
        digits = 2 if unit in ("%", "pp") and abs(value) < 1 else _DIGITS[unit]  # 0.25%, not 0.2%
        self.items.append({"id": f"F{len(self.items) + 1}", "label": label, "value": round(value, digits),
                           "unit": unit, "category": self.category, "basis": basis,
                           "signed": signed and unit in ("%", "pp")})


def _usd(value: float | None) -> str:
    if value is None:
        return "-"
    return f"${value:,.2f}" if abs(value) < 1e4 else f"${value / 1e9:,.1f}B" if abs(value) >= 1e9 else \
        f"${value / 1e6:,.0f}M"


def _year_ago_quarter(history: list[dict[str, Any]], latest: dict[str, Any]) -> dict[str, Any] | None:
    """The same fiscal quarter one year earlier (Q3 FY26 → Q3 FY25), if it is in the history."""
    match = _QUARTER_RE.search(str(latest.get("quarter") or ""))
    if not match:
        return None
    quarter, year = match.group(1), int(match.group(2))
    for item in history:
        other = _QUARTER_RE.search(str(item.get("quarter") or ""))
        if other and other.group(1) == quarter and int(other.group(2)) == year - 1:
            return item
    return None


def build_facts(verified: dict[str, Any] | None) -> list[dict[str, Any]]:
    """[{id, label, value, unit, basis}] — unit is "%" (a change or a share), "pp" (percentage points), "usd" or "x"."""
    if not verified:
        return []
    facts = _Facts()
    valuation = verified.get("valuation_and_price") or {}
    health = verified.get("profitability_and_health") or {}
    targets = verified.get("analyst_targets") or {}
    price = _num(valuation.get("price_usd"))

    # the share price against the analyst targets and the 52-week range
    for key, name in (("target_mean_usd", "mean"), ("target_median_usd", "median"), ("target_low_usd", "lowest"),
                      ("target_high_usd", "highest")):
        target = _num(targets.get(key))
        facts.add(f"Upside from the price to the {name} analyst target", _change(target, price), "%",
                  f"{_usd(price)} → {_usd(target)}")
    high, low = _num(valuation.get("high_52w_usd")), _num(valuation.get("low_52w_usd"))
    facts.add("Price vs. the 52-week high", _change(price, high), "%", f"{_usd(price)} vs {_usd(high)}")
    facts.add("Price vs. the 52-week low", _change(price, low), "%", f"{_usd(price)} vs {_usd(low)}")
    facts_extra.add_valuation_extras(facts, verified)

    # the latest reported quarter against the previous one and the same quarter a year earlier
    facts.category = "growth"
    history = [q for q in verified.get("quarterly_history") or [] if isinstance(q, dict)]
    if history:
        latest = history[-1]
        label = latest.get("quarter") or "latest quarter"
        previous = history[-2] if len(history) >= 2 else None
        year_ago = _year_ago_quarter(history, latest)
        if year_ago:
            facts.add(f"Revenue growth {label} vs. {year_ago.get('quarter')} (year over year)",
                      _change(latest.get("revenue_usd"), year_ago.get("revenue_usd")), "%")
            facts.add(f"EPS growth {label} vs. {year_ago.get('quarter')} (year over year)",
                      _change(latest.get("eps_actual_usd"), year_ago.get("eps_actual_usd")), "%")
            facts.add(f"Operating cash flow growth {label} vs. {year_ago.get('quarter')}",
                      _change(latest.get("operating_cashflow_usd"), year_ago.get("operating_cashflow_usd")), "%")
            new_margin, old_margin = _num(latest.get("gross_margin_gaap_pct")), _num(year_ago.get("gross_margin_gaap_pct"))
            if new_margin is not None and old_margin is not None:
                facts.add(f"Gross margin change {label} vs. {year_ago.get('quarter')}", new_margin - old_margin, "pp",
                          f"{old_margin:.1f}% → {new_margin:.1f}%")
        if previous:
            facts.add(f"Revenue growth {label} vs. {previous.get('quarter')} (quarter over quarter)",
                      _change(latest.get("revenue_usd"), previous.get("revenue_usd")), "%")
        surprises = [_num(q.get("eps_surprise_pct")) for q in history[-4:]]
        surprises = [s for s in surprises if s is not None]
        if len(surprises) >= 2:
            beats = sum(1 for s in surprises if s > 0)
            facts.add(f"Average EPS surprise over the last {len(surprises)} quarters", sum(surprises) / len(surprises),
                      "%", f"{beats} of {len(surprises)} beats")
    facts_extra.add_growth_extras(facts, verified)

    # consensus growth (mean vs. the year-earlier value) and the EPS estimate revisions
    facts.category = "estimates"
    estimates = verified.get("consensus_estimates") or {}
    for kind, name in (("eps_usd", "EPS"), ("revenue_usd", "revenue")):
        for period, row in (estimates.get(kind) or {}).items():
            if isinstance(row, dict):
                facts.add(f"Consensus {name} growth {period} vs. a year earlier",
                          _change(row.get("mean"), row.get("year_ago")), "%")
    for period, row in (verified.get("eps_estimate_revisions") or {}).items():
        if not isinstance(row, dict):
            continue
        for key, days in (("days_ago_30", 30), ("days_ago_90", 90)):
            facts.add(f"EPS estimate revision {period}, last {days} days", _change(row.get("current"), row.get(key)),
                      "%", f"{row.get(key)} → {row.get('current')}")

    # cash generation and the balance sheet
    facts.category = "balance"
    revenue, fcf = _num(health.get("revenue_ttm_usd")), _num(health.get("free_cashflow_ttm_usd"))
    if revenue and fcf is not None:
        facts.add("Free cash flow margin (TTM)", fcf / revenue * 100, "%", signed=False)
    market_cap = _num(valuation.get("market_cap_usd"))
    if market_cap and fcf is not None:
        facts.add("Free cash flow yield (FCF TTM / market cap)", fcf / market_cap * 100, "%", signed=False)
    cash, debt = _num(health.get("cash_usd")), _num(health.get("total_debt_usd"))
    if cash is not None and debt is not None:
        facts.add("Net cash (cash minus total debt)" if cash >= debt else "Net debt (total debt minus cash)",
                  abs(cash - debt), "usd")
    facts_extra.add_balance_scores(facts, verified)

    facts.category = "signals"
    facts_extra.add_signals(facts, verified)

    # the comparison with the peer median (already in section 1; the id lets the model cite it exactly)
    facts.category = "peers"
    for metric, row in ((verified.get("valuation_benchmarks") or {}).get("vs_peer_median") or {}).items():
        if isinstance(row, dict):
            name = METRIC_NAMES.get(metric, metric)
            facts.add(f"{name} vs. the peer median (relative difference)", _num(row.get("difference_pct")), "%",
                      f"{row.get('company')} vs {row.get('median')}")

    # insiders: open-market buys minus sales over 12 months
    insiders = (verified.get("insiders") or {}).get("last_12_months") or {}
    buys, sells = _num(insiders.get("buy_value_usd")), _num(insiders.get("sell_value_usd"))
    if buys is not None and sells is not None and (buys or sells):
        facts.add("Insider open-market sales minus buys, 12 months" if sells >= buys else
                  "Insider open-market buys minus sales, 12 months", abs(sells - buys), "usd")
    return facts.items


def format_value(fact: dict[str, Any], lang: str = "en") -> str:
    """The value as the report shows it: +12.3% / +1.2 pp / $59.6 billion (Romanian: +12,3% / 59,6 mld. USD)."""
    value, unit = fact["value"], fact["unit"]
    ro = lang == "ro"

    def number(x: float, digits: int) -> str:
        text = f"{x:,.{digits}f}"
        return text.replace(",", " ").replace(".", ",") if ro else text

    if unit in ("%", "pp"):
        text = number(abs(value), 2 if 0 < abs(value) < 1 else 1)
        sign = "-" if value < 0 else "+" if value > 0 and fact.get("signed", True) else ""
        return f"{sign}{text}%" if unit == "%" else f"{sign}{text} pp"
    if unit == "usd_share":
        return f"{number(value, 2)} USD" if ro else f"${number(value, 2)}"
    if unit == "years":
        return f"{number(value, 1)} {'ani' if ro else 'years'}"
    if unit == "score":
        return number(value, 0)
    if unit == "num":
        return number(value, 2)
    if unit == "usd":
        if abs(value) >= 1e9:
            return f"{number(value / 1e9, 1)} mld. USD" if ro else f"${number(value / 1e9, 1)} billion"
        if abs(value) >= 1e6:
            return f"{number(value / 1e6, 0)} mil. USD" if ro else f"${number(value / 1e6, 0)} million"
        return f"{number(value, 0)} USD" if ro else f"${number(value, 0)}"
    return number(value, 2)


def facts_block(facts: list[dict[str, Any]]) -> str:
    """Section 1c of the prompt, grouped by category: "[Valuation & targets]" then "F3 = +12.3% · Upside from the price
    to the mean analyst target ($180 → $202)"."""
    if not facts:
        return "(none)"
    lines = []
    for key, heading in CATEGORIES:
        group = [f for f in facts if f.get("category", "valuation") == key]
        if not group:
            continue
        lines.append(f"[{heading}]")
        for fact in group:
            basis = f" ({fact['basis']})" if fact.get("basis") else ""
            lines.append(f"{fact['id']} = {format_value(fact)} · {fact['label']}{basis}")
    return "\n".join(lines)


def substitute_text(text: str, by_id: dict[str, dict[str, Any]], lang: str, unknown: list[str]) -> str:
    def replace(match: re.Match) -> str:
        fid = (match.group(1) or match.group(2)).upper()
        fact = by_id.get(fid)
        if fact is None:
            unknown.append(fid)
            return UNKNOWN
        return format_value(fact, lang)

    return _FACT_RE.sub(replace, text)


def substitute(node: Any, facts: list[dict[str, Any]], lang: str = "en",
               unknown: list[str] | None = None) -> Any:
    """Every {F…} id in the report's texts → the formatted value; an id that does not exist → "[?]" (listed in
    `unknown`)."""
    by_id = {f["id"]: f for f in facts}
    unknown = unknown if unknown is not None else []
    if isinstance(node, str):
        return substitute_text(node, by_id, lang, unknown)
    if isinstance(node, list):
        return [substitute(item, facts, lang, unknown) for item in node]
    if isinstance(node, dict):
        return {key: substitute(value, facts, lang, unknown) for key, value in node.items()}
    return node


def fact_known(facts: list[dict[str, Any]] | None) -> list[Any]:
    """The facts as typed, signed values for the verifier v2: a substituted figure is verified by construction."""
    from app.services.analysis.verify import Known

    kinds = {"%": "pct", "pp": "pct", "usd": "usd", "usd_share": "usd", "x": "ratio"}
    known = []
    for fact in facts or []:
        value = fact["value"]
        known.append(Known(value, kinds.get(fact["unit"], "plain")))
        if fact["unit"] == "usd":  # "$59.6" next to "billion" in another word order
            known += [Known(round(value / 1e9, 1), "plain"), Known(round(value / 1e6), "plain")]
    return known


def fact_values(facts: list[dict[str, Any]] | None) -> list[float]:
    """The values for the verifier: a substituted figure is verified by construction."""
    values = []
    for fact in facts or []:
        values.append(fact["value"])
        if fact["unit"] == "usd":
            values.append(round(fact["value"] / 1e9, 1))
            values.append(round(fact["value"] / 1e6))
    return values
