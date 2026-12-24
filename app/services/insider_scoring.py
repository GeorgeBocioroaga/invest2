"""Insider conviction, 0–100, from the SEC Form 4 filings (WP-08). 50 = neutral: no open-market trades, or only the
kinds that are not market decisions (10b5-1 plan sales, tax withholding, grants, option exercises).

  + 35…45  cluster buy: at least 3 insiders bought on the open market within 30 days
  + 20…30  CEO / CFO / COO / president bought: from $100K → +20, from $1M → +30 (added to a cluster, up to 100)
  + 10…15  other purchases, when they exceed the sales
  − 15…25  no purchase, and sales without a 10b5-1 plan above $5M or one of more than 20% of the seller's holding
All over the last 90 days.

The ranking calls it with `cached_only=True`: it reads only the disk cache (sec_cache.py) and never opens a
connection. The daily fundamentals job fills that cache (`warm_insider_cache`) for the watchlist and the top of the
ranking. A company without filings on disk scores the neutral 50 with coverage 0.
"""

from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Any

from app.services import sec_cache
from app.services.analysis.form4 import filing_rows, form4_filings
from app.services.analysis.insiders import BIG_SALE_PCT, CLUSTER_DAYS, RECENT_DAYS, _load_document, build_insider_view
from app.services.factor_score import FactorScore, number
from app.services.sec_client import SecClient

logger = logging.getLogger(__name__)

NEUTRAL = 50.0
READ_DAYS = RECENT_DAYS + CLUSTER_DAYS  # a cluster that ended in the window can have started before it
EXECUTIVE_BUY_USD = 100_000
LARGE_BUY_USD = 1_000_000
LARGE_CLUSTER = 5  # insiders
MASSIVE_SALES_USD = 5_000_000
VERY_LARGE_SALES_USD = 25_000_000
MAX_FAILURES = 3  # in a row, before the SEC is considered down
WARM_BUDGET_SECONDS = 900


# ── The filings on disk (no network) ─────────────────────────────────────────

@lru_cache(maxsize=1)
def _ticker_map(path: str, written_ns: int) -> dict[str, int]:
    """The SEC's ticker → CIK file, parsed once per version of the file. An unreadable file raises (not cached)."""
    data = sec_cache.default_cache().read("company_tickers", "company_tickers")
    if not isinstance(data, dict):
        raise LookupError(path)
    return {str(row["ticker"]).upper(): int(row["cik_str"]) for row in data.values()}


def _cached_cik(symbol: str) -> int | None:
    path = sec_cache.default_cache().path("company_tickers", "company_tickers")
    try:
        mapping = _ticker_map(str(path), path.stat().st_mtime_ns)
    except (OSError, LookupError):
        return None
    return mapping.get(symbol.upper().replace(".", "-"))


def _read_cached_view(symbol: str, now: datetime) -> dict[str, Any] | None:
    cache = sec_cache.default_cache()
    cik = _cached_cik(symbol)
    if cik is None:
        return None
    key = f"CIK{cik:010d}"
    # an index older than the window knows nothing about it
    submissions = cache.read("submissions", key, max_age=RECENT_DAYS * sec_cache.DAY)
    if submissions is None:
        return None
    filings, _total = form4_filings(submissions, cik, now.date() - timedelta(days=READ_DAYS))
    documents = [(filing, doc) for filing in filings if (doc := cache.read("form4", filing["accession"])) is not None]
    if filings and not documents:  # the index came from an analysis; the forms were never downloaded
        return None
    rows = [row for filing, doc in documents for row in filing_rows(doc, filing)]
    rows.sort(key=lambda row: (row["date"], row["filed"] or ""), reverse=True)
    view = build_insider_view({"transactions": rows, "filings": len(filings)}, [], now)
    return {**view, "transactions": rows, "filings_read": len(documents)}  # all of them: the view keeps the newest


def cached_insider_view(symbol: str, now: datetime | None = None) -> dict[str, Any] | None:
    """The insider summary from the filings on disk; None without them. A damaged file must not stop the ranking."""
    try:
        return _read_cached_view(symbol, now or datetime.now(tz=timezone.utc))
    except Exception as exc:
        logger.warning("insider_cache_unusable", extra={"symbol": symbol, "error": str(exc)[:200]})
        return None


# ── The score ────────────────────────────────────────────────────────────────

def _cluster_size(cluster: dict[str, Any], transactions: list[dict[str, Any]]) -> tuple[int, float]:
    """(insiders, value) of the 30 days that end with the cluster: find_cluster reports the latest window that
    qualifies, which leaves out the first buyers of a larger group."""
    insiders, value = set(cluster.get("insiders") or []), number(cluster.get("value")) or 0.0
    if not cluster.get("end"):
        return len(insiders), value
    start = (date.fromisoformat(cluster["end"]) - timedelta(days=CLUSTER_DAYS)).isoformat()
    buys = [r for r in transactions if r["kind"] == "buy" and start <= r["date"] <= cluster["end"]]
    return (max(len(insiders), len({r["insider"] for r in buys})),
            max(value, round(sum(number(r["value"]) or 0.0 for r in buys), 2)))


