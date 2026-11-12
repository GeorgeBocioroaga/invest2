from __future__ import annotations

import logging
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

import yfinance as yf
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Ticker

logger = logging.getLogger(__name__)

_VALID_QUOTE_TYPES = {"EQUITY", "ETF", "MUTUALFUND", "INDEX", "FUTURE", "CURRENCY", "CRYPTOCURRENCY"}


@lru_cache(maxsize=2048)
def _fetch_meta(symbol: str) -> dict[str, Any]:
    try:
        ticker = yf.Ticker(symbol)

        info = {}
        try:
            info = ticker.get_info() or {}
        except Exception:
            info = {}

        quote_type = info.get("quoteType", "")
        if info and quote_type in _VALID_QUOTE_TYPES:
            price = info.get("regularMarketPrice") or info.get("currentPrice") or info.get("previousClose")
            if price:
                # Respinge penny stocks si micro-caps extreme
                if float(price) < 0.50:
                    return {"valid": False, "company_name": None, "exchange": None, "market_cap": None, "current_price": None, "sector": None}
                market_cap = info.get("marketCap")
                if market_cap is not None and float(market_cap) < 50_000_000:  # sub $50M
                    return {"valid": False, "company_name": None, "exchange": None, "market_cap": None, "current_price": None, "sector": None}
                # Respinge OTC/Pink Sheets — pastreaza doar exchange-uri majore
                exchange = info.get("exchange", "")
                MAJOR_EXCHANGES = {"NYQ", "NMS", "NGM", "NCM", "NYSEArca", "BATS", "TSX", "LSE", "XETRA", "ASX"}
                if exchange and exchange not in MAJOR_EXCHANGES and quote_type == "EQUITY":
                    return {"valid": False, "company_name": None, "exchange": None, "market_cap": None, "current_price": None, "sector": None}
                return {
                    "valid": True,
                    "company_name": info.get("shortName") or info.get("longName"),
                    "exchange": info.get("exchange") or info.get("fullExchangeName"),
                    "market_cap": info.get("marketCap"),
                    "current_price": float(price),
                    "sector": info.get("sector"),
                }

        history = ticker.history(period="5d")
        if history is not None and not history.empty and len(history) >= 2:
            return {"valid": True, "company_name": info.get("shortName"), "exchange": info.get("exchange"), "market_cap": info.get("marketCap"), "current_price": None, "sector": info.get("sector")}

    except Exception as exc:
        logger.debug("yfinance_lookup_failed", extra={"ticker": symbol, "error": str(exc)})

    return {"valid": False, "company_name": None, "exchange": None, "market_cap": None, "current_price": None, "sector": None}


def verify_ticker(db: Session, symbol: str) -> tuple[bool, dict[str, Any]]:
    normalized = symbol.strip().upper()
    now = datetime.now(tz=timezone.utc)

    ticker = db.get(Ticker, normalized)
    if ticker is not None and ticker.is_valid is False:
        return False, {"cached": True}

    meta = _fetch_meta(normalized)
    valid = bool(meta.get("valid"))

    if ticker is not None:
        ticker.is_valid = valid
        ticker.last_seen = now
        if meta.get("company_name"):
            ticker.company_name = meta["company_name"]
        if meta.get("exchange"):
            ticker.exchange = meta["exchange"]
        if meta.get("market_cap") is not None:
            ticker.market_cap = meta["market_cap"]
        if meta.get("current_price") is not None:
            ticker.current_price = meta["current_price"]
        if meta.get("sector"):
            ticker.sector = meta["sector"]
    else:
        new_ticker = Ticker(
            symbol=normalized,
            first_seen=now,
            last_seen=now,
            is_valid=valid,
            company_name=meta.get("company_name"),
            exchange=meta.get("exchange"),
            market_cap=meta.get("market_cap"),
            current_price=meta.get("current_price"),
            sector=meta.get("sector"),
        )
        try:
            db.add(new_ticker)
            db.flush()
        except IntegrityError:
            db.rollback()
            existing = db.get(Ticker, normalized)
            if existing:
                existing.is_valid = valid
                existing.last_seen = now

    return valid, meta
