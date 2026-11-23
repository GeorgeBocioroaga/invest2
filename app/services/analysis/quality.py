"""The quality of the saved reports (Q-01): how many figures are verified (green), calculated from verified values,
found in the sources read (blue) or unverified (red), and whether a red figure reaches the verdict reasons.

Measured on a fixed reference set of tickers from different sectors, at every version, from the saved analyses only
(no network, no model call): `python -m app.cli quality` prints the table, /admin/status shows it.
Target: at most 10% red figures in a report and none in the verdict reasons.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AnalysisRun, CompanyAnalysis
from app.services.analysis.facts import fact_values
from app.services.analysis.report_normalize import strip_citations
from app.services.analysis.verify import (
    REFERENCE_CONSTANTS,
    NumberChecker,
    annotate,
    collect_numbers,
    derived_changes,
)

# One or more tickers for each sector profile (sectors.py): AI chips (AVGO, NVDA), semiconductor equipment (AMAT),
# hyperscalers (GOOGL), AI software (PLTR), data center infrastructure / power (GEV), financials (JPM), energy (XOM),
# healthcare (LLY), consumer (COST)
REFERENCE_SET = ("AVGO", "NVDA", "AMAT", "GOOGL", "PLTR", "GEV", "JPM", "XOM", "LLY", "COST")
RED_TARGET = 0.10
STATES = ("ok", "calc", "src", "flag")


def checkers(payload: dict[str, Any]) -> tuple[NumberChecker, NumberChecker | None, NumberChecker]:
    """(verified data + reference constants, the numbers in the sources read, percentages derivable from the data)."""
    verified = payload.get("verified_data") or {}
    # the figures the app calculated and inserted for the model's {F…} ids are verified by construction
    checker = NumberChecker(collect_numbers(verified) + fact_values(payload.get("facts")), exact=REFERENCE_CONSTANTS)
    # the numbers of the source texts (SEC release, web pages, news); missing in older analyses
    sourced = NumberChecker(payload["source_numbers"]) if payload.get("source_numbers") else None
    derived = NumberChecker(derived_changes(verified), fractions=False)
    return checker, sourced, derived


def _empty() -> dict[str, int]:
    return {state: 0 for state in STATES}


def measure(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Counts per state for the report of one analysis (None without a report). The catalysts come from the news and
    are counted apart (their figures are expected to be outside the verified data)."""
    report = payload.get("report")
    if not report:
        return None
    checker, sourced, derived = checkers(payload)
    counts, news_counts = _empty(), _empty()
    verdict_red = 0

    def count(text: str | None, bucket: dict[str, int]) -> int:
        _, stats = annotate(strip_citations(text or ""), checker, sourced, derived)
        for state in STATES:
            bucket[state] += stats[state]
        return stats["flag"]

    for axis in (report.get("verdict") or {}).values():
        verdict_red += count(axis.get("motiv"), counts)
    count(report.get("rezumat"), counts)
    for item in report.get("fundamentale") or []:
        count(item.get("text"), counts)
    for item in report.get("sector") or []:
        count(item.get("constatare"), counts)
    for item in report.get("puncte_forte") or []:
        count(item.get("detaliu"), counts)
    for item in report.get("riscuri") or []:
        count(item.get("detaliu"), counts)
    for item in report.get("catalizatori") or []:
        count(item.get("text"), news_counts)
        count(item.get("efect"), news_counts)
    total = sum(counts.values())
    web = payload.get("web_research") or {}
    return {
        "counts": counts,
        "news_counts": news_counts,
        "total": total,
        "red_share": counts["flag"] / total if total else 0.0,
        "verdict_red": verdict_red,
        "provider": payload.get("report_provider"),
        "model": payload.get("report_model"),
        "partial": bool(payload.get("report_partial")),
        "web_calls": web.get("calls"),
        "web_seconds": web.get("seconds"),
    }


def passes(row: dict[str, Any]) -> bool:
    return row["red_share"] <= RED_TARGET and row["verdict_red"] == 0


def _latest_with_report(db: Session, symbol: str, scan: int = 10) -> CompanyAnalysis | None:
    rows = db.execute(select(CompanyAnalysis).where(CompanyAnalysis.symbol == symbol)
                      .order_by(CompanyAnalysis.created_at.desc()).limit(scan)).scalars().all()
    for row in rows:
        try:
            if json.loads(row.payload_json).get("report"):
                return row
        except ValueError:
            continue
    return None


def reference_table(db: Session, symbols: tuple[str, ...] = REFERENCE_SET) -> list[dict[str, Any]]:
    """The latest report of each reference ticker, measured; tickers never analysed have `missing` = True."""
    table = []
    for symbol in symbols:
        row = _latest_with_report(db, symbol)
        if row is None:
            table.append({"symbol": symbol, "missing": True})
            continue
        result = measure(json.loads(row.payload_json)) or {}
        run = db.execute(select(AnalysisRun).where(AnalysisRun.analysis_id == row.id)).scalars().first()
        seconds = None
        if run is not None and run.started_at and run.finished_at:
            seconds = (run.finished_at - run.started_at).total_seconds()
        table.append({"symbol": symbol, "missing": False, "created_at": row.created_at, "seconds": seconds,
                      **result, "passes": passes(result)})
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
            "verdict_red": sum(r["verdict_red"] for r in measured)}
