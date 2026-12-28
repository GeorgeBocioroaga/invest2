from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.i18n import _
from app.db.session import get_db
from app.services import gemini_client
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


def _subreddit_rows(db: Session, settings) -> list[dict]:
    """The saved subreddits plus the ones of SUBREDDITS (.env) not saved yet, as the next ingestion or save will store
    them (rs.ensure_subreddits_seeded). Read only: opening the page must not take the database's write lock."""
    saved = [{"subreddit": s.subreddit, "enabled": s.enabled, "weight": s.weight} for s in rs.list_subreddits(db)]
    known = {row["subreddit"].lower() for row in saved}
    defaults = {name.lower(): name for name in reversed(settings.subreddits_list) if name.lower() not in known}
    return sorted([*saved, *({"subreddit": name, "enabled": True, "weight": 1.0} for name in defaults.values())],
                  key=lambda row: row["subreddit"])


def _current_values(db: Session) -> dict:
    settings = get_settings()
    config = rs.load_scoring_config(db, settings)
    gemini = rs.resolve_gemini_config(db, settings)
    return {
        "subreddits_json": json.dumps(_subreddit_rows(db, settings), indent=2),
        "weights_json": json.dumps(
            {"fundamental": config.weight_future, "revisions": config.weight_revisions,
             "quality": config.weight_quality, "momentum": config.weight_momentum, "insider": config.weight_insider,
             "sentiment": config.weight_sentiment, "trend": config.weight_trend},
            indent=2,
        ),
        "microcap": f"{config.microcap_threshold:.0f}",
        "sorts": ",".join(rs.get_reddit_sorts(db, settings)),
        "reddit_mode": rs.get_reddit_mode(db, settings),
        "reddit_modes": mode_options(settings),
        "gemini_keys": rs.list_gemini_keys(db, settings),
        "gemini_active_key": gemini.key_id,
        "gemini_model": gemini.model,
        "gemini_research_model": gemini.research_model,
        "gemini_models": rs.gemini_model_choices((gemini.model, gemini.research_model)),
    }


@router.get("/settings", response_class=HTMLResponse)
def settings_view(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, "settings.html", {**_current_values(db), "message": None, "error": None})


def _apply(
    db: Session,
    subreddits_json: str,
    weights_json: str,
    min_market_cap: str,
    ingest_sorts: str,
    reddit_source: str = "",
    *,
    gemini_submitted: bool = False,
    gemini_active_key: str = "",
    gemini_model: str = "",
    gemini_research_model: str = "",
    gemini_custom_model: str = "",
    gemini_custom_research_model: str = "",
) -> None:
    try:
        subreddits = json.loads(subreddits_json)
    except ValueError as exc:
        raise ValueError(_("The subreddits JSON is not valid")) from exc
    if not isinstance(subreddits, list):
        raise ValueError(_("Subreddits must be a JSON list"))
    # the defaults shown on the page but not stored yet: one left out of the list is saved as disabled, otherwise the
    # next ingestion would add it back
    rs.ensure_subreddits_seeded(db, get_settings())
    db.flush()
    rs.save_subreddits(db, subreddits)

    try:
        weights = json.loads(weights_json)
    except ValueError as exc:
        raise ValueError(_("The weights JSON is not valid")) from exc
    if not isinstance(weights, dict):
        raise ValueError(_("Weights must be a JSON object"))
    try:
        # a factor left out of the JSON gets 0 (the lists saved before the v2 factors had 3–4 of them)
        values = {name: float(weights.get(name, 0))
                  for name in ("trend", "sentiment", "momentum", "revisions", "quality", "insider")}
        values["future"] = float(weights.get("fundamental", weights.get("future", 0)))
    except (TypeError, ValueError) as exc:
        raise ValueError(_("Weights must be numbers")) from exc
    if sum(values.values()) <= 0:
        raise ValueError(_("The sum of the weights must be positive"))
    rs.save_scoring_weights(db, **values)

    try:
        rs.save_microcap_threshold(db, float(min_market_cap.replace("_", "").replace(",", "")))
    except ValueError as exc:
        raise ValueError(_("The microcap threshold must be a positive number")) from exc

    rs.save_reddit_sorts(db, rs.parse_sorts(ingest_sorts))
    if reddit_source:
        rs.save_reddit_mode(db, reddit_source)
    if gemini_submitted:
        chosen_model = (gemini_custom_model or gemini_model).strip()
        chosen_research = (gemini_custom_research_model or gemini_research_model).strip()
        rs.save_gemini_settings(
            db,
            active_key_id=gemini_active_key or rs.ENV_KEY_ID,
            model=chosen_model,
            research_model=chosen_research,
        )


