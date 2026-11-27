"""Actual vs. estimate per quarter (EPS, revenue, OCF, gross margin, sector KPI) for the analysis charts.

Pure functions, no network: the series come from yfinance + SEC (assemble_indicators) and the missing estimates are
filled from the Gemini research (merge_research). Every estimate keeps its provenance:
- "consens"  → the analysts' consensus from yfinance (reliable)
- "derivat"  → computed from the annual consensus estimate (an approximation)
- "web"      → found by Gemini on the web, with a source (to be checked)
"""

from __future__ import annotations

import re
from typing import Any

from app.services.analysis.market_data import derive_future_quarters
from app.services.analysis.quarters import FiscalQuarter, quarter_end_date

HISTORY_QUARTERS = 8
# Surprizele reale de marjă sunt de obicei < 1–2 pp; o diferență mai mare indică o bază diferită (GAAP vs. non-GAAP)
MARGIN_MAX_GAP_PP = 3.0
FUTURE_QUARTERS = 4


_LABEL_RE = re.compile(r"[QT]\s*([1-4])\s*(?:FY|AF)?\s*['’]?\s*(\d{2,4})", re.IGNORECASE)
_LABEL_RE_YEAR_FIRST = re.compile(r"(?:FY|AF)?\s*(\d{4})\s*[- ]?\s*[QT]\s*([1-4])", re.IGNORECASE)


def canonical_label(value: Any) -> str | None:
    """'Q3 FY26', 'Q3 FY2026', 'T3 FY26', 'Q3'26', 'FY2026 Q3' → 'Q3 FY26'."""
    text = str(value or "").strip()
    match = _LABEL_RE.search(text)
    if match:
        quarter, year = match.group(1), match.group(2)
    else:
        match = _LABEL_RE_YEAR_FIRST.search(text)
        if not match:
            return None
        year, quarter = match.group(1), match.group(2)
    return f"Q{quarter} FY{int(year) % 100:02d}"


def surprise_pct(actual: float | None, estimate: float | None) -> float | None:
    if actual is None or estimate is None or estimate == 0:
        return None
    return (actual - estimate) / abs(estimate) * 100.0


def normalize_scale(value: Any, reference: float | None) -> float | None:
    """Gemini poate răspunde în miliarde/milioane deși cerem USD; aducem la scara referinței.

    Fără referință acceptăm valoarea ca atare. Cu referință, alegem multiplicatorul care
    aduce raportul cel mai aproape de 1 și respingem valoarea dacă rămâne în afara [0.4, 2.5].
    """
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if reference is None or reference == 0:
        return number
    best = None
    for multiplier in (1.0, 1e3, 1e6, 1e9):
        ratio = abs(number * multiplier / reference)
        if 0.4 <= ratio <= 2.5 and (best is None or abs(ratio - 1) < best[0]):
            best = (abs(ratio - 1), number * multiplier)
    return best[1] if best else None


def _point(fq: FiscalQuarter, fy_end_month: int, future: bool) -> dict[str, Any]:
    return {"q": fq.label, "key": fq.key, "end": quarter_end_date(fq, fy_end_month).isoformat(), "future": future,
            "actual": None, "estimate": None, "estimate_source": None, "source_note": None, "surprise_pct": None}


def _series(quarters: list[FiscalQuarter], future_from: FiscalQuarter, fy_end_month: int) -> list[dict[str, Any]]:
    return [_point(fq, fy_end_month, fq >= future_from) for fq in quarters]


def _set_estimate(point: dict[str, Any], value: float | None, source: str, note: str | None = None) -> None:
    if value is None or point["estimate"] is not None:
        return
    point["estimate"], point["estimate_source"], point["source_note"] = value, source, note


def _finalize(points: list[dict[str, Any]], unit: str) -> None:
    for p in points:
        if p["future"]:
            p["actual"] = None
            p["surprise_pct"] = None
        elif p["surprise_pct"] is None:
            if unit == "pct":
                # la marje surpriza se exprimă în puncte procentuale, nu în % din %
                both = p["actual"] is not None and p["estimate"] is not None
                p["surprise_pct"] = p["actual"] - p["estimate"] if both else None
            else:
                p["surprise_pct"] = surprise_pct(p["actual"], p["estimate"])


def _latest_reference(points: list[dict[str, Any]]) -> float | None:
    actuals = [p["actual"] for p in points if p["actual"] is not None]
    return actuals[-1] if actuals else None


# ── Asamblare indicatori ─────────────────────────────────────────────────────

def statement_currency(market: dict[str, Any]) -> str:
    """The currency of the yfinance statements (financialCurrency; USD when unknown)."""
    return str((market.get("profile") or {}).get("currency") or "USD").upper()


