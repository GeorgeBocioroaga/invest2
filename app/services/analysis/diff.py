"""What changed since the previous report (requirement ANL-16). Computed by the app from the two payloads: no AI call.

- the verdict on each axis (valuation, momentum, confidence)
- key figures: price, market cap, forward P/E, average analyst target, analyst count, next fiscal-year EPS consensus
- catalysts and risks that are new or no longer mentioned (matched by word overlap, since the wording changes)
- a new earnings release (SEC 8-K) and insider trades filed since the previous report
- the previous "what to watch" list, to check its thresholds against the new data
"""

from __future__ import annotations

import re
from typing import Any

from app.services.analysis.watch import check_watch, format_value as format_watch_value
from app.services.analysis.report import strip_citations

from app.services.analysis.schema import AXES  # noqa: E402 - valuation, momentum, confidence
SAME_TEXT = 0.5  # word overlap (Jaccard) above which two catalysts / risks are the same item
METRIC_MIN_CHANGE_PCT = 0.5  # smaller moves are not listed
MARKET_KINDS = ("buy", "sell")
_WORD = re.compile(r"[a-zA-ZăâîșțĂÂÎȘȚ0-9$%]{3,}")


def _words(text: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(text or "")}


def _same(a: str, b: str) -> bool:
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return False
    return len(wa & wb) / len(wa | wb) >= SAME_TEXT


def _new_items(current: list[str], previous: list[str]) -> list[str]:
    return [text for text in current if text and not any(_same(text, old) for old in previous)]


def _change_pct(new: Any, old: Any) -> float | None:
    if not isinstance(new, (int, float)) or not isinstance(old, (int, float)) or old == 0:
        return None
    return round((new / old - 1) * 100, 1)


def _next_fy_eps(payload: dict[str, Any]) -> tuple[str | None, float | None]:
    estimates = payload.get("estimates") or {}
    label = (estimates.get("labels") or {}).get("0y")
    return label, ((estimates.get("eps") or {}).get("0y") or {}).get("avg")


def _metrics(current: dict[str, Any], previous: dict[str, Any]) -> list[dict[str, Any]]:
    now, before = current.get("profile") or {}, previous.get("profile") or {}
    rows = []
    for key, label, unit in (("price", "Share price", "usd_share"), ("market_cap", "Market cap", "usd"),
                             ("forward_pe", "Forward P/E", "ratio"), ("target_mean", "Average target", "usd_share"),
                             ("analysts", "Analyst opinions", "count")):
        change = _change_pct(now.get(key), before.get(key))
        if change is not None and abs(change) >= METRIC_MIN_CHANGE_PCT:
            rows.append({"label": label, "old": before.get(key), "new": now.get(key), "change_pct": change,
                         "unit": unit})
    label_now, eps_now = _next_fy_eps(current)
    label_before, eps_before = _next_fy_eps(previous)
    change = _change_pct(eps_now, eps_before)
    if label_now and label_now == label_before and change is not None and abs(change) >= METRIC_MIN_CHANGE_PCT:
        rows.append({"label": "EPS consensus %(period)s", "period": label_now, "old": eps_before, "new": eps_now,
                     "change_pct": change, "unit": "usd_share"})
    if now.get("recommendation") and before.get("recommendation") and now["recommendation"] != before["recommendation"]:
        rows.append({"label": "Analyst recommendation", "old": before["recommendation"], "new": now["recommendation"],
                     "change_pct": None, "unit": "text"})
    return rows


def _insider_trades_since(current: dict[str, Any], since: str | None) -> list[dict[str, Any]]:
    if not since:
        return []
    day = since[:10]
    rows = (current.get("insiders") or {}).get("transactions") or []
    return [r for r in rows if r.get("kind") in MARKET_KINDS and (r.get("filed") or r.get("date") or "") > day]


def compare(current: dict[str, Any], previous: dict[str, Any]) -> dict[str, Any] | None:
    """The differences between two analyses that both have a report; None if either report is missing."""
    now_report, old_report = current.get("report"), previous.get("report")
    if not now_report or not old_report:
        return None
    verdict = []
    for axis in AXES:
        new = (now_report.get("verdict") or {}).get(axis) or {}
        old = (old_report.get("verdict") or {}).get(axis) or {}
        if new.get("rating") or old.get("rating"):
            verdict.append({"axis": axis, "old": old.get("rating"), "new": new.get("rating"),
                            "changed": (new.get("rating") or "") != (old.get("rating") or "")})
    catalysts_now = [strip_citations(c.get("text") or "") for c in now_report.get("catalysts") or []]
    catalysts_old = [strip_citations(c.get("text") or "") for c in old_report.get("catalysts") or []]
    risks_now = [strip_citations(r.get("title") or "") for r in now_report.get("risks") or []]
    risks_old = [strip_citations(r.get("title") or "") for r in old_report.get("risks") or []]
    release_now, release_old = current.get("earnings_release") or {}, previous.get("earnings_release") or {}
    # an analysis from before the SEC release was collected has no such key: nothing to compare against
    new_release = release_now if ("earnings_release" in previous and release_now.get("filed")
                                  and release_now.get("filed") != release_old.get("filed")) else None
    trades = _insider_trades_since(current, previous.get("generated_at"))
    result = {
        "since": previous.get("generated_at"),
        "verdict": verdict,
        "verdict_changed": any(v["changed"] for v in verdict),
        "metrics": _metrics(current, previous),
        "new_catalysts": _new_items(catalysts_now, catalysts_old),
        "new_risks": _new_items(risks_now, risks_old),
        "dropped_risks": _new_items(risks_old, risks_now),
        "new_release": {"filed": new_release.get("filed"), "title": new_release.get("title"),
                        "url": new_release.get("url")} if new_release else None,
        "insider_trades": trades[:10],
        "insider_buys": sum(1 for t in trades if t.get("kind") == "buy"),
        "insider_sells": sum(1 for t in trades if t.get("kind") == "sell"),
        # each threshold of the previous "what to watch" list, checked against the new verified data (no AI)
        "previous_watch": [{**w, "value_text": format_watch_value(w.get("value"), w.get("unit"))}
                           for w in check_watch(old_report.get("watch") or [], current.get("verified_data"))],
    }
    result["empty"] = not (result["verdict_changed"] or result["metrics"] or result["new_catalysts"]
                           or result["new_risks"] or result["dropped_risks"] or result["new_release"] or trades)
    return result
