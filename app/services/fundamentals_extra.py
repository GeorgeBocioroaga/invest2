"""What the fundamentals snapshot keeps in notes_json besides its own columns (WP-08): more fields of Yahoo's `info`
(no extra request) and the analysts' EPS tables behind the forward growth and the estimate revisions.

yfinance reads the three tables from one answer (quoteSummary, module earningsTrend), kept on the Ticker object: one
request per symbol, made only when the snapshot itself is refreshed (once a day).
"""

from __future__ import annotations

import logging
import math
from datetime import date, timedelta
from typing import Any

import yfinance as yf

logger = logging.getLogger(__name__)

# key in notes_json["extra"] → key in yfinance `info`
EXTRA_FIELDS: dict[str, str] = {
    "target_high_price": "targetHighPrice",
    "target_low_price": "targetLowPrice",
    "recommendation_key": "recommendationKey",
    "long_name": "longName",
    "website": "website",
    "country": "country",
    "employees": "fullTimeEmployees",
    # the growth and the quality factors
    "trailing_eps": "trailingEps",
    "market_cap": "marketCap",
    "total_debt": "totalDebt",
    "total_cash": "totalCash",
    "ebitda": "ebitda",
    "operating_cashflow": "operatingCashflow",
    "total_revenue": "totalRevenue",
    "current_ratio": "currentRatio",
    "shares_outstanding": "sharesOutstanding",
    # the quote's currency and the statements' one: a foreign issuer's cash flow is not in the currency of its market cap
    "currency": "currency",
    "financial_currency": "financialCurrency",
}
KEEP_TABLES_DAYS = 7  # how long the last tables stand in for ones Yahoo does not return
PERIODS = ("0q", "+1q", "0y", "+1y")
ESTIMATE_COLUMNS = ("avg", "low", "high", "yearAgoEps", "numberOfAnalysts")
TREND_COLUMNS = ("current", "7daysAgo", "30daysAgo", "60daysAgo", "90daysAgo")
REVISION_COLUMNS = ("upLast7days", "upLast30days", "downLast7days", "downLast30days")


def extra_fields(info: dict[str, Any]) -> dict[str, Any]:
    return {key: info.get(source) for key, source in EXTRA_FIELDS.items() if info.get(source) is not None}


def _number(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _compact(frame: Any, columns: tuple[str, ...]) -> dict[str, dict[str, float]]:
    """{period: {column: value}} of the periods and columns wanted, without the missing values. The names are matched
    ignoring case: Yahoo writes downLast7Days next to upLast7days."""
    if frame is None or getattr(frame, "empty", True):
        return {}
    wanted = {column.lower(): column for column in columns}
    table: dict[str, dict[str, float]] = {}
    for period, row in frame.iterrows():
        if str(period) not in PERIODS:
            continue
        values = {wanted[str(name).lower()]: number for name, value in row.items()
                  if str(name).lower() in wanted and (number := _number(value)) is not None}
        if values:
            table[str(period)] = values
    return table


def fetch_revision_tables(symbol_or_ticker: Any) -> dict[str, dict[str, Any]]:
    """{"estimates": {period: …}, "revisions": {"trend": {period: …}, "revisions": {period: …}}} from Yahoo, with
    empty dicts for what is missing. Never raises: a table that fails is left out. Network (one request)."""
    ticker = yf.Ticker(symbol_or_ticker) if isinstance(symbol_or_ticker, str) else symbol_or_ticker

    def table(attribute: str, columns: tuple[str, ...]) -> dict[str, dict[str, float]]:
        try:
            return _compact(getattr(ticker, attribute), columns)
        except Exception as exc:  # no analysts, a changed format, no network
            logger.info("estimate_table_unavailable", extra={"symbol": str(getattr(ticker, "ticker", "?")),
                                                             "table": attribute, "error": str(exc)[:200]})
            return {}

    revisions = {"trend": table("eps_trend", TREND_COLUMNS), "revisions": table("eps_revisions", REVISION_COLUMNS)}
    return {"estimates": table("earnings_estimate", ESTIMATE_COLUMNS),
            "revisions": {name: rows for name, rows in revisions.items() if rows}}


def keep_last_tables(tables: dict[str, Any], previous: dict[str, Any], today: date) -> dict[str, Any]:
    """The tables to store, with the day they were read (`tables_at`). When the request brought nothing (Yahoo often
    refuses one of many), the previous snapshot's stay for KEEP_TABLES_DAYS, instead of a day without the factor."""
    if any(tables.values()):
        return {**tables, "tables_at": today.isoformat()}
    read_on = previous.get("tables_at")
    if read_on and date.fromisoformat(read_on) >= today - timedelta(days=KEEP_TABLES_DAYS):
        return {key: previous.get(key) or {} for key in ("estimates", "revisions")} | {"tables_at": read_on}
    return tables