def sec_series_for(market: dict[str, Any], sec: dict[str, Any]) -> dict[str, Any]:
    """The SEC series, only when they are in the currency of the yfinance statements (WP-07): a EUR or TWD series of
    a foreign issuer (ifrs-full) is never merged into dollar figures. An untagged series is a us-gaap dollar one."""
    currency = str(sec.get("currency") or "USD").upper()
    return (sec.get("series") or {}) if currency == statement_currency(market) else {}


def _quarter_window(market: dict[str, Any], sec_series: dict[str, Any]) -> tuple[list[FiscalQuarter], FiscalQuarter]:
    reported = set(market["eps_history"])
    for series in (market["actuals"]["revenue"], sec_series.get("revenue") or {}):
        reported.update(series)
    if not reported:
        raise RuntimeError("No reported quarters exist for this symbol.")
    last = max(reported)
    first_future = last.shift(1)
    quarters = [last.shift(-i) for i in range(HISTORY_QUARTERS - 1, -1, -1)]
    quarters += [first_future.shift(i) for i in range(FUTURE_QUARTERS)]
    return quarters, first_future


def _annual(table: dict[str, dict[str, float | None]], first_future: FiscalQuarter) -> dict[int, float]:
    annual = {}
    if (table.get("0y") or {}).get("avg") is not None:
        annual[first_future.fiscal_year] = table["0y"]["avg"]
    if (table.get("+1y") or {}).get("avg") is not None:
        annual[first_future.fiscal_year + 1] = table["+1y"]["avg"]
    return annual


def _apply_consensus_forward(points_by_key: dict[str, dict], table: dict, first_future: FiscalQuarter,
                             known_actuals: dict[FiscalQuarter, float], targets: list[FiscalQuarter]) -> None:
    known = dict(known_actuals)
    for offset, period in ((0, "0q"), (1, "+1q")):
        fq = first_future.shift(offset)
        avg = (table.get(period) or {}).get("avg")
        if avg is not None and fq.key in points_by_key:
            analysts = (table.get(period) or {}).get("analysts")
            note = f"{int(analysts)} analysts" if analysts else None
            _set_estimate(points_by_key[fq.key], avg, "consens", note)
            known[fq] = avg
    future_targets = [q for q in targets if q >= first_future]
    for fq, value in derive_future_quarters(known, _annual(table, first_future), future_targets).items():
        _set_estimate(points_by_key[fq.key], value, "derivat", "from the annual consensus estimate")


def assemble_indicators(market: dict[str, Any], sec: dict[str, Any]) -> dict[str, Any]:
    fy = market["fy_end_month"]
    sec_series = sec_series_for(market, sec)
    quarters, first_future = _quarter_window(market, sec_series)
    currency = statement_currency(market)

    def actuals_for(metric: str) -> dict[FiscalQuarter, float]:
        merged = dict(market["actuals"].get(metric) or {})
        merged.update(sec_series.get(metric) or {})  # SEC (oficial) are prioritate
        return merged

    # EPS ajustat
    eps = _series(quarters, first_future, fy)
    eps_by_key = {p["key"]: p for p in eps}
    eps_actuals: dict[FiscalQuarter, float] = {}
    for fq, row in market["eps_history"].items():
        point = eps_by_key.get(fq.key)
        if point is None or point["future"]:
            continue
        point["actual"], point["surprise_pct"] = row.get("actual"), row.get("surprise_pct")
        _set_estimate(point, row.get("estimate"), "consens")
        if row.get("actual") is not None:
            eps_actuals[fq] = row["actual"]
    _apply_consensus_forward(eps_by_key, market["eps_estimates"], first_future, eps_actuals, quarters)

    # Venituri
    revenue_actuals = actuals_for("revenue")
    revenue = _series(quarters, first_future, fy)
    rev_by_key = {p["key"]: p for p in revenue}
    for p in revenue:
        if not p["future"]:
            p["actual"] = revenue_actuals.get(FiscalQuarter.from_key(p["key"]))
    _apply_consensus_forward(rev_by_key, market["revenue_estimates"], first_future,
                             {q: v for q, v in revenue_actuals.items() if q < first_future}, quarters)

    # OCF
    ocf_actuals = actuals_for("ocf")
    ocf = _series(quarters, first_future, fy)
    for p in ocf:
        if not p["future"]:
            p["actual"] = ocf_actuals.get(FiscalQuarter.from_key(p["key"]))

    # Marjă brută %
    gross = actuals_for("gross_profit")
    margin = _series(quarters, first_future, fy)
    for p in margin:
        fq = FiscalQuarter.from_key(p["key"])
        if not p["future"] and gross.get(fq) is not None and revenue_actuals.get(fq):
            p["actual"] = gross[fq] / revenue_actuals[fq] * 100.0

    skipped = str(sec.get("currency") or "").upper()
    return {
        "quarters": [q.label for q in quarters],
        "first_future": first_future.label,
        # the currency of every amount below (WP-07); an SEC series in another currency was left out
        "currency": currency,
        "sec_currency_skipped": skipped if sec.get("series") and skipped and skipped != currency else None,
        "charts": {
            "eps": {"title": "Adjusted EPS", "unit": "usd_share", "currency": currency, "points": eps},
            "revenue": {"title": "Revenue", "unit": "usd", "currency": currency, "points": revenue},
            "ocf": {"title": "Operating cash flow (OCF)", "unit": "usd", "currency": currency, "points": ocf},
            "gross_margin": {"title": "Gross margin", "unit": "pct", "points": margin},
        },
    }