@router.post("/settings", response_class=HTMLResponse)
def settings_post(
    request: Request,
    subreddits_json: str = Form(...),
    weights_json: str = Form(...),
    min_market_cap: str = Form(...),
    ingest_sorts: str = Form(...),
    reddit_source: str = Form(""),
    gemini_submitted: str = Form(""),
    gemini_active_key: str = Form(""),
    gemini_model: str = Form(""),
    gemini_research_model: str = Form(""),
    gemini_custom_model: str = Form(""),
    gemini_custom_research_model: str = Form(""),
    db: Session = Depends(get_db),
):
    try:
        _apply(
            db, subreddits_json, weights_json, min_market_cap, ingest_sorts, reddit_source,
            gemini_submitted=gemini_submitted == "1",
            gemini_active_key=gemini_active_key,
            gemini_model=gemini_model,
            gemini_research_model=gemini_research_model,
            gemini_custom_model=gemini_custom_model,
            gemini_custom_research_model=gemini_custom_research_model,
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        current = _current_values(db)
        return templates.TemplateResponse(request, "settings.html", {
            **current,
            "subreddits_json": subreddits_json,
            "weights_json": weights_json,
            "microcap": min_market_cap,
            "sorts": ingest_sorts,
            "reddit_mode": reddit_source or current["reddit_mode"],
            "gemini_active_key": gemini_active_key or current["gemini_active_key"],
            "gemini_model": (gemini_custom_model or gemini_model or current["gemini_model"]).strip(),
            "gemini_research_model": (gemini_custom_research_model or gemini_research_model).strip()
            if gemini_submitted == "1" else current["gemini_research_model"],
            "message": None,
            "error": str(exc),
        }, status_code=400)

    return templates.TemplateResponse(
        request, "settings.html",
        {**_current_values(db), "message": _("Settings saved. They take effect at the next ranking run."), "error": None},
    )


@router.post("/settings/weights/reset", response_class=HTMLResponse)
def settings_reset_weights(request: Request, db: Session = Depends(get_db)):
    """Saves the recommended v2 weights, all seven of them; nothing else on the page changes."""
    rs.save_scoring_weights(db, **rs.RECOMMENDED_WEIGHTS)
    db.commit()
    return templates.TemplateResponse(
        request, "settings.html",
        {**_current_values(db), "error": None,
         "message": _("The recommended v2 weights are saved. They take effect at the next ranking run.")},
    )


@router.post("/settings/gemini-keys/add", response_class=HTMLResponse)
def settings_add_gemini_key(
    request: Request,
    label: str = Form(""),
    api_key: str = Form(""),
    activate: str = Form("1"),
    db: Session = Depends(get_db),
):
    try:
        rs.add_gemini_key(db, label, api_key, activate=activate in ("1", "true", "on"))
        db.commit()
    except ValueError as exc:
        db.rollback()
        return templates.TemplateResponse(
            request, "settings.html",
            {**_current_values(db), "message": None, "error": str(exc)},
            status_code=400,
        )
    return templates.TemplateResponse(
        request, "settings.html",
        {**_current_values(db), "message": _("Gemini API key saved."), "error": None},
    )


@router.post("/settings/gemini-keys/delete", response_class=HTMLResponse)
def settings_delete_gemini_key(
    request: Request,
    key_id: str = Form(""),
    db: Session = Depends(get_db),
):
    removed = rs.delete_gemini_key(db, key_id)
    db.commit()
    msg = _("Gemini API key removed.") if removed else None
    err = None if removed else _("Unknown Gemini API key profile")
    return templates.TemplateResponse(
        request, "settings.html",
        {**_current_values(db), "message": msg, "error": err},
        status_code=200 if removed else 400,
    )


@router.get("/api/settings/gemini-models")
def settings_gemini_models(key_id: str | None = Query(None), db: Session = Depends(get_db)):
    """Queries Google's metadata endpoint with the selected API key (no generation quota spent)."""
    cfg = rs.resolve_gemini_config(db, get_settings(), key_id=key_id)
    if not cfg.configured:
        return JSONResponse({"error": _("No Gemini API key is configured. Add one in /settings or .env.")}, status_code=400)
    try:
        models = gemini_client.list_models(cfg.api_key)
    except Exception as exc:
        return JSONResponse({"error": str(exc)[:250]}, status_code=502)
    return JSONResponse({"key_id": cfg.key_id, "models": models})
