"""Deținătorii instituționali și fondurile (Yahoo Finance, din raportările 13F și N-PORT).

- „Date Reported" = sfârșitul trimestrului raportat. Formularele 13F se depun la cel mult 45 de zile după
  trimestru, deci datele au o întârziere de 1,5–4,5 luni; deținători diferiți pot fi la trimestre diferite.
- „pctChange" = schimbarea numărului de acțiuni față de raportarea anterioară a aceluiași deținător.
- Valoarea e calculată de Yahoo la prețul curent, nu la data raportării.
- Fondurile indexate (Vanguard, iShares, SPDR) cumpără mecanic, după ponderea din indice; schimbările
  fondurilor active spun mai mult.
"""

from __future__ import annotations

import math
from typing import Any

STABLE_BAND_PCT = 1.0  # schimbările sub ±1% sunt considerate „stabil"


def _num(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(result) or math.isinf(result) else result


def _pct(value: Any) -> float | None:
    number = _num(value)
    return round(number * 100, 2) if number is not None else None


def parse_breakdown(frame: Any) -> dict[str, float | None]:
    """yfinance `major_holders`: ponderea insiderilor / instituțiilor și numărul de instituții."""
    if frame is None or getattr(frame, "empty", True):
        return {}
    column = "Value" if "Value" in frame.columns else frame.columns[0]
    values = {str(key): _num(raw) for key, raw in frame[column].items()}
    count = values.get("institutionsCount")
    return {
        "insiders_pct": _pct(values.get("insidersPercentHeld")),
        "institutions_pct": _pct(values.get("institutionsPercentHeld")),
        "institutions_float_pct": _pct(values.get("institutionsFloatPercentHeld")),
        "institutions_count": int(count) if count is not None else None,
    }


def parse_holders(frame: Any, limit: int = 10) -> list[dict[str, Any]]:
    """yfinance `institutional_holders` / `mutualfund_holders` → cei mai mari deținători."""
    if frame is None or getattr(frame, "empty", True):
        return []
    rows = []
    for _, record in frame.head(limit).iterrows():
        shares, change = _num(record.get("Shares")), _num(record.get("pctChange"))
        previous = shares / (1 + change) if shares is not None and change is not None and change > -1 else None
        reported = record.get("Date Reported")
        trend = None
        if change is not None:
            band = STABLE_BAND_PCT / 100
            trend = "up" if change > band else "down" if change < -band else "flat"
        rows.append({
            "holder": str(record.get("Holder") or "—").strip(),
            "date_reported": reported.date().isoformat() if hasattr(reported, "date") else (str(reported)[:10] or None),
            "pct_held": _pct(record.get("pctHeld")),
            "shares": shares,
            "value": _num(record.get("Value")),
            "pct_change": _pct(change),
            "shares_change": round(shares - previous) if previous is not None else None,
            "trend": trend,
        })
    return rows


def summarize_holders(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Concentrarea și direcția: câți dintre cei mai mari deținători au cumpărat / vândut."""
    if not rows:
        return {}
    changed = [r for r in rows if r["shares_change"] is not None and r["shares"] is not None]
    net = sum(r["shares_change"] for r in changed)
    previous_total = sum(r["shares"] - r["shares_change"] for r in changed)
    return {
        "count": len(rows),
        "top_pct": round(sum(r["pct_held"] or 0 for r in rows), 2),
        "increased": sum(1 for r in rows if r["trend"] == "up"),
        "decreased": sum(1 for r in rows if r["trend"] == "down"),
        "stable": sum(1 for r in rows if r["trend"] == "flat"),
        "net_shares_change": net if changed else None,
        "net_change_pct": round(net / previous_total * 100, 2) if previous_total else None,
        "report_dates": sorted({r["date_reported"] for r in rows if r["date_reported"]}),
    }


def build_holders_view(major: Any, institutional: Any, funds: Any) -> dict[str, Any]:
    breakdown = parse_breakdown(major)
    institutions = parse_holders(institutional)
    fund_rows = parse_holders(funds)
    if not institutions and not fund_rows and not any(v is not None for v in breakdown.values()):
        return {}
    return {
        "breakdown": breakdown,
        "institutions": institutions,
        "institutions_summary": summarize_holders(institutions),
        "funds": fund_rows,
        "funds_summary": summarize_holders(fund_rows),
    }
