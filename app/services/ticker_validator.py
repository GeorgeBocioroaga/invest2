from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import yfinance as yf
from sqlalchemy.orm import Session

from app.db.models import Ticker

logger = logging.getLogger(__name__)


def _fetch_meta(symbol: str) -> dict[str, Any]:
    try:
        ticker = yf.Ticker(symbol)

        fast_info = {}
        try:
            fast_info = ticker.fast_info
            if hasattr(fast_info, "to_dict"):
                fast_info = fast_info.to_dict()
            elif not isinstance(fast_info, dict):
                fast_info = dict(fast_info)
        except Exception:
            fast_info = {}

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


def verify_ticker(db: Session, symbol: str) -> tuple[bool, dict[str, Any]]:
    normalized = symbol.strip().upper()
    now = datetime.now(tz=timezone.utc)

    ticker = db.get(Ticker, normalized)
    if ticker and ticker.is_valid is False:
        return False, {"cached": True}

    meta = _fetch_meta(normalized)
    valid = bool(meta.get("valid"))

    if ticker:
        ticker.is_valid = valid
        ticker.last_seen = now
        if meta.get("company_name"):
            ticker.company_name = meta.get("company_name")
        if meta.get("exchange"):
            ticker.exchange = meta.get("exchange")
        if meta.get("market_cap") is not None:
            ticker.market_cap = meta.get("market_cap")
    else:
        ticker = Ticker(
            symbol=normalized,
            first_seen=now,
            last_seen=now,
            is_valid=valid,
            company_name=meta.get("company_name"),
            exchange=meta.get("exchange"),
            market_cap=meta.get("market_cap"),
        )
        db.merge(ticker)

    return valid, meta
