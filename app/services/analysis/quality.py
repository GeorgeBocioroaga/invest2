"""The quality of the saved reports (Q-01): how many figures are verified (green), calculated from verified values,
found in the sources read (blue) or unverified (red), and whether a red figure reaches the verdict reasons.

Measured on a fixed reference set of tickers from different sectors, at every version, from the saved analyses only
(no network, no model call): `python -m app.cli quality` prints the table, /admin/status shows it.
Target: at most 10% red figures in a report and none in the verdict reasons.
Dealbreaker gate (WP-05): a report passes only with all of — at most 10% red, no red figure in the verdict reasons,
no figure with the wrong sign, no {F…} id that does not exist, and a finding for every theme of its sector profile.
`python -m app.cli quality --strict` exits with 1 when a measured reference ticker fails it.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AnalysisRun, CompanyAnalysis
from app.services.analysis.report_normalize import strip_citations
from app.services.analysis.sectors import get_playbook
from app.services.analysis.store import load_payload
from app.services.analysis.verify import NumberChecker, VerifyContext, verify_text

# One or more tickers for each sector profile (sectors.py): AI chips (AVGO, NVDA), semiconductor equipment (AMAT),
# hyperscalers (GOOGL), AI software (PLTR), data center infrastructure / power (GEV), financials (JPM), energy (XOM),
# healthcare (LLY), consumer (COST)
REFERENCE_SET = ("AVGO", "NVDA", "AMAT", "GOOGL", "PLTR", "GEV", "JPM", "XOM", "LLY", "COST")
RED_TARGET = 0.10
STATES = ("ok", "calc", "src", "flag")


def checkers(payload: dict[str, Any]) -> tuple[NumberChecker, NumberChecker | None, NumberChecker | None]:
    """(the typed verified data + the app's {F…} facts + the reference thresholds, the numbers in the sources read,
    the percent changes derivable from the data) — verify.VerifyContext.from_payload."""
    return VerifyContext.from_payload(payload).as_tuple()


def missing_sector_themes(payload: dict[str, Any]) -> list[str]:
    """The themes of the report's sector profile with no finding in its "sector" section (older analyses without a
    profile: none)."""
    playbook = get_playbook(((payload.get("sector_profile") or {}).get("key")))
    if playbook is None:
        return []
    covered = {str(item.get("theme") or "").strip().lower() for item in (payload.get("report") or {}).get("sector") or []
               if isinstance(item, dict) and str(item.get("finding") or "").strip()}
    return [theme for theme in playbook.themes if theme.strip().lower() not in covered]


def _empty() -> dict[str, int]:
    return {state: 0 for state in STATES}


def measure(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Counts per state for the report of one analysis (None without a report). The catalysts come from the news and
    are counted apart (their figures are expected to be outside the verified data)."""
    report = payload.get("report")
    if not report:
        return None
    context = VerifyContext.from_payload(payload)
    counts, news_counts = _empty(), _empty()
    verdict_red = 0
    sign_errors = 0

    def count(text: str | None, bucket: dict[str, int], dealbreaker: bool = True) -> int:
        nonlocal sign_errors
        stats = verify_text(strip_citations(text or ""), context).stats
        for state in STATES:
            bucket[state] += stats[state]
        if dealbreaker:
            sign_errors += stats["sign"]
        return stats["flag"]

    for axis in (report.get("verdict") or {}).values():
        verdict_red += count(axis.get("reason"), counts)
    count(report.get("summary"), counts)
    for item in report.get("fundamentals") or []:
        count(item.get("text"), counts)
    for item in report.get("sector") or []:
        count(item.get("finding"), counts)
    for item in report.get("strengths") or []:
        count(item.get("detail"), counts)
    for item in report.get("risks") or []:
        count(item.get("detail"), counts)
    for item in report.get("catalysts") or []:
        count(item.get("text"), news_counts, dealbreaker=False)
        count(item.get("effect"), news_counts, dealbreaker=False)
    total = sum(counts.values())
    web = payload.get("web_research") or {}
    return {
        "counts": counts,
        "news_counts": news_counts,
        "total": total,
        "red_share": counts["flag"] / total if total else 0.0,
        "verdict_red": verdict_red,
        "sign_errors": sign_errors,
        "unknown_facts": len(payload.get("report_unknown_facts") or []),
        "missing_sector_themes": missing_sector_themes(payload),
        "provider": payload.get("report_provider"),
        "model": payload.get("report_model"),
        "partial": bool(payload.get("report_partial")),
        "web_calls": web.get("calls"),
        "web_seconds": web.get("seconds"),
    }


def gate_failures(row: dict[str, Any]) -> list[str]:
    """The dealbreakers a measured report fails (empty = it passes): red_share, verdict_red, sign_errors,
    unknown_facts, missing_sector_themes."""
    failures = []
    if row["red_share"] > RED_TARGET:
        failures.append("red_share")
    if row["verdict_red"]:
        failures.append("verdict_red")
    if row.get("sign_errors"):
        failures.append("sign_errors")
    if row.get("unknown_facts"):
        failures.append("unknown_facts")
    if row.get("missing_sector_themes"):
        failures.append("missing_sector_themes")
    return failures


def passes(row: dict[str, Any]) -> bool:
    return not gate_failures(row)


def _latest_with_report(db: Session, symbol: str, scan: int = 10) -> CompanyAnalysis | None:
    rows = db.execute(select(CompanyAnalysis).where(CompanyAnalysis.symbol == symbol)
                      .order_by(CompanyAnalysis.created_at.desc()).limit(scan)).scalars().all()
    for row in rows:
        if (load_payload(row) or {}).get("report"):
            return row
    return None


def reference_table(db: Session, symbols: tuple[str, ...] = REFERENCE_SET) -> list[dict[str, Any]]:
    """The latest report of each reference ticker, measured; tickers never analysed have `missing` = True."""
    table = []
    for symbol in symbols:
        row = _latest_with_report(db, symbol)
        if row is None:
            table.append({"symbol": symbol, "missing": True})
            continue
        result = measure(load_payload(row) or {}) or {}
        run = db.execute(select(AnalysisRun).where(AnalysisRun.analysis_id == row.id)).scalars().first()
        seconds = None
        if run is not None and run.started_at and run.finished_at:
            seconds = (run.finished_at - run.started_at).total_seconds()
        table.append({"symbol": symbol, "missing": False, "created_at": row.created_at, "seconds": seconds,
                      **result, "passes": passes(result), "failures": gate_failures(result)})
    return table


def summary(table: list[dict[str, Any]]) -> dict[str, Any]:
    measured = [r for r in table if not r["missing"]]
    counts = _empty()
    for row in measured:
        for state in STATES:
            counts[state] += row["counts"][state]
    total = sum(counts.values())
    return {"measured": len(measured), "of": len(table), "passing": sum(1 for r in measured if r["passes"]),
            "counts": counts, "red_share": counts["flag"] / total if total else 0.0,
            "verdict_red": sum(r["verdict_red"] for r in measured),
            "sign_errors": sum(r.get("sign_errors") or 0 for r in measured)}
