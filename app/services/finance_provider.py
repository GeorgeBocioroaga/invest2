"""Date financiare din yfinance, cu cache în DB și în memorie.

Reguli:
- `fetch_info()` este SINGURUL loc care cheamă `yf.Ticker(...).get_info()`; rezultatul
  e ținut în memorie 1h, ca validatorul, fundamentalele și pagina de ticker să nu
  facă fiecare propriul apel de rețea.
- Fundamentalele se stochează într-un singur snapshot per (simbol, zi). Un snapshot
  e „proaspăt" 24h după `fetched_at`, chiar dacă unele câmpuri lipsesc (altfel
  acțiunile fără date analyst s-ar re-descărca la fiecare ranking).
- Câmpurile fără coloană proprie stau în `notes_json`: "extra" (din `info`), "estimates" și "revisions" (tabelele EPS
  ale analiștilor); vezi `fundamentals_extra.py`.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any

import yfinance as yf
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import EarningsEvent, FundamentalsSnapshot
from app.services.fundamentals_extra import extra_fields, fetch_revision_tables, keep_last_tables

logger = logging.getLogger(__name__)

INFO_TTL_SECONDS = 3600
PRICE_HISTORY_TTL_SECONDS = 3600
FUNDAMENTALS_MAX_AGE = timedelta(hours=24)

_cache_lock = threading.Lock()
_info_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_history_cache: dict[tuple[str, str], tuple[float, dict[str, list]]] = {}

# Câmpuri stocate în coloane dedicate: cheie metrică → cheie yfinance
_INFO_FIELDS: dict[str, str] = {
    "pe": "trailingPE",
    "ps": "priceToSalesTrailing12Months",
    "ev_ebitda": "enterpriseToEbitda",
    "gross_margin": "grossMargins",
    "operating_margin": "operatingMargins",
    "net_margin": "profitMargins",
    "revenue_growth_yoy": "revenueGrowth",
    "debt_to_equity": "debtToEquity",
    "fcf": "freeCashflow",
    "roe": "returnOnEquity",
    "roa": "returnOnAssets",
    "peg": "pegRatio",
    "price_change_pct": "regularMarketChangePercent",
    "week_52_high": "fiftyTwoWeekHigh",
    "week_52_low": "fiftyTwoWeekLow",
    "forward_pe": "forwardPE",
    "forward_eps": "forwardEps",
    "dividend_yield": "dividendYield",
    "earnings_growth": "earningsGrowth",
    "recommendation_mean": "recommendationMean",
    "target_mean_price": "targetMeanPrice",
}
_TEXT_FIELDS = {"sector": "sector", "industry": "industry"}
_NOTES_KEYS = ("extra", "estimates", "revisions", "tables_at")  # the dicts kept in notes_json


def _to_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        result = float(value)
    except (TypeError, ValueError):
        return None
    return None if result != result else result  # NaN → None


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


def clear_caches() -> None:
    with _cache_lock:
        _info_cache.clear()
        _history_cache.clear()


# ── Apeluri de rețea (cu cache) ──────────────────────────────────────────────

def fetch_info(symbol: str, ttl_seconds: int = INFO_TTL_SECONDS) -> dict[str, Any]:
    """`get_info()` din yfinance cu cache în memorie. Ridică excepția dacă rețeaua pică."""
    symbol = symbol.strip().upper()
    now = time.monotonic()
    with _cache_lock:
        cached = _info_cache.get(symbol)
        if cached and now - cached[0] < ttl_seconds:
            return cached[1]
    info = yf.Ticker(symbol).get_info() or {}
    with _cache_lock:
        _info_cache[symbol] = (now, info)
    return info


def fetch_price_history(symbol: str, period: str = "30d") -> dict[str, list]:
    """Prețuri de închidere pentru grafic, cache 1h. Nu ridică excepții."""
    key = (symbol.strip().upper(), period)
    now = time.monotonic()
    with _cache_lock:
        cached = _history_cache.get(key)
        if cached and now - cached[0] < PRICE_HISTORY_TTL_SECONDS:
            return cached[1]
    result: dict[str, list] = {"dates": [], "prices": []}
    try:
        hist = yf.Ticker(key[0]).history(period=period)
        if hist is not None and not hist.empty:
            # a day without a closing price (NaN) is left out: it breaks the charts and is not valid JSON
            rows = [(d, float(p)) for d, p in zip(hist.index, hist["Close"].tolist()) if p == p and p is not None]
            result = {
                "dates": [d.strftime("%Y-%m-%d") for d, _ in rows],
                "prices": [round(p, 2) for _, p in rows],
            }
    except Exception as exc:
        logger.warning("price_history_failed", extra={"symbol": key[0], "error": str(exc)})
        return result  # nu cache-uim eșecurile
    with _cache_lock:
        _history_cache[key] = (now, result)
    return result


def fetch_price_histories(symbols: list[str], period: str = "1mo") -> dict[str, dict[str, list]]:
    """Closing prices of several symbols (the dashboard's sparklines): the cached ones from the 1-hour cache, the
    others in ONE yfinance download. Never raises; a symbol without data gets empty lists."""
    wanted = list(dict.fromkeys(s.strip().upper() for s in symbols if s and s.strip()))
    now = time.monotonic()
    result: dict[str, dict[str, list]] = {}
    missing: list[str] = []
    with _cache_lock:
        for symbol in wanted:
            cached = _history_cache.get((symbol, period))
            if cached and now - cached[0] < PRICE_HISTORY_TTL_SECONDS:
                result[symbol] = cached[1]
            else:
                missing.append(symbol)
    if missing:
        try:
            frame = yf.download(" ".join(missing), period=period, group_by="ticker", progress=False,
                                auto_adjust=False, threads=True)
        except Exception as exc:
            logger.warning("price_histories_failed", extra={"symbols": len(missing), "error": str(exc)})
            frame = None
        for symbol in missing:
            series = None
            try:
                if frame is not None and not frame.empty:
                    columns = frame.columns
                    block = frame[symbol] if columns.nlevels > 1 and symbol in columns.get_level_values(0) else frame
                    series = block["Close"].dropna()
                    if hasattr(series, "columns"):  # a single symbol can still come with a column level
                        series = series.iloc[:, 0]
            except (KeyError, IndexError, TypeError):
                series = None
            if series is None or series.empty:
                result[symbol] = {"dates": [], "prices": []}
                continue
            data = {"dates": [d.strftime("%Y-%m-%d") for d in series.index],
                    "prices": [round(float(p), 2) for p in series.tolist()]}
            result[symbol] = data
            with _cache_lock:
                _history_cache[(symbol, period)] = (now, data)
    return result


# ── Fundamentale ─────────────────────────────────────────────────────────────

def metrics_from_info(info: dict[str, Any]) -> dict[str, Any]:
    metrics: dict[str, Any] = {key: _to_float(info.get(src)) for key, src in _INFO_FIELDS.items()}
    if metrics["peg"] is None:  # often missing from Yahoo's answer, while the trailing one is filled in
        metrics["peg"] = _to_float(info.get("trailingPegRatio"))
    metrics["current_price"] = _to_float(info.get("regularMarketPrice") or info.get("currentPrice"))
    analyst_count = info.get("numberOfAnalystOpinions")
    metrics["analyst_count"] = int(analyst_count) if isinstance(analyst_count, (int, float)) else None
    for key, src in _TEXT_FIELDS.items():
        metrics[key] = info.get(src)
    metrics["extra"] = extra_fields(info)
    return metrics


def _snapshot_notes(snapshot: FundamentalsSnapshot) -> dict[str, Any]:
    if not snapshot.notes_json:
        return {}
    try:
        payload = json.loads(snapshot.notes_json)
        return payload if isinstance(payload, dict) else {}
    except ValueError:
        return {}


def snapshot_to_dict(snapshot: FundamentalsSnapshot) -> dict[str, Any]:
    data: dict[str, Any] = {key: getattr(snapshot, key) for key in _INFO_FIELDS}
    data["current_price"] = snapshot.current_price
    data["analyst_count"] = snapshot.analyst_count
    for key in _TEXT_FIELDS:
        data[key] = getattr(snapshot, key)
    notes = _snapshot_notes(snapshot)
    for key in _NOTES_KEYS:  # {} on the snapshots made before the key existed
        data[key] = notes.get(key) or {}
    return data


def snapshot_fetched_at(snapshot: FundamentalsSnapshot) -> datetime | None:
    fetched_at = _snapshot_notes(snapshot).get("fetched_at")
    if not fetched_at:
        return None
    try:
        dt = datetime.fromisoformat(fetched_at)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def is_snapshot_fresh(snapshot: FundamentalsSnapshot, now: datetime | None = None,
                      max_age: timedelta = FUNDAMENTALS_MAX_AGE) -> bool:
    now = now or _now()
    fetched = snapshot_fetched_at(snapshot)
    if fetched is not None:
        return now - fetched < max_age
    return snapshot.as_of_date >= now.date() - timedelta(days=1)


def latest_snapshot(db: Session, symbol: str) -> FundamentalsSnapshot | None:
    return db.execute(
        select(FundamentalsSnapshot)
        .where(FundamentalsSnapshot.symbol == symbol)
        .order_by(FundamentalsSnapshot.as_of_date.desc(), FundamentalsSnapshot.id.desc())
        .limit(1)
    ).scalars().first()


def _store_snapshot(db: Session, symbol: str, metrics: dict[str, Any], existing: FundamentalsSnapshot | None) -> FundamentalsSnapshot:
    now = _now()
    snapshot = existing if (existing is not None and existing.as_of_date == now.date()) else None
    if snapshot is None:
        snapshot = FundamentalsSnapshot(symbol=symbol, as_of_date=now.date())
        db.add(snapshot)
    for key in list(_INFO_FIELDS) + list(_TEXT_FIELDS) + ["current_price", "analyst_count"]:
        setattr(snapshot, key, metrics.get(key))
    snapshot.notes_json = json.dumps(
        {"fetched_at": now.isoformat(), "source": "yfinance", **{key: metrics.get(key) or {} for key in _NOTES_KEYS}},
        default=str,
    )
    db.flush()  # sesiunea are autoflush=False: următorul latest_snapshot() trebuie să-l vadă
    return snapshot


def get_ratios_and_financials(db: Session, symbol: str, allow_fetch: bool = True) -> dict[str, Any]:
    """Fundamentale pentru simbol: din snapshot dacă e proaspăt, altfel din yfinance.

    Cu `allow_fetch=False` nu face apeluri de rețea (pentru pagini web) și întoarce
    ultimul snapshot, oricât de vechi, sau {} dacă nu există niciunul.
    """
    symbol = symbol.strip().upper()
    latest = latest_snapshot(db, symbol)
    if latest is not None and (not allow_fetch or is_snapshot_fresh(latest)):
        return snapshot_to_dict(latest)
    if not allow_fetch:
        return {}

    try:
        info = fetch_info(symbol)
    except Exception as exc:
        logger.warning("fundamentals_failed", extra={"symbol": symbol, "error": str(exc)})
        # Nu suprascriem un snapshot bun cu unul gol din cauza unei erori de rețea
        return snapshot_to_dict(latest) if latest is not None else {}

    previous = snapshot_to_dict(latest) if latest is not None else {}
    metrics = {**metrics_from_info(info),
               **keep_last_tables(fetch_revision_tables(symbol), previous, _now().date())}
    _store_snapshot(db, symbol, metrics, latest)
    return metrics


def analyst_forecast(fundamentals: dict[str, Any] | None) -> dict[str, Any]:
    """Prognoza analiștilor din dict-ul de fundamentale (fără rețea)."""
    if not fundamentals:
        return {}
    extra = fundamentals.get("extra") or {}
    return {
        "target_mean": fundamentals.get("target_mean_price"),
        "target_high": _to_float(extra.get("target_high_price")),
        "target_low": _to_float(extra.get("target_low_price")),
        "recommendation_mean": fundamentals.get("recommendation_mean"),
        "recommendation_key": extra.get("recommendation_key"),
        "analyst_count": fundamentals.get("analyst_count"),
    }


# ── Earnings ─────────────────────────────────────────────────────────────────

def _fetch_earnings_events(symbol: str) -> list[dict[str, Any]]:
    ticker = yf.Ticker(symbol)
    events: list[dict[str, Any]] = []
    try:
        dates = ticker.get_earnings_dates(limit=8)
    except Exception as exc:
        logger.info("earnings_dates_unavailable", extra={"symbol": symbol, "error": str(exc)})
        dates = None

    if dates is not None and not getattr(dates, "empty", True):
        for idx, row in dates.iterrows():
            event_date = idx.date() if hasattr(idx, "date") else None
            if event_date is None:
                continue
            events.append({
                "earnings_date": event_date,
                "eps_estimate": _to_float(row.get("EPS Estimate")),
                "eps_reported": _to_float(row.get("Reported EPS")),
                "revenue_estimate": None,
                "revenue_reported": None,
            })
        return events

    # Fallback: calendarul (doar data următoare + estimări)
    try:
        cal = ticker.calendar
    except Exception:
        cal = None
    if isinstance(cal, dict):
        for event_date in cal.get("Earnings Date") or []:
            if isinstance(event_date, datetime):
                event_date = event_date.date()
            if isinstance(event_date, date):
                events.append({
                    "earnings_date": event_date,
                    "eps_estimate": _to_float(cal.get("Earnings Average")),
                    "eps_reported": None,
                    "revenue_estimate": _to_float(cal.get("Revenue Average")),
                    "revenue_reported": None,
                })
    return events


def refresh_earnings(db: Session, symbol: str) -> int:
    """Descarcă evenimentele earnings și face upsert pe (simbol, dată). Întoarce nr. de evenimente."""
    symbol = symbol.strip().upper()
    try:
        events = _fetch_earnings_events(symbol)
    except Exception as exc:
        logger.warning("earnings_calendar_failed", extra={"symbol": symbol, "error": str(exc)})
        return 0

    existing = {
        e.earnings_date: e
        for e in db.execute(select(EarningsEvent).where(EarningsEvent.symbol == symbol)).scalars().all()
    }
    for event in events:
        row = existing.get(event["earnings_date"])
        if row is None:
            row = EarningsEvent(symbol=symbol, earnings_date=event["earnings_date"])
            db.add(row)
            existing[event["earnings_date"]] = row
        for key in ("eps_estimate", "eps_reported", "revenue_estimate", "revenue_reported"):
            if event.get(key) is not None:
                setattr(row, key, event[key])
        row.updated_at = _now()
    db.flush()
    return len(events)


def get_earnings(db: Session, symbol: str, limit: int = 8) -> list[EarningsEvent]:
    return list(db.execute(
        select(EarningsEvent)
        .where(EarningsEvent.symbol == symbol)
        .order_by(EarningsEvent.earnings_date.desc())
        .limit(limit)
    ).scalars().all())
