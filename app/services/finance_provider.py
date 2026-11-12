from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

import yfinance as yf
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import EarningsEvent, FundamentalsSnapshot

logger = logging.getLogger(__name__)


def _to_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


def _snapshot_to_dict(snapshot: FundamentalsSnapshot) -> dict[str, Any]:
    return {
        "pe": snapshot.pe,
        "ps": snapshot.ps,
        "ev_ebitda": snapshot.ev_ebitda,
        "gross_margin": snapshot.gross_margin,
        "operating_margin": snapshot.operating_margin,
        "net_margin": snapshot.net_margin,
        "revenue_growth_yoy": snapshot.revenue_growth_yoy,
        "debt_to_equity": snapshot.debt_to_equity,
        "fcf": snapshot.fcf,
        "roe": snapshot.roe,
        "roa": snapshot.roa,
        "peg": snapshot.peg,
        "current_price": snapshot.current_price,
        "price_change_pct": snapshot.price_change_pct,
        "week_52_high": snapshot.week_52_high,
        "week_52_low": snapshot.week_52_low,
        "forward_pe": snapshot.forward_pe,
        "forward_eps": snapshot.forward_eps,
        "dividend_yield": snapshot.dividend_yield,
        "sector": snapshot.sector,
        "industry": snapshot.industry,
        "earnings_growth": snapshot.earnings_growth,
        "recommendation_mean": snapshot.recommendation_mean,
        "analyst_count": snapshot.analyst_count,
        "target_mean_price": snapshot.target_mean_price,
    }


def _snapshot_fresh(snapshot: FundamentalsSnapshot, now: datetime) -> bool:
    # Treat as stale if forward-looking fields are missing (migration added them later)
    if snapshot.current_price is None or snapshot.earnings_growth is None:
        return False
    if snapshot.notes_json:
        try:
            payload = json.loads(snapshot.notes_json)
            fetched_at = payload.get("fetched_at")
            if fetched_at:
                fetched_dt = datetime.fromisoformat(fetched_at)
                return (now - fetched_dt) < timedelta(hours=24)
        except Exception:
            pass
    return snapshot.as_of_date >= now.date() - timedelta(days=1)


def _get_latest_snapshot(db: Session, symbol: str) -> FundamentalsSnapshot | None:
    return (
        db.execute(
            select(FundamentalsSnapshot)
            .where(FundamentalsSnapshot.symbol == symbol)
            .order_by(FundamentalsSnapshot.as_of_date.desc())
        )
        .scalars()
        .first()
    )


def _store_snapshot(db: Session, symbol: str, metrics: dict[str, Any]) -> FundamentalsSnapshot:
    now = _now()
    snapshot = FundamentalsSnapshot(
        symbol=symbol,
        as_of_date=now.date(),
        pe=metrics.get("pe"),
        ps=metrics.get("ps"),
        ev_ebitda=metrics.get("ev_ebitda"),
        gross_margin=metrics.get("gross_margin"),
        operating_margin=metrics.get("operating_margin"),
        net_margin=metrics.get("net_margin"),
        revenue_growth_yoy=metrics.get("revenue_growth_yoy"),
        debt_to_equity=metrics.get("debt_to_equity"),
        fcf=metrics.get("fcf"),
        roe=metrics.get("roe"),
        roa=metrics.get("roa"),
        peg=metrics.get("peg"),
        notes_json=json.dumps({"fetched_at": now.isoformat(), "source": "yfinance"}),
        current_price=metrics.get("current_price"),
        price_change_pct=metrics.get("price_change_pct"),
        week_52_high=metrics.get("week_52_high"),
        week_52_low=metrics.get("week_52_low"),
        forward_pe=metrics.get("forward_pe"),
        forward_eps=metrics.get("forward_eps"),
        dividend_yield=metrics.get("dividend_yield"),
        sector=metrics.get("sector"),
        industry=metrics.get("industry"),
        earnings_growth=metrics.get("earnings_growth"),
        recommendation_mean=metrics.get("recommendation_mean"),
        analyst_count=metrics.get("analyst_count"),
        target_mean_price=metrics.get("target_mean_price"),
    )
    db.add(snapshot)
    return snapshot


def get_company_profile(symbol: str) -> dict[str, Any]:
    try:
        ticker = yf.Ticker(symbol)
        info = ticker.get_info() or {}
        return {
            "symbol": symbol,
            "short_name": info.get("shortName"),
            "long_name": info.get("longName"),
            "sector": info.get("sector"),
            "industry": info.get("industry"),
            "website": info.get("website"),
            "country": info.get("country"),
            "market_cap": _to_float(info.get("marketCap")),
            "employees": info.get("fullTimeEmployees"),
        }
    except Exception as exc:
        logger.warning("company_profile_failed", extra={"symbol": symbol, "error": str(exc)})
        return {"symbol": symbol}


