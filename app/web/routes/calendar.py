from __future__ import annotations

import calendar as pycalendar
import json
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import EarningsEvent
from app.db.session import get_db
from app.services.finance_provider import analyst_forecast, latest_snapshot, snapshot_to_dict
from app.web.queries import active_watchlist_symbols
from app.web.templating import templates

router = APIRouter()


def _month_start(month: str | None) -> date:
    now = datetime.now(tz=timezone.utc)
    if month:
        try:
            year, mon = (int(x) for x in month.split("-"))
            return date(year, mon, 1)
        except ValueError:
            pass
    return date(now.year, now.month, 1)


@router.get("/calendar", response_class=HTMLResponse)
def calendar_view(request: Request, db: Session = Depends(get_db), month: str | None = None):
    current = _month_start(month)
    next_month = (current.replace(day=28) + timedelta(days=4)).replace(day=1)
    prev_month = (current - timedelta(days=1)).replace(day=1)

    symbols = active_watchlist_symbols(db)
    events = []
    if symbols:
        events = db.execute(
            select(EarningsEvent)
            .where(
                EarningsEvent.symbol.in_(symbols),
                EarningsEvent.earnings_date >= current,
                EarningsEvent.earnings_date < next_month,
            )
            .order_by(EarningsEvent.earnings_date)
        ).scalars().all()

    forecasts: dict[str, dict] = {}
    events_by_date: dict[str, list[dict]] = {}
    for event in events:
        if event.symbol not in forecasts:
            snap = latest_snapshot(db, event.symbol)
            forecasts[event.symbol] = analyst_forecast(snapshot_to_dict(snap) if snap else None)
        events_by_date.setdefault(event.earnings_date.isoformat(), []).append({
            "symbol": event.symbol,
            "eps_estimate": event.eps_estimate,
            "eps_reported": event.eps_reported,
            "revenue_estimate": event.revenue_estimate,
            "revenue_reported": event.revenue_reported,
            "forecast": forecasts[event.symbol],
        })

    return templates.TemplateResponse(
        request,
        "calendar.html",
        {
            "current": current,
            "prev_month": prev_month.isoformat()[:7],
            "next_month": next_month.isoformat()[:7],
            "weeks": pycalendar.monthcalendar(current.year, current.month),
            "events_by_date": json.dumps(events_by_date),
        },
    )
