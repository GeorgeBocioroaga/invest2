"""Validarea simbolurilor extrase din text, cu cache în tabela `tickers`.

Reguli de validitate (toate trebuie îndeplinite):
- quoteType EQUITY sau ETF
- listat pe o bursă americană majoră (NYSE, Nasdaq, NYSE American, NYSE Arca, Cboe)
- preț ≥ $0.50
- pentru acțiuni: market cap ≥ $50M

Cache:
- valid, verificat în ultimele 24h → nu se mai face apel de rețea
- invalid → re-verificat abia după 30 de zile
- eroare de rețea / răspuns gol → NU se marchează invalid (se reîncearcă data viitoare)
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Ticker
from app.services.finance_provider import fetch_info

logger = logging.getLogger(__name__)

VALID_QUOTE_TYPES = {"EQUITY", "ETF"}
# Coduri de bursă așa cum le întoarce yfinance
MAJOR_US_EXCHANGES = {"NYQ", "NMS", "NGM", "NCM", "ASE", "PCX", "BTS"}
MIN_PRICE = 0.50
MIN_MARKET_CAP = 50_000_000

VALID_RECHECK = timedelta(hours=24)
INVALID_RECHECK = timedelta(days=30)
# Simbolurile pentru care yfinance nu a dat un răspuns util nu se re-interoghează 6h (timestamp + motiv)
FAILED_LOOKUP_TTL_SECONDS = 6 * 3600
_failed_lookups: dict[str, tuple[float, str] | float] = {}


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def evaluate_info(info: dict[str, Any]) -> tuple[bool | None, dict[str, Any], str]:
    """Aplică regulile pe răspunsul yfinance.

    Întoarce (valid, meta, motiv). `valid=None` înseamnă „nu se poate decide"
    (răspuns gol) — nu trebuie persistat ca invalid.
    """
    if not info:
        return None, {}, "empty_info"

    quote_type = str(info.get("quoteType") or "").upper()
    exchange = info.get("exchange") or ""
    price = info.get("regularMarketPrice") or info.get("currentPrice") or info.get("previousClose")
    market_cap = info.get("marketCap")
    meta = {
        "company_name": info.get("shortName") or info.get("longName"),
        "exchange": exchange or None,
        "market_cap": float(market_cap) if isinstance(market_cap, (int, float)) else None,
        "current_price": float(price) if isinstance(price, (int, float)) else None,
        "sector": info.get("sector"),
        "quote_type": quote_type or None,
    }

    if quote_type not in VALID_QUOTE_TYPES:
        return False, meta, f"quote_type:{quote_type or 'none'}"
    if exchange not in MAJOR_US_EXCHANGES:
        return False, meta, f"exchange:{exchange or 'none'}"
    if meta["current_price"] is None or meta["current_price"] < MIN_PRICE:
        return False, meta, "price"
    if quote_type == "EQUITY" and meta["market_cap"] is not None and meta["market_cap"] < MIN_MARKET_CAP:
        return False, meta, "market_cap"
    if not meta["company_name"]:
        return False, meta, "no_name"
    return True, meta, "ok"


def _apply_meta(ticker: Ticker, meta: dict[str, Any]) -> None:
    for field in ("company_name", "exchange", "market_cap", "current_price", "sector"):
        if meta.get(field) is not None:
            setattr(ticker, field, meta[field])


def _recent_failure_reason(symbol: str) -> str | None:
    entry = _failed_lookups.get(symbol)
    if entry is None:
        return None
    if isinstance(entry, tuple):
        ts, reason = entry
    else:
        ts, reason = float(entry), ""
    if time.monotonic() - ts < FAILED_LOOKUP_TTL_SECONDS:
        return reason
    return None


def _recently_failed(symbol: str) -> bool:
    return _recent_failure_reason(symbol) is not None


def verify_ticker(db: Session, symbol: str, force: bool = False,
                  invalidate_on_failure: bool = False) -> tuple[bool, dict[str, Any]]:
    """Verifică un simbol. `invalidate_on_failure` marchează invalid și când yfinance
    nu răspunde util (folosit la re-validarea tickerelor suspecte)."""
    normalized = symbol.strip().upper()
    now = datetime.now(tz=timezone.utc)
    ticker = db.get(Ticker, normalized)
    known_good = bool(ticker and ticker.is_valid and ticker.company_name)

    if ticker is not None and not force:
        last_checked = _as_utc(ticker.last_seen)
        if ticker.is_valid is False and last_checked and now - last_checked < INVALID_RECHECK:
            return False, {"cached": True}
        if known_good and last_checked and now - last_checked < VALID_RECHECK:
            return True, {"cached": True}
    if not force and not known_good:
        prev_reason = _recent_failure_reason(normalized)
        if prev_reason is not None:
            meta_out: dict[str, Any] = {"cached_failure": True}
            if prev_reason:
                meta_out["reason"] = prev_reason
            return False, meta_out

    reason = ""
    try:
        info = fetch_info(normalized)
        valid, meta, reason = evaluate_info(info)
    except Exception as exc:
        logger.info("ticker_lookup_failed", extra={"ticker": normalized, "error": str(exc)})
        valid, meta, reason = None, {}, f"error:{exc}"[:200]

    if valid is None:
        # Răspuns inutilizabil: de obicei simbol inexistent, uneori eroare de rețea.
        _failed_lookups[normalized] = (time.monotonic(), reason)
        if not invalidate_on_failure:
            return known_good, {"reason": reason}
        valid = False

    if ticker is None:
        ticker = Ticker(symbol=normalized, first_seen=now)
        db.add(ticker)
    ticker.is_valid = valid
    ticker.last_seen = now
    if valid:
        _apply_meta(ticker, meta)
    db.flush()
    return valid, {**meta, "reason": reason}


def revalidate_tickers(db: Session, only_suspicious: bool = True) -> dict[str, int]:
    """Re-verifică tickerele marcate valide cu regulile actuale.

    `only_suspicious=True` → doar cele fără nume de companie (acceptate în trecut de
    fallback-ul permisiv pe istoric de preț, ex. IRA, NOT, FAQ).
    """
    query = select(Ticker).where(Ticker.is_valid.is_(True))
    if only_suspicious:
        query = query.where(Ticker.company_name.is_(None))
    tickers = db.execute(query).scalars().all()
    stats = {"checked": 0, "invalidated": 0}
    for ticker in tickers:
        valid, _ = verify_ticker(db, ticker.symbol, force=True, invalidate_on_failure=only_suspicious)
        db.commit()  # commit per ticker: apelul yfinance următor nu ține lock-ul de scriere
        stats["checked"] += 1
        if not valid and ticker.is_valid is False:
            stats["invalidated"] += 1
    return stats
