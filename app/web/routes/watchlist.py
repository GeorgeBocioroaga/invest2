from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Path, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.core.i18n import _
from app.db.models import InvestmentThesis, WatchlistItem
from app.db.thesis_models import THESIS_STATUSES
from app.db.session import begin_immediate, get_db
from app.services.finance_provider import get_ratios_and_financials, refresh_earnings
from app.services import thesis as desk
from app.services.thesis import ensure_ticker
from app.services.thesis_rules import load_rules, rule_id
from app.services.ticker_validator import verify_ticker
from app.web.routes.ticker import normalize_symbol
from app.web.templating import templates
from app.web.thesis_views import status_labels, thesis_page

router = APIRouter()
logger = logging.getLogger(__name__)


def _warm_ticker(bind, symbol: str) -> None:
    """After a symbol is added: validation + fundamentals + earnings (yfinance), so its pages have data. Runs after
    the answer (FastAPI BackgroundTasks, WP-02: the star answers at once) with a session of its own."""
    with Session(bind=bind, autoflush=False, expire_on_commit=False) as db:
        try:
            valid, _info = verify_ticker(db, symbol)
            if valid:
                get_ratios_and_financials(db, symbol)
                refresh_earnings(db, symbol)
            db.commit()
        except Exception as exc:  # the network must not undo the adding
            db.rollback()
            logger.warning("watchlist_warm_failed", extra={"symbol": symbol, "error": str(exc)})


# Every POST of this file reads and writes inside begin_immediate: two requests sent at once run one after the other, so
# neither overwrites what the other saved nor inserts the same company twice. It commits at the end; an error undoes it.

def _set_active(db: Session, symbol: str, active: bool | None, notes: str | None = None,
                background: BackgroundTasks | None = None) -> WatchlistItem:
    """Follows the company or stops following it; `active=None` turns around what is saved."""
    with begin_immediate(db):
        item = db.get(WatchlistItem, symbol)
        if active is None:
            active = not (item and item.active)
        if item is None:
            ensure_ticker(db, symbol)
            item = WatchlistItem(symbol=symbol, active=active, notes=notes)
            db.add(item)
        else:
            item.active = active
            if notes:
                item.notes = notes
    if active and background is not None:
        background.add_task(_warm_ticker, db.get_bind(), symbol)
    return item


@router.post("/watchlist/toggle", response_class=HTMLResponse)
def watchlist_toggle(request: Request, symbol: str = Form(...), background: BackgroundTasks = None,
                     db: Session = Depends(get_db)):
    symbol = symbol.strip().upper()
    item = _set_active(db, symbol, active=None, background=background)
    return templates.TemplateResponse(
        request, "partials/watchlist_button.html", {"symbol": symbol, "in_watchlist": item.active}
    )


@router.get("/watchlist", response_class=HTMLResponse)
def watchlist(request: Request, status: str = Query(""), db: Session = Depends(get_db)):
    """The Portfolio & Thesis Desk: the active watchlist and every thesis. Database only."""
    chosen = status if status in THESIS_STATUSES else ""
    return templates.TemplateResponse(request, "watchlist.html", {
        "rows": desk.desk_rows(db, status=chosen or None), "status": chosen, "statuses": status_labels()})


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


# ── One company: thesis, rules, decision journal (WP-09) ─────────────────────

@router.get("/watchlist/{symbol}", response_class=HTMLResponse)
def thesis_view(request: Request, symbol: str, db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, "thesis.html", thesis_page(db, normalize_symbol(symbol)))


def _refused(request: Request, db: Session, symbol: str, error: ValueError, submitted: dict) -> HTMLResponse:
    """The page again with the message and everything the user typed: a refused form must not lose a long text."""
    return templates.TemplateResponse(request, "thesis.html", thesis_page(db, symbol, submitted, str(error)),
                                      status_code=400)


