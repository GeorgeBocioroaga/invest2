from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.backtest import ALL_HORIZONS, compute_performance
from app.services.evaluation import evaluate_by_date, ic_decay
from app.services.history_backtest import cached as history_cached
from app.services.price_factors import cached as factors_cached
from app.web.templating import templates

router = APIRouter()


@router.get("/performance", response_class=HTMLResponse)
def performance(request: Request, db: Session = Depends(get_db), horizon: int = Query(30)):
    if horizon not in ALL_HORIZONS:
        horizon = 30
    return templates.TemplateResponse(request, "performance.html", {
        "horizon": horizon, "horizons": ALL_HORIZONS,
        "perf": compute_performance(db, horizon=horizon),
        "evaluation": evaluate_by_date(db, horizon),
        "decay": ic_decay(db),
        # the historical backtest on the Arctic Shift archive, computed by the CLI (only read here)
        "history": history_cached(db),
        # the price factors over 10 years (python -m app.cli price-factors; only read here)
        "factors": factors_cached(db),
    })


@router.get("/disclaimer", response_class=HTMLResponse)
def disclaimer(request: Request):
    return templates.TemplateResponse(request, "disclaimer.html", {})
