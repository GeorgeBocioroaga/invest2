"""The dashboard's selected company (the console's detail panel): its row in the ranking, the score and the weights
behind it, the ApeWisdom attention, the analysts, and the latest report with every figure marked as the verifier
sees it. Database only (no network): the price chart is fetched by the page after it is shown (/api/prices)."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Ticker
from app.services.analysis import runs
from app.services.analysis.schema import AXES
from app.services.analysis.store import latest_analysis, load_payload, previous_report
from app.services.reddit_attention import attention_signal
from app.web.analysis_views import local_time, report_view
from app.web.queries import latest_score, parse_explanation


def _report(db: Session, symbol: str) -> dict[str, Any] | None:
    """The newest report of the company (or, when the newest analysis has none, the previous one), marked."""
    row = latest_analysis(db, symbol)
    if row is None:
        return None
    payload = load_payload(row) or {}
    created, older = row.created_at, False
    if not payload.get("report"):
        found = previous_report(db, row)
        if not found:
            return {"view": None, "created_at": row.created_at, "when": local_time(row.created_at),
                    "error": payload.get("report_error")}
        earlier, payload = found
        created, older = earlier.created_at, True
    view = report_view(payload)
    if view is None:
        return None
    check = view["check"]
    return {
        "view": view,
        "verdict": [(axis, view["verdict"][axis]) for axis in AXES if axis in view["verdict"]],
        "check": check,
        "check_total": sum(check.values()),
        "created_at": created,
        "when": local_time(created),
        "older": older,
        "provider": payload.get("report_provider"),
        "model": payload.get("report_model"),
        "lang": payload.get("report_lang"),
    }


def weight_percents(weights: dict[str, Any]) -> dict[str, int]:
    """Each factor's share of the score in percent: the weights count relative to their sum (_effective_weights), so
    saved ones that do not add up to 1 are shown as they work, not as they were typed."""
    values = {k: max(0.0, float(v)) for k, v in weights.items() if isinstance(v, (int, float))}
    total = sum(values.values())
    return {k: round(v / total * 100) if total > 0 else 0 for k, v in values.items()}


def detail_context(db: Session, symbol: str, row: dict[str, Any] | None, position: int | None) -> dict[str, Any]:
    ticker = db.get(Ticker, symbol)
    expl = parse_explanation(latest_score(db, symbol))
    weights = expl.get("weights") or {}
    run = runs.active_run(db, symbol)
    return {
        "symbol": symbol,
        "name": (row or {}).get("company_name") or (ticker.company_name if ticker else None) or symbol,
        # a company outside the ranking (only an analysis, or typed in the URL): every ranking field reads as None
        "row": row or defaultdict(lambda: None),
        "position": position,
        "expl": expl,
        "weights": weight_percents(weights),
        "ape": attention_signal(db, symbol),
        "report": _report(db, symbol),
        "run": runs.run_view(db, run) if run else None,
        "in_watchlist": bool((row or {}).get("in_watchlist")),
    }