def _saved(db: Session, symbol: str, is_new: bool, background: BackgroundTasks, anchor: str) -> RedirectResponse:
    if is_new:  # never seen before: its name, price and earnings dates are fetched after the answer
        background.add_task(_warm_ticker, db.get_bind(), symbol)
    return RedirectResponse(url=f"/watchlist/{symbol}#{anchor}", status_code=303)


@router.post("/watchlist/{symbol}/thesis")
def thesis_save(request: Request, symbol: str, background: BackgroundTasks, action: str = Form("save"),
                status: str = Form(THESIS_STATUSES[0]), conviction: str = Form(""), thesis_summary: str = Form(""),
                bull_case: str = Form(""), bear_case: str = Form(""), invalidation_criteria: str = Form(""),
                target_entry_price: str = Form(""), target_exit_price: str = Form(""), db: Session = Depends(get_db)):
    symbol = normalize_symbol(symbol)
    if action == "delete":
        with begin_immediate(db):
            desk.delete_thesis(db, symbol)
        return RedirectResponse(url="/watchlist", status_code=303)
    form = {"status": status, "conviction": conviction, "thesis_summary": thesis_summary, "bull_case": bull_case,
            "bear_case": bear_case, "invalidation_criteria": invalidation_criteria,
            "target_entry_price": target_entry_price, "target_exit_price": target_exit_price}
    try:
        with begin_immediate(db):
            is_new = ensure_ticker(db, symbol)
            desk.save_thesis(db, symbol, **form)
    except ValueError as exc:
        return _refused(request, db, symbol, exc, {"thesis": form})
    return _saved(db, symbol, is_new, background, "thesis")


@router.post("/watchlist/{symbol}/rules")
def thesis_rules(request: Request, symbol: str, background: BackgroundTasks, action: str = Form("add"),
                 metric_key: str = Form(""), operator: str = Form(""), value: str = Form(""), period: str = Form(""),
                 indicator: str = Form(""), rule: str = Form(""), db: Session = Depends(get_db)):
    """action=add with the fields of a rule; action=delete with `rule`, the id shown on the page."""
    symbol = normalize_symbol(symbol)
    form = {"metric_key": metric_key, "operator": operator, "value": value, "period": period, "indicator": indicator}
    try:
        with begin_immediate(db):
            saved = load_rules(db.get(InvestmentThesis, symbol))
            if action == "delete" and not any(rule_id(r) == rule for r in saved):
                return RedirectResponse(url=f"/watchlist/{symbol}#rules", status_code=303)
            is_new = ensure_ticker(db, symbol)
            desk.save_rules(db, symbol,
                            [r for r in saved if rule_id(r) != rule] if action == "delete" else [*saved, form])
    except ValueError as exc:
        return _refused(request, db, symbol, exc, {"rule": form})
    return _saved(db, symbol, is_new, background, "rules")


@router.post("/watchlist/{symbol}/journal")
def journal_add(request: Request, symbol: str, background: BackgroundTasks, body: str = Form(""),
                entry_type: str = Form("note"), price_at_entry: str = Form(""), db: Session = Depends(get_db)):
    symbol = normalize_symbol(symbol)
    try:
        with begin_immediate(db):
            is_new = ensure_ticker(db, symbol)
            desk.add_journal_entry(db, symbol, entry_type, body, price_at_entry)
    except ValueError as exc:
        return _refused(request, db, symbol, exc, {"journal": {"entry_type": entry_type, "body": body,
                                                               "price_at_entry": price_at_entry}})
    return _saved(db, symbol, is_new, background, "journal")


@router.post("/watchlist/{symbol}/journal/{entry_id}/delete")
def journal_delete(symbol: str, entry_id: int = Path(..., ge=1, le=2**63 - 1), db: Session = Depends(get_db)):
    symbol = normalize_symbol(symbol)
    with begin_immediate(db):
        if not desk.delete_journal_entry(db, symbol, entry_id):
            raise HTTPException(status_code=404, detail=_("Unknown journal entry"))
    return RedirectResponse(url=f"/watchlist/{symbol}#journal", status_code=303)
