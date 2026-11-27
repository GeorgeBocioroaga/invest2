from __future__ import annotations

import json
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.i18n import _
from app.db.models import SocialPost, Ticker, TickerMention
from app.db.session import get_db
from app.services.finance_provider import (
    analyst_forecast,
    fetch_price_history,
    get_earnings,
    get_ratios_and_financials,
    latest_snapshot,
    snapshot_to_dict,
)
from app.services.gemini_summarizer import summarize_post
from app.services import runtime_settings as rs
from app.web.queries import chart_series, latest_score, parse_explanation, posts_for_symbol
from app.web.templating import templates

router = APIRouter()

SYMBOL_RE = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")


def normalize_symbol(symbol: str) -> str:
    normalized = symbol.strip().upper()
    if not SYMBOL_RE.match(normalized):
        raise HTTPException(status_code=404, detail=_("Invalid symbol"))
    return normalized


@router.get("/ticker/{symbol}", response_class=HTMLResponse)
def ticker_detail(request: Request, symbol: str, db: Session = Depends(get_db)):
    symbol = normalize_symbol(symbol)
    ticker = db.get(Ticker, symbol)
    snapshot = latest_score(db, symbol)

    fundamentals = latest_snapshot(db, symbol)
    # First visit to a ticker without data: the page asks for them after it loads (no network call while rendering)
    fundamentals_missing = fundamentals is None and ticker is not None and bool(ticker.is_valid)

    return templates.TemplateResponse(
        request,
        "ticker.html",
        {
            "symbol": symbol,
            "ticker": ticker,
            "snapshot": snapshot,
            "explanation": parse_explanation(snapshot) or None,
            "fundamentals": fundamentals,
            "fundamentals_missing": fundamentals_missing,
            "forecast": analyst_forecast(snapshot_to_dict(fundamentals) if fundamentals else None),
            "earnings": get_earnings(db, symbol),
            "posts": posts_for_symbol(db, symbol),
            "charts": json.dumps(chart_series(db, symbol)),
        },
    )


@router.get("/api/ticker/{symbol}/price-history")
def price_history(symbol: str):
    """Closing prices for the 30-day chart (yfinance, cached 1 h); the ticker page asks for them after it loads."""
    return JSONResponse(fetch_price_history(normalize_symbol(symbol)))


@router.post("/api/ticker/{symbol}/fundamentals")
def load_fundamentals(symbol: str, db: Session = Depends(get_db)):
    """First visit to a ticker without fundamentals: one fetch, then they come from the cache."""
    symbol = normalize_symbol(symbol)
    ticker = db.get(Ticker, symbol)
    if ticker is None or not ticker.is_valid:
        return JSONResponse({"ok": False}, status_code=404)
    if latest_snapshot(db, symbol) is None:
        get_ratios_and_financials(db, symbol)
        db.commit()
    return JSONResponse({"ok": latest_snapshot(db, symbol) is not None})


@router.post("/api/post/{source_id}/summarize")
def summarize(source_id: str, db: Session = Depends(get_db)):
    post = db.get(SocialPost, source_id)
    if post is None:
        return JSONResponse({"error": _("The post does not exist in the database.")}, status_code=404)
    cfg = rs.resolve_gemini_config(db, get_settings())
    if not cfg.configured:
        return JSONResponse({"error": _("No Gemini API key is configured. Add one in /settings or .env.")}, status_code=503)

    symbols = db.execute(
        select(TickerMention.symbol).where(TickerMention.post_source_id == source_id).distinct()
    ).scalars().all()
    result = summarize_post(db, post, ", ".join(symbols) or "the stock", cfg.api_key, cfg.model)
    return JSONResponse(result, status_code=200 if "summary" in result else 502)
