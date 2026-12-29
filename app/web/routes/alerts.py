"""The alert center (/alerts, WP-09): reading is database only; the scan itself runs as the job "alerts"."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.core.i18n import _
from app.db.models import MarketAlert
from app.db.session import get_db
from app.services import alerts
from app.services.reddit_attention import SYMBOL_RE
from app.tasks.jobs import last_run
from app.web.routes.admin import job_running
from app.web.templating import templates
from app.web.thesis_views import alert_view, alerts_by_day, category_labels, severity_labels

router = APIRouter()
MAX_ROW_ID = 2**63 - 1  # a larger number cannot be a row id in SQLite


@router.get("/alerts", response_class=HTMLResponse)
def alerts_page(request: Request, severity: str = Query(""), category: str = Query(""), symbol: str = Query(""),
                unread: str = Query(""), db: Session = Depends(get_db)):
    """The alerts not dismissed, newest first. unread=1: only the ones not read; anything else: all."""
    symbol = symbol.strip().upper()
    wanted = symbol if SYMBOL_RE.match(symbol) else ""
    rows, total = alerts.list_alerts(db, severity=severity, category=category, symbol=wanted, unread=unread == "1")
    return templates.TemplateResponse(request, "alerts.html", {
        "days": alerts_by_day(rows), "shown": len(rows), "total": total, "unread_total": alerts.unread_count(db),
        "filters": {"severity": severity, "category": category, "symbol": wanted, "unread": unread == "1"},
        "filtered": bool(severity or category or wanted or unread == "1"),
        "severities": severity_labels(), "categories": category_labels(),
        "last": last_run(db, "alerts"), "running": job_running("alerts"),
    })


def _answer(request: Request, db: Session, alert: MarketAlert | None = None) -> Response:
    """HTMX gets the changed row (or nothing) and the new unread count for the sidebar; a plain form goes back."""
    if request.headers.get("hx-request") != "true":
        return RedirectResponse(url="/alerts", status_code=303)
    headers = {"HX-Trigger": json.dumps({"alerts-changed": {"unread": alerts.unread_count(db)}})}
    if alert is None or alert.dismissed_at is not None:
        return HTMLResponse("", headers=headers)
    return templates.TemplateResponse(request, "partials/alert_row.html", {"a": alert_view(alert)}, headers=headers)


def _found(alert: MarketAlert | None) -> MarketAlert:
    if alert is None:
        raise HTTPException(status_code=404, detail=_("Unknown alert"))
    return alert


@router.post("/alerts/read-all")
def alerts_read_all(request: Request, db: Session = Depends(get_db)):
    alerts.mark_all_read(db)
    db.commit()
    return _answer(request, db)


@router.post("/alerts/{alert_id}/read")
def alert_read(request: Request, alert_id: int = Path(..., ge=1, le=MAX_ROW_ID), db: Session = Depends(get_db)):
    alert = _found(alerts.mark_read(db, alert_id))
    db.commit()
    return _answer(request, db, alert)


@router.post("/alerts/{alert_id}/dismiss")
def alert_dismiss(request: Request, alert_id: int = Path(..., ge=1, le=MAX_ROW_ID), db: Session = Depends(get_db)):
    alert = _found(alerts.dismiss(db, alert_id))
    db.commit()
    return _answer(request, db, alert)
