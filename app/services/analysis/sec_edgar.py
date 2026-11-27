"""SEC EDGAR: date financiare oficiale (XBRL) și filing-uri recente.

- Politica SEC cere un User-Agent cu email de contact (SEC_CONTACT_EMAIL) și max 10 cereri/s.
- Fluxul de numerar din 10-Q e cumulat de la începutul anului fiscal (3, 6, 9 luni);
  valorile trimestriale se obțin prin diferența dintre cumulări consecutive.
- Doar companii care raportează în us-gaap (emitenții străini 20-F/IFRS nu au aceste date).
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any

from app.services.analysis.quarters import FiscalQuarter, fiscal_quarter
from app.services.sec_client import ARCHIVE_URL, SecClient  # noqa: F401 - re-exported for older imports

logger = logging.getLogger(__name__)

# Concept XBRL → metrică. Primul concept care are date câștigă.
CONCEPTS: dict[str, list[str]] = {
    "revenue": [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
    ],
    "gross_profit": ["GrossProfit"],
    "cost_of_revenue": ["CostOfRevenue", "CostOfGoodsAndServicesSold"],
    "ocf": ["NetCashProvidedByUsedInOperatingActivities"],
    "eps_diluted": ["EarningsPerShareDiluted"],
}
_FLOW_DAYS = {3: (80, 100), 6: (170, 195), 9: (260, 285), 12: (350, 380)}
# Whole fiscal years, keyed by the year-end date (owner_earnings.py): the tax a company pays for its employees when
# their shares vest (net share settlement) — cash spent on employees' shares, outside both FCF and the buybacks.
# Alphabet and Amazon do not tag it.
ANNUAL_CONCEPTS: dict[str, list[str]] = {
    "sbc_tax_withholding": ["PaymentsRelatedToTaxWithholdingForShareBasedCompensation"],
}



# ── Extragere serii trimestriale ─────────────────────────────────────────────

def _parse_date(value: str | None) -> date | None:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date() if value else None
    except ValueError:
        return None


def _months_for(days: int) -> int | None:
    for months, (lo, hi) in _FLOW_DAYS.items():
        if lo <= days <= hi:
            return months
    return None


def _concept_facts(facts: dict[str, Any], concept: str, unit: str) -> list[dict[str, Any]]:
    node = ((facts.get("facts") or {}).get("us-gaap") or {}).get(concept) or {}
    return list((node.get("units") or {}).get(unit) or [])


def quarterly_flow(raw: list[dict[str, Any]], fy_end_month: int) -> dict[FiscalQuarter, float]:
    """Valori trimestriale dintr-o metrică de tip „flux" (venituri, OCF, EPS).

    Folosește direct faptele de 3 luni; pentru restul derivă din cumulări
    (6M − 3M, 9M − 6M, 12M − 9M) din același an fiscal.
    """
    # Deduplicare pe (start, end): păstrăm ultima depunere (corecții/retratări)
    by_period: dict[tuple[date, date], tuple[str, float]] = {}
    for fact in raw:
        start, end = _parse_date(fact.get("start")), _parse_date(fact.get("end"))
        if not start or not end or fact.get("val") is None:
            continue
        filed = str(fact.get("filed") or "")
        current = by_period.get((start, end))
        if current is None or filed >= current[0]:
            by_period[(start, end)] = (filed, float(fact["val"]))

    direct: dict[FiscalQuarter, float] = {}
    cumulative: dict[date, dict[int, tuple[date, float]]] = {}
    for (start, end), (_filed, value) in by_period.items():
        months = _months_for((end - start).days)
        if months is None:
            continue
        if months == 3:
            direct[fiscal_quarter(end, fy_end_month)] = value
        cumulative.setdefault(start, {})[months] = (end, value)

    derived: dict[FiscalQuarter, float] = {}
    for periods in cumulative.values():
        for months in (6, 9, 12):
            if months in periods and months - 3 in periods:
                end, total = periods[months]
                derived[fiscal_quarter(end, fy_end_month)] = total - periods[months - 3][1]
    return {**derived, **direct}


def extract_annual(facts: dict[str, Any], concepts: dict[str, list[str]] | None = None) -> dict[str, dict[str, float]]:
    """12-month values per fiscal year-end date (ISO); the latest filing wins (restatements); the first concept of the
    list that has a value for that year wins."""
    result: dict[str, dict[str, float]] = {}
    for metric, names in (concepts or ANNUAL_CONCEPTS).items():
        merged: dict[str, float] = {}
        for concept in names:
            latest: dict[date, tuple[str, float]] = {}
            for fact in _concept_facts(facts, concept, "USD"):
                start, end = _parse_date(fact.get("start")), _parse_date(fact.get("end"))
                if not start or not end or fact.get("val") is None or _months_for((end - start).days) != 12:
                    continue
                filed = str(fact.get("filed") or "")
                if end not in latest or filed >= latest[end][0]:
                    latest[end] = (filed, float(fact["val"]))
            for end, (_filed, value) in latest.items():
                merged.setdefault(end.isoformat(), value)
        result[metric] = merged
    return result


def extract_quarterly(facts: dict[str, Any], fy_end_month: int) -> dict[str, dict[FiscalQuarter, float]]:
    series: dict[str, dict[FiscalQuarter, float]] = {}
    for metric, concepts in CONCEPTS.items():
        unit = "USD/shares" if metric == "eps_diluted" else "USD"
        merged: dict[FiscalQuarter, float] = {}
        for concept in concepts:
            values = quarterly_flow(_concept_facts(facts, concept, unit), fy_end_month)
            for fq, value in values.items():
                merged.setdefault(fq, value)  # primul concept din listă are prioritate
        series[metric] = merged

    if not series["gross_profit"] and series["revenue"] and series["cost_of_revenue"]:
        series["gross_profit"] = {
            fq: series["revenue"][fq] - cost
            for fq, cost in series["cost_of_revenue"].items() if fq in series["revenue"]
        }
    return series


def recent_filings(submissions: dict[str, Any], cik: int, limit: int = 8,
                   forms: tuple[str, ...] = ("8-K", "10-Q", "10-K", "6-K", "20-F", "DEF 14A")) -> list[dict[str, Any]]:
    recent = ((submissions.get("filings") or {}).get("recent")) or {}
    rows = zip(
        recent.get("form") or [], recent.get("filingDate") or [], recent.get("accessionNumber") or [],
        recent.get("primaryDocument") or [], recent.get("primaryDocDescription") or [],
        recent.get("items") or [""] * len(recent.get("form") or []),
    )
    result = []
    for form, filed, accession, document, description, items in rows:
        if form not in forms:
            continue
        result.append({
            "form": form,
            "filed": filed,
            "description": description or form,
            "items": items,
            "url": ARCHIVE_URL.format(cik=cik, accession=accession.replace("-", ""), document=document),
        })
        if len(result) >= limit:
            break
    return result


# The analysis is asked for on demand, often right after a filing (the earnings 8-K): its filing index is reused
# for 15 minutes at most (the cache's 6 hours suit the background jobs). The insider thread asks for the same index
# at the same moment; the cache downloads it once for both.
ANALYSIS_SUBMISSIONS_MAX_AGE_HOURS = 0.25
PERIODIC_FORMS = ("10-Q", "10-K", "10-Q/A", "10-K/A", "20-F", "40-F")


def latest_periodic_acceptance(submissions: dict[str, Any]) -> datetime | None:
    """When the SEC accepted the company's newest periodic report (10-Q, 10-K, 20-F...): XBRL facts cached before
    that moment lack its numbers."""
    recent = (submissions.get("filings") or {}).get("recent") or {}
    newest = None
    for form, accepted in zip(recent.get("form") or [], recent.get("acceptanceDateTime") or []):
        if form not in PERIODIC_FORMS or not accepted:
            continue
        try:
            moment = datetime.fromisoformat(str(accepted).replace("Z", "+00:00"))
        except ValueError:
            continue
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        newest = moment if newest is None or moment > newest else newest
    return newest


def fetch_sec_data(symbol: str, contact_email: str, fy_end_month: int) -> dict[str, Any]:
    """Serii trimestriale + filing-uri. Întoarce {} dacă SEC nu e configurat sau compania lipsește."""
    if not contact_email:
        return {}
    client = SecClient(contact_email)
    try:
        cik = client.cik_for(symbol)
        if cik is None:
            return {"error": "The symbol is not in the SEC database (foreign issuer or ETF)."}
        submissions = client.submissions(cik, max_age_hours=ANALYSIS_SUBMISSIONS_MAX_AGE_HOURS)
        facts = client.company_facts(cik, not_before=latest_periodic_acceptance(submissions))
        filings = recent_filings(submissions, cik)
    except Exception as exc:
        logger.warning("sec_fetch_failed", extra={"symbol": symbol, "error": str(exc)})
        return {"error": f"SEC unavailable: {str(exc)[:150]}"}
    from app.services.analysis.earnings_release import latest_earnings_filing  # import local: evită ciclul

    return {"cik": cik, "series": extract_quarterly(facts, fy_end_month), "annual": extract_annual(facts),
            "filings": filings,
            "earnings_filing": latest_earnings_filing(submissions, cik)}
