"""Acțiunile analiștilor: price target-uri și schimbări de rating, cu data, firma și modificarea.

Sursa: yfinance `upgrades_downgrades` (istoricul complet de la Yahoo: GradeDate, Firm, ToGrade,
FromGrade, Action, priceTargetAction, currentPriceTarget, priorPriceTarget), `recommendations`
(tendința pe 4 luni) și `analyst_price_targets` (consensul curent).
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from statistics import mean, median
from typing import Any

# Etichetele se salvează în analiză în engleză și se traduc la afișare (app/locales/ro/analysis_labels.json)
ACTION_LABELS = {
    "up": "Upgrade",
    "down": "Downgrade",
    "main": "Maintains",
    "init": "Initiates",
    "reit": "Reiterates",
}
PT_LABELS = {
    "raises": "raises",
    "lowers": "lowers",
    "maintains": "maintains",
    "announces": "announces",
    "adjusts": "adjusts",
}
TREND_LABELS = {"0m": "current month", "-1m": "1 month ago", "-2m": "2 months ago", "-3m": "3 months ago"}

DISPLAY_LIMIT = 60          # câte acțiuni se păstrează în analiză (ultimele 12 luni)
RECENT_DAYS = 90            # fereastra pentru „ce s-a schimbat recent"
STALE_DAYS = 365            # ținte mai vechi de un an nu mai intră în media țintelor recente


def _num(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(result) or math.isinf(result) else result


def _positive(value: Any) -> float | None:
    number = _num(value)
    return number if number is not None and number > 0 else None


def _as_utc(value: Any) -> datetime | None:
    try:
        ts = value.to_pydatetime() if hasattr(value, "to_pydatetime") else value
    except Exception:
        return None
    if not isinstance(ts, datetime):
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def parse_actions(frame: Any, current_price: float | None) -> list[dict[str, Any]]:
    """Toate acțiunile analiștilor, cele mai noi primele."""
    if frame is None or getattr(frame, "empty", True):
        return []
    actions = []
    for idx, row in frame.iterrows():
        when = _as_utc(idx)
        if when is None:
            continue
        action = str(row.get("Action") or "").strip().lower()
        pt_action = str(row.get("priceTargetAction") or "").strip()
        target, prior = _positive(row.get("currentPriceTarget")), _positive(row.get("priorPriceTarget"))
        actions.append({
            "date": when.isoformat(),
            "day": when.date().isoformat(),
            "firm": str(row.get("Firm") or "").strip(),
            "action": action,
            "action_label": ACTION_LABELS.get(action, action or "—"),
            "from_grade": str(row.get("FromGrade") or "").strip(),
            "to_grade": str(row.get("ToGrade") or "").strip(),
            "pt_action": pt_action.lower(),
            "pt_label": PT_LABELS.get(pt_action.lower(), pt_action.lower()),
            "target": target,
            "prior_target": prior,
            "target_change_pct": round((target / prior - 1) * 100, 2) if target and prior else None,
            "upside_pct": round((target / current_price - 1) * 100, 2) if target and current_price else None,
        })
    actions.sort(key=lambda a: a["date"], reverse=True)
    return actions


def _latest_per_firm(actions: list[dict[str, Any]], since: datetime) -> dict[str, dict[str, Any]]:
    """Ultima acțiune cu țintă a fiecărei firme, după `since` (acțiunile sunt deja sortate descrescător)."""
    latest: dict[str, dict[str, Any]] = {}
    for action in actions:
        if datetime.fromisoformat(action["date"]) < since:
            break
        if action["target"] and action["firm"] and action["firm"] not in latest:
            latest[action["firm"]] = action
    return latest


def _target_stats(targets: list[float], current_price: float | None) -> dict[str, Any] | None:
    if not targets:
        return None
    avg, med = mean(targets), median(targets)
    return {
        "count": len(targets), "mean": round(avg, 2), "median": round(med, 2),
        "low": min(targets), "high": max(targets),
        "upside_mean_pct": round((avg / current_price - 1) * 100, 2) if current_price else None,
    }


def summarize_actions(actions: list[dict[str, Any]], current_price: float | None,
                      now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(tz=timezone.utc)
    recent_since = now - timedelta(days=RECENT_DAYS)
    recent = [a for a in actions if datetime.fromisoformat(a["date"]) >= recent_since]
    counts = {
        "raises": sum(1 for a in recent if a["pt_action"] == "raises"),
        "lowers": sum(1 for a in recent if a["pt_action"] == "lowers"),
        "upgrades": sum(1 for a in recent if a["action"] == "up"),
        "downgrades": sum(1 for a in recent if a["action"] == "down"),
        "initiations": sum(1 for a in recent if a["action"] == "init"),
        "total": len(recent),
    }
    latest_year = _latest_per_firm(actions, now - timedelta(days=STALE_DAYS))
    latest_recent = _latest_per_firm(actions, recent_since)
    direction = counts["raises"] + counts["upgrades"] - counts["lowers"] - counts["downgrades"]
    return {
        "window_days": RECENT_DAYS,
        "counts": counts,
        "direction": "positive" if direction > 0 else ("negative" if direction < 0 else "neutral"),
        # media ultimei ținte a fiecărei firme: arată încotro s-au mișcat țintele, nu doar consensul Yahoo
        "latest_per_firm_12m": _target_stats([a["target"] for a in latest_year.values()], current_price),
        "latest_per_firm_90d": _target_stats([a["target"] for a in latest_recent.values()], current_price),
        "last_action": actions[0] if actions else None,
    }


def parse_recommendation_trend(frame: Any) -> list[dict[str, Any]]:
    if frame is None or getattr(frame, "empty", True):
        return []
    trend = []
    for _, row in frame.iterrows():
        counts = {k: int(_num(row.get(k)) or 0) for k in ("strongBuy", "buy", "hold", "sell", "strongSell")}
        total = sum(counts.values())
        weights = {"strongBuy": 1, "buy": 2, "hold": 3, "sell": 4, "strongSell": 5}
        score = sum(weights[k] * v for k, v in counts.items()) / total if total else None
        period = str(row.get("period") or "")
        trend.append({
            "period": period,
            "label": TREND_LABELS.get(period, period),
            **counts,
            "total": total,
            "score": round(score, 2) if score is not None else None,  # 1 = strong buy … 5 = strong sell
            "buy_pct": round((counts["strongBuy"] + counts["buy"]) / total * 100, 1) if total else None,
        })
    return trend


def parse_consensus(targets: Any, current_price: float | None, analysts: Any) -> dict[str, Any]:
    targets = targets if isinstance(targets, dict) else {}
    consensus = {k: _positive(targets.get(k)) for k in ("low", "mean", "median", "high")}
    price = _positive(targets.get("current")) or current_price
    consensus["price"] = price
    consensus["analysts"] = int(_num(analysts)) if _num(analysts) else None
    for key in ("low", "mean", "median", "high"):
        value = consensus[key]
        consensus[f"upside_{key}_pct"] = round((value / price - 1) * 100, 2) if value and price else None
    return consensus


def build_analyst_view(upgrades: Any, recommendations: Any, price_targets: Any,
                       current_price: float | None, analysts: Any, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(tz=timezone.utc)
    actions = parse_actions(upgrades, current_price)
    year_ago = now - timedelta(days=STALE_DAYS)
    return {
        "consensus": parse_consensus(price_targets, current_price, analysts),
        "summary": summarize_actions(actions, current_price, now),
        "actions": [a for a in actions if datetime.fromisoformat(a["date"]) >= year_ago][:DISPLAY_LIMIT],
        "total_history": len(actions),
        "recommendation_trend": parse_recommendation_trend(recommendations),
    }