def _buy_points(summary: dict[str, Any], transactions: list[dict[str, Any]], since: str) -> dict[str, dict[str, Any]]:
    signals: dict[str, dict[str, Any]] = {}
    cluster = summary.get("cluster")
    if cluster and (cluster.get("end") or since) >= since:
        insiders, value = _cluster_size(cluster, transactions)
        points = 35 + (5 if insiders >= LARGE_CLUSTER else 0) + (5 if value >= LARGE_BUY_USD else 0)
        signals["cluster_buy"] = {"points": points, "insiders": insiders, "value": value, "end": cluster.get("end")}

    executive = [r for r in transactions or summary.get("executive_buys") or []
                 if r.get("kind", "buy") == "buy" and r.get("executive", True) and (r.get("date") or since) >= since]
    value = sum(number(r.get("value")) or 0.0 for r in executive)
    if value >= EXECUTIVE_BUY_USD:
        signals["executive_buy"] = {"points": 30 if value >= LARGE_BUY_USD else 20, "value": round(value, 2)}

    recent = summary.get("recent") or {}
    bought, sold = number(recent.get("buy_value")) or 0.0, number(recent.get("sell_value")) or 0.0
    if not signals and bought > sold:
        strong = bought >= LARGE_BUY_USD or (recent.get("buyers") or 0) >= 2
        signals["net_buying"] = {"points": 15 if strong else 10, "value": round(bought - sold, 2)}
    return signals


def _sale_points(summary: dict[str, Any], transactions: list[dict[str, Any]], since: str) -> dict[str, dict[str, Any]]:
    """Only sales known to be outside a 10b5-1 plan count (`planned` is None when the source does not say)."""
    recent = summary.get("recent") or {}
    if recent.get("buys"):
        return {}
    value = number(recent.get("discretionary_sell_value")) or 0.0
    big = max((number(r.get("pct_of_holding")) or 0.0 for r in transactions or summary.get("big_sales") or []
               if r.get("kind", "sell") == "sell" and r.get("planned") is False and (r.get("date") or since) >= since), default=0.0)
    massive, drastic = value > MASSIVE_SALES_USD, big > BIG_SALE_PCT
    if not massive and not drastic:
        return {}
    points = -25 if massive and drastic else -20 if value > VERY_LARGE_SALES_USD else -15
    return {"discretionary_sales": {"points": points, "value": value, "largest_pct_of_holding": big or None}}


def _score_view(view: dict[str, Any]) -> FactorScore:
    summary = view.get("summary") or {}
    as_of = view.get("as_of") or datetime.now(tz=timezone.utc).date().isoformat()
    since = (date.fromisoformat(as_of) - timedelta(days=RECENT_DAYS)).isoformat()
    transactions = view.get("transactions") or []
    signals = _buy_points(summary, transactions, since) or _sale_points(summary, transactions, since)
    score = max(0.0, min(100.0, NEUTRAL + sum(signal["points"] for signal in signals.values())))
    listed, read = view.get("filings"), view.get("filings_read")
    coverage = read / listed if listed and read is not None else 1.0
    return FactorScore(score, {"status": "ok", "as_of": as_of, "signals": signals, "filings": listed,
                               "filings_read": read}, 1, round(coverage, 3))


def compute_insider_score(symbol: str, contact_email: str = "", *, cached_only: bool = True,
                          insider_view: dict[str, Any] | None = None) -> FactorScore:
    """`insider_view`: a summary already built (insiders.build_insider_view). Otherwise the filings on disk, refreshed
    from the SEC first when `cached_only` is False."""
    if insider_view is None:
        if not cached_only:
            warm_insider_cache([symbol], contact_email)
        insider_view = cached_insider_view(symbol)
    if insider_view is None:
        return FactorScore(NEUTRAL, {"status": "no_cached_filings", "signals": {}}, 0, 0.0)
    return _score_view(insider_view)


# ── Filling the cache (network; the daily job only) ──────────────────────────

def _refresh(client: SecClient, symbol: str, since: date) -> bool:
    """Brings the company's filing index and its recent Form 4s to disk; False for a company the SEC does not list."""
    cik = client.cik_for(symbol)
    if cik is None:
        return False
    filings, _total = form4_filings(client.submissions(cik), cik, since)
    failures = 0
    for filing in filings:
        failures = 0 if _load_document(client, filing) is not None else failures + 1
        if failures >= MAX_FAILURES:
            raise RuntimeError(f"{failures} Form 4 documents in a row could not be read")
    return True


def warm_insider_cache(symbols: list[str], contact_email: str) -> dict[str, Any]:
    """Refreshes the Form 4 cache of these companies. A company that fails is skipped; after MAX_FAILURES in a row, or
    when the time budget is spent, the rest wait for the next day."""
    if not contact_email:
        return {"skipped": "SEC_CONTACT_EMAIL is not configured"}
    wanted = list(dict.fromkeys(symbols))
    since = datetime.now(tz=timezone.utc).date() - timedelta(days=READ_DAYS)
    started = time.monotonic()
    result = {"symbols": len(wanted), "refreshed": 0, "not_listed": 0, "failed": 0}
    in_a_row = 0
    client = SecClient(contact_email)
    for symbol in wanted:
        if in_a_row >= MAX_FAILURES or time.monotonic() - started > WARM_BUDGET_SECONDS:
            result["stopped_early"] = True
            break
        try:
            result["refreshed" if _refresh(client, symbol, since) else "not_listed"] += 1
            in_a_row = 0
        except Exception as exc:
            logger.warning("insider_refresh_failed", extra={"symbol": symbol, "error": str(exc)[:200]})
            result["failed"] += 1
            in_a_row += 1
    return result
