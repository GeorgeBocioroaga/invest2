from __future__ import annotations

import logging
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

import yfinance as yf
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.metrics import (
    FINANCE_REFRESH_ERRORS,
    FINANCE_REFRESH_RUNS,
    FINANCE_TICKERS_REFRESHED,
    LAST_FINANCE_REFRESH_TS,
)
from app.db.models import Ticker

logger = logging.getLogger(__name__)


def _normalize_symbol(symbol: str) -> str:
    return symbol.strip().upper()


def _extract_fast_info(ticker: yf.Ticker) -> dict[str, Any]:
    try:
        fast_info = ticker.fast_info
        if hasattr(fast_info, "to_dict"):
            return fast_info.to_dict()
        if isinstance(fast_info, dict):
            return fast_info
        return dict(fast_info)
    except Exception:
        return {}


def _fetch_ticker_data(symbol: str) -> dict[str, Any]:
    try:
        ticker = yf.Ticker(symbol)

        fast_info = _extract_fast_info(ticker)
        if fast_info:
            return {
                "valid": True,
                "company_name": None,
                "exchange": fast_info.get("exchange") or fast_info.get("fullExchangeName"),
                "market_cap": fast_info.get("market_cap") or fast_info.get("marketCap"),
            }

        info = {}
        try:
            info = ticker.get_info() or {}
        except Exception:
            info = {}

        if info:
            return {
                "valid": True,
                "company_name": info.get("shortName") or info.get("longName"),
                "exchange": info.get("exchange") or info.get("fullExchangeName"),
                "market_cap": info.get("marketCap"),
            }

        history = ticker.history(period="1d")
        if history is not None and not history.empty:
            return {"valid": True, "company_name": None, "exchange": None, "market_cap": None}

    except Exception as exc:
        logger.warning("yfinance_lookup_failed", extra={"ticker": symbol, "error": str(exc)})

    return {"valid": False, "company_name": None, "exchange": None, "market_cap": None}


@lru_cache(maxsize=1024)
def lookup_ticker_cached(symbol: str) -> dict[str, Any]:
    return _fetch_ticker_data(_normalize_symbol(symbol))


def validate_ticker(symbol: str) -> bool:
    data = lookup_ticker_cached(symbol)
    return bool(data.get("valid"))


def refresh_tickers(db: Session) -> None:
    FINANCE_REFRESH_RUNS.inc()
    refreshed = 0
    now = datetime.now(tz=timezone.utc)
    try:
        tickers = db.execute(select(Ticker)).scalars().all()
        for ticker in tickers:
            data = _fetch_ticker_data(ticker.symbol)
            ticker.is_valid = bool(data.get("valid"))
            if data.get("company_name"):
                ticker.company_name = data.get("company_name")
            if data.get("exchange"):
                ticker.exchange = data.get("exchange")
            if data.get("market_cap") is not None:
                ticker.market_cap = data.get("market_cap")
            ticker.last_seen = ticker.last_seen or now
            refreshed += 1
        db.commit()
        FINANCE_TICKERS_REFRESHED.inc(refreshed)
        LAST_FINANCE_REFRESH_TS.set(datetime.now(tz=timezone.utc).timestamp())
    except Exception as exc:
        FINANCE_REFRESH_ERRORS.inc()
        logger.error("finance_refresh_failed", extra={"error": str(exc)})
        db.rollback()
