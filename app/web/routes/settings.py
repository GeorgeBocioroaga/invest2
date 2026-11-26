from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.i18n import _
from app.db.session import get_db
from app.services import runtime_settings as rs
from app.web.templating import templates

router = APIRouter()


def mode_options(settings) -> list[dict]:
    """The Reddit sources offered on /settings (OAuth only works with credentials in .env)."""
    return [
        {"value": "arctic", "label": _("Arctic Shift archive (recommended)"), "disabled": False},
        {"value": "oauth", "label": _("Reddit official API (OAuth)") if settings.reddit_oauth_configured
         else _("Reddit official API (OAuth): needs REDDIT_CLIENT_ID/SECRET in .env"),
         "disabled": not settings.reddit_oauth_configured},
        {"value": "public_json", "label": _("Reddit public JSON (blocked by Reddit)"), "disabled": False},
        {"value": "rss", "label": _("Reddit RSS feeds (blocked by Reddit)"), "disabled": False},
    ]


def _current_values(db: Session) -> dict:
    settings = get_settings()
    rs.ensure_subreddits_seeded(db, settings)
    db.flush()
    config = rs.load_scoring_config(db, settings)
    return {
        "subreddits_json": json.dumps(
            [{"subreddit": s.subreddit, "enabled": s.enabled, "weight": s.weight} for s in rs.list_subreddits(db)],
            indent=2,
        ),
        "weights_json": json.dumps(
            {"trend": config.weight_trend, "sentiment": config.weight_sentiment, "fundamental": config.weight_future,
             "momentum": config.weight_momentum},
            indent=2,
        ),
        "microcap": f"{config.microcap_threshold:.0f}",
        "sorts": ",".join(rs.get_reddit_sorts(db, settings)),
        "reddit_mode": rs.get_reddit_mode(db, settings),
        "reddit_modes": mode_options(settings),
    }


@router.get("/settings", response_class=HTMLResponse)
def settings_view(request: Request, db: Session = Depends(get_db)):
    values = _current_values(db)
    db.commit()
    return templates.TemplateResponse(request, "settings.html", {**values, "message": None, "error": None})


def _apply(db: Session, subreddits_json: str, weights_json: str, min_market_cap: str, ingest_sorts: str,
           reddit_source: str = "") -> None:
    try:
        subreddits = json.loads(subreddits_json)
    except ValueError as exc:
        raise ValueError(_("The subreddits JSON is not valid")) from exc
    if not isinstance(subreddits, list):
        raise ValueError(_("Subreddits must be a JSON list"))
    rs.save_subreddits(db, subreddits)

    try:
        weights = json.loads(weights_json)
    except ValueError as exc:
        raise ValueError(_("The weights JSON is not valid")) from exc
    if not isinstance(weights, dict):
        raise ValueError(_("Weights must be a JSON object"))
    try:
        trend = float(weights.get("trend", 0))
        sentiment = float(weights.get("sentiment", 0))
        future = float(weights.get("fundamental", weights.get("future", 0)))
        momentum_weight = float(weights.get("momentum", 0))
    except (TypeError, ValueError) as exc:
        raise ValueError(_("Weights must be numbers")) from exc
    if trend + sentiment + future + momentum_weight <= 0:
        raise ValueError(_("The sum of the weights must be positive"))
    rs.save_scoring_weights(db, trend, sentiment, future, momentum_weight)

    try:
        rs.save_microcap_threshold(db, float(min_market_cap.replace("_", "").replace(",", "")))
    except ValueError as exc:
        raise ValueError(_("The microcap threshold must be a positive number")) from exc

    rs.save_reddit_sorts(db, rs.parse_sorts(ingest_sorts))
    if reddit_source:
        rs.save_reddit_mode(db, reddit_source)


@router.post("/settings", response_class=HTMLResponse)
def settings_post(
    request: Request,
    subreddits_json: str = Form(...),
    weights_json: str = Form(...),
    min_market_cap: str = Form(...),
    ingest_sorts: str = Form(...),
    reddit_source: str = Form(""),
    db: Session = Depends(get_db),
):
    try:
        _apply(db, subreddits_json, weights_json, min_market_cap, ingest_sorts, reddit_source)
        db.commit()
    except ValueError as exc:
        db.rollback()
        return templates.TemplateResponse(request, "settings.html", {
            "subreddits_json": subreddits_json,
            "weights_json": weights_json,
            "microcap": min_market_cap,
            "sorts": ingest_sorts,
            "reddit_mode": reddit_source or rs.get_reddit_mode(db, get_settings()),
            "reddit_modes": mode_options(get_settings()),
            "message": None,
            "error": str(exc),
        }, status_code=400)

    return templates.TemplateResponse(
        request, "settings.html",
        {**_current_values(db), "message": _("Settings saved. They take effect at the next ranking run."), "error": None},
    )
