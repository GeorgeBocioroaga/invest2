from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Ticker, WatchlistItem
from app.db.session import get_db
from app.services.finance_provider import get_ratios_and_financials, refresh_earnings
from app.services.ticker_validator import verify_ticker
from app.web.templating import templates

router = APIRouter()
logger = logging.getLogger(__name__)


def _warm_ticker(bind, symbol: str) -> None:
    """After a symbol is added: validation + fundamentals + earnings (yfinance), so its pages have data. Runs after
    the answer (FastAPI BackgroundTasks, WP-02: the star answers at once) with a session of its own."""
    with Session(bind=bind, autoflush=False, expire_on_commit=False) as db:
        try:
            valid, _ = verify_ticker(db, symbol)
            if valid:
                get_ratios_and_financials(db, symbol)
                refresh_earnings(db, symbol)
            db.commit()
        except Exception as exc:  # the network must not undo the adding
            db.rollback()
            logger.warning("watchlist_warm_failed", extra={"symbol": symbol, "error": str(exc)})


def _ensure_ticker(db: Session, symbol: str) -> None:
    """A watchlist row references tickers (foreign keys are enforced): a symbol the app has never seen gets a row
    marked not valid and never checked (last_seen empty), which the next validation fills in."""
    if db.get(Ticker, symbol) is None:
        db.add(Ticker(symbol=symbol, is_valid=False))
        db.flush()


def _set_active(db: Session, symbol: str, active: bool, notes: str | None = None,
                background: BackgroundTasks | None = None) -> WatchlistItem:
    item = db.get(WatchlistItem, symbol)
    if item is None:
        _ensure_ticker(db, symbol)
        item = WatchlistItem(symbol=symbol, active=active, notes=notes)
        db.add(item)
    else:
        item.active = active
        if notes:
            item.notes = notes
    db.commit()
    if active and background is not None:
        background.add_task(_warm_ticker, db.get_bind(), symbol)
    return item


@router.post("/watchlist/toggle", response_class=HTMLResponse)
def watchlist_toggle(request: Request, symbol: str = Form(...), background: BackgroundTasks = None,
                     db: Session = Depends(get_db)):
    symbol = symbol.strip().upper()
    current = db.get(WatchlistItem, symbol)
    item = _set_active(db, symbol, active=not (current and current.active), background=background)
    return templates.TemplateResponse(
        request, "partials/watchlist_button.html", {"symbol": symbol, "in_watchlist": item.active}
    )


@router.get("/watchlist", response_class=HTMLResponse)
def watchlist(request: Request, db: Session = Depends(get_db)):
    items = db.execute(
        select(WatchlistItem).where(WatchlistItem.active.is_(True)).order_by(WatchlistItem.symbol)
    ).scalars().all()
    return templates.TemplateResponse(request, "watchlist.html", {"items": items})


@router.post("/watchlist")
def watchlist_post(
    symbol: str = Form(...),
    notes: str | None = Form(None),
    action: str = Form("add"),
    background: BackgroundTasks = None,
    db: Session = Depends(get_db),
):
    _set_active(db, symbol.strip().upper(), active=(action != "remove"), notes=notes, background=background)
    return RedirectResponse(url="/watchlist", status_code=303)
