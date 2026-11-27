from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.backtest import compute_performance
from app.services.evaluation import BASES, evaluate_by_date, ic_decay
from app.services.history_backtest import cached as history_cached
from app.services.price_factors import cached as factors_cached
from app.web.templating import templates

router = APIRouter()


@router.get("/performance", response_class=HTMLResponse)
def performance(request: Request, db: Session = Depends(get_db), horizon: int = Query(30),
                basis: str = Query("calendar")):
    """`basis`: the horizons in calendar days (the +7 / +30 columns) or in trading days on SPY's calendar (WP-03)."""
    if basis not in BASES:
        basis = "calendar"
    horizons = BASES[basis]
    if horizon not in horizons:
        horizon = 30 if basis == "calendar" else 20
    return templates.TemplateResponse(request, "performance.html", {
        "horizon": horizon, "horizons": horizons, "basis": basis,
        "perf": compute_performance(db, horizon=horizon, basis=basis),
        "evaluation": evaluate_by_date(db, horizon, basis=basis),
        "decay": ic_decay(db, basis=basis),
        # the historical backtest on the Arctic Shift archive, computed by the CLI (only read here)
        "history": history_cached(db),
        # the price factors over 10 years (python -m app.cli price-factors; only read here)
        "factors": factors_cached(db),
    })


@router.get("/disclaimer", response_class=HTMLResponse)
def disclaimer(request: Request):
    return templates.TemplateResponse(request, "disclaimer.html", {})