def get_ratios_and_financials(db: Session, symbol: str) -> dict[str, Any]:
    now = _now()
    latest = _get_latest_snapshot(db, symbol)
    if latest and _snapshot_fresh(latest, now):
        return _snapshot_to_dict(latest)

    metrics: dict[str, Any] = {
        "pe": None,
        "ps": None,
        "ev_ebitda": None,
        "gross_margin": None,
        "operating_margin": None,
        "net_margin": None,
        "revenue_growth_yoy": None,
        "debt_to_equity": None,
        "fcf": None,
        "roe": None,
        "roa": None,
        "peg": None,
        "current_price": None,
        "price_change_pct": None,
        "week_52_high": None,
        "week_52_low": None,
        "forward_pe": None,
        "forward_eps": None,
        "dividend_yield": None,
        "sector": None,
        "industry": None,
    }

    try:
        ticker = yf.Ticker(symbol)
        info = ticker.get_info() or {}
        metrics.update(
            {
                "pe": _to_float(info.get("trailingPE")),
                "ps": _to_float(info.get("priceToSalesTrailing12Months")),
                "ev_ebitda": _to_float(info.get("enterpriseToEbitda")),
                "gross_margin": _to_float(info.get("grossMargins")),
                "operating_margin": _to_float(info.get("operatingMargins")),
                "net_margin": _to_float(info.get("profitMargins")),
                "revenue_growth_yoy": _to_float(info.get("revenueGrowth")),
                "debt_to_equity": _to_float(info.get("debtToEquity")),
                "fcf": _to_float(info.get("freeCashflow")),
                "roe": _to_float(info.get("returnOnEquity")),
                "roa": _to_float(info.get("returnOnAssets")),
                "peg": _to_float(info.get("pegRatio")),
                "current_price": _to_float(info.get("regularMarketPrice") or info.get("currentPrice")),
                "price_change_pct": _to_float(info.get("regularMarketChangePercent")),
                "week_52_high": _to_float(info.get("fiftyTwoWeekHigh")),
                "week_52_low": _to_float(info.get("fiftyTwoWeekLow")),
                "forward_pe": _to_float(info.get("forwardPE")),
                "forward_eps": _to_float(info.get("forwardEps")),
                "dividend_yield": _to_float(info.get("dividendYield")),
                "sector": info.get("sector"),
                "industry": info.get("industry"),
                "earnings_growth": _to_float(info.get("earningsGrowth")),
                "recommendation_mean": _to_float(info.get("recommendationMean")),
                "analyst_count": info.get("numberOfAnalystOpinions"),
                "target_mean_price": _to_float(info.get("targetMeanPrice")),
            }
        )
    except Exception as exc:
        logger.warning("fundamentals_failed", extra={"symbol": symbol, "error": str(exc)})

    _store_snapshot(db, symbol, metrics)
    return metrics


def get_earnings_calendar(db: Session, symbol: str) -> list[dict[str, Any]]:
    try:
        ticker = yf.Ticker(symbol)
        events: list[dict[str, Any]] = []

        try:
            dates = ticker.get_earnings_dates(limit=4)
            if dates is not None:
                for _, row in dates.iterrows():
                    event_date = row.get("Earnings Date")
                    if hasattr(event_date, "date"):
                        event_date = event_date.date()
                    events.append(
                        {
                            "earnings_date": event_date,
                            "eps_estimate": _to_float(row.get("EPS Estimate")),
                            "eps_reported": _to_float(row.get("Reported EPS")),
                            "revenue_estimate": _to_float(row.get("Revenue Estimate")),
                            "revenue_reported": _to_float(row.get("Revenue Actual")),
                        }
                    )
        except Exception:
            calendar = getattr(ticker, "calendar", None)
            if calendar is not None and not calendar.empty:
                earnings_date = calendar.loc["Earnings Date"].iloc[0]
                if hasattr(earnings_date, "date"):
                    earnings_date = earnings_date.date()
                events.append({"earnings_date": earnings_date})

        for event in events:
            if isinstance(event.get("earnings_date"), date):
                db.add(
                    EarningsEvent(
                        symbol=symbol,
                        earnings_date=event["earnings_date"],
                        eps_estimate=event.get("eps_estimate"),
                        eps_reported=event.get("eps_reported"),
                        revenue_estimate=event.get("revenue_estimate"),
                        revenue_reported=event.get("revenue_reported"),
                    )
                )

        return events
    except Exception as exc:
        logger.warning("earnings_calendar_failed", extra={"symbol": symbol, "error": str(exc)})
        return []


def get_analyst_forecast(symbol: str) -> dict[str, Any]:
    try:
        ticker = yf.Ticker(symbol)
        info = ticker.get_info() or {}
        return {
            "target_mean": _to_float(info.get("targetMeanPrice")),
            "target_high": _to_float(info.get("targetHighPrice")),
            "target_low": _to_float(info.get("targetLowPrice")),
            "recommendation_mean": _to_float(info.get("recommendationMean")),
            "recommendation_key": info.get("recommendationKey"),
            "analyst_count": info.get("numberOfAnalystOpinions"),
        }
    except Exception as exc:
        logger.warning("analyst_forecast_failed", extra={"symbol": symbol, "error": str(exc)})
        return {}