def merge_research(indicators: dict[str, Any], research: dict[str, Any]) -> None:
    """Completează estimările lipsă cu valorile găsite de Gemini (doar unde lipsesc și sunt plauzibile)."""
    charts = indicators["charts"]
    by_label = {name: {p["q"]: p for p in chart["points"]} for name, chart in charts.items()}
    fields = {"revenue": "revenue", "ocf": "ocf", "gross_margin": "gross_margin_pct"}

    # Apelul țintit pentru consensul de venituri are prioritate față de cel general
    rows = [
        {"quarter": r.get("quarter"), "revenue": r.get("estimate"), "source": r.get("source")}
        for r in research.get("revenue_consensus") or [] if isinstance(r, dict)
    ] + list(research.get("estimates") or [])

    for row in rows:
        if not isinstance(row, dict):
            continue
        label = canonical_label(row.get("quarter"))
        source = str(row.get("source") or "web")[:80]
        for chart_name, field in fields.items():
            point = by_label[chart_name].get(label)
            if point is None or row.get(field) is None:
                continue
            reference = point["actual"] if point["actual"] is not None else _latest_reference(charts[chart_name]["points"])
            if chart_name == "gross_margin":
                try:
                    value = float(row[field])
                except (TypeError, ValueError):
                    continue
                if not 0 < value < 100 or (reference is not None and abs(value - reference) > MARGIN_MAX_GAP_PP):
                    continue
            else:
                value = normalize_scale(row[field], reference)
            if value is None:
                continue
            # o valoare găsită pe web nu înlocuiește consensul yfinance, dar înlocuiește o derivare
            if point["estimate_source"] == "derivat":
                point["estimate"] = None
            _set_estimate(point, value, "web", source)

    kpi = research.get("sector_kpi")
    if isinstance(kpi, dict) and kpi.get("values"):
        template = {p["q"]: p for p in charts["eps"]["points"]}
        points = []
        for label, base in template.items():
            point = {**base, "actual": None, "estimate": None, "estimate_source": None,
                     "source_note": None, "surprise_pct": None}
            for row in kpi["values"]:
                if isinstance(row, dict) and canonical_label(row.get("quarter")) == label:
                    unit = str(kpi.get("unit") or "USD").lower()
                    point["actual"] = None if point["future"] else _to_float(row.get("actual"))
                    point["estimate"] = _to_float(row.get("estimate"))
                    point["estimate_source"] = "web" if point["estimate"] is not None else None
                    point["source_note"] = str(row.get("source") or "web")[:80]
                    point["unit_raw"] = unit
            points.append(point)
        if any(p["actual"] is not None or p["estimate"] is not None for p in points):
            unit = str(kpi.get("unit") or "USD").lower()
            charts["sector_kpi"] = {
                "title": str(kpi.get("name") or "Sector KPI")[:60],
                "unit": "pct" if "%" in unit or "pct" in unit else ("usd" if "usd" in unit or "$" in unit else "number"),
                "points": points,
                "web_only": True,
            }

    for chart in charts.values():
        _finalize(chart["points"], chart.get("unit", "number"))


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _known_summary(indicators: dict[str, Any]) -> str:
    lines = []
    for name, chart in indicators["charts"].items():
        cells = []
        for p in chart["points"]:
            parts = []
            if p["actual"] is not None:
                parts.append(f"actual={p['actual']:.4g}")
            if p["estimate"] is not None:
                parts.append(f"estimate={p['estimate']:.4g}({p['estimate_source']})")
            if parts:
                cells.append(f"{p['q']}: {', '.join(parts)}")
        if cells:
            lines.append(f"- {chart['title']}: " + "; ".join(cells))
    return "\n".join(lines) or "- (none)"
