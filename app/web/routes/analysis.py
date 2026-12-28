from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.i18n import _
from app.db.models import AnalysisRun, CompanyAnalysis
from app.db.session import get_db
from app.services import gemini_quota
from app.services import runtime_settings as rs
from app.services.analysis import diff as report_diff
from app.services.analysis import runs
from app.services.analysis.builder import (
    AnalysisBusyError,
    ReportOptions,
    is_fresh,
    latest_analysis,
    previous_report,
)
from app.services.analysis.facts import format_value as format_fact
from app.services.analysis.store import load_payload
from app.services.analysis.insiders import count_label
from app.services.analysis.sectors import playbook_choices
from app.services.local_llm import loaded_model
from app.web.analysis_views import (
    analysts_view,
    charts_view,
    estimates_view,
    health_view,
    holders_view,
    insiders_view,
    local_time,
    report_view,
    time_ago,
    utc,
    web_view,
)
from app.web.charts import format_metric, format_value
from app.web.queries import reddit_signal
from app.web.routes.ticker import normalize_symbol
from app.web.templating import templates
from app.web.thesis_views import thesis_bar

router = APIRouter()

CHANGES_MAX_AGE_DAYS = 365  # the previous report compared against the new one
RUN_NOTICE_HOURS = 48  # an interrupted / failed / cancelled generation is offered for resuming this long


def _recent(db: Session, limit: int = 15) -> list[dict]:
    rows = db.execute(
        select(CompanyAnalysis.symbol, func.max(CompanyAnalysis.created_at))
        .group_by(CompanyAnalysis.symbol)
        .order_by(func.max(CompanyAnalysis.created_at).desc())
        .limit(limit)
    ).all()
    return [{"symbol": s, "created_at": c} for s, c in rows]


def _generation_options(settings, db: Session) -> dict:
    """Alegerile pentru „Regenerează": cine scrie raportul, căutarea pe internet, profilul de sector, modelul și cheia Gemini.
    Which model LM Studio has loaded is asked by the page after it loads (`/api/analiza/local-model`)."""
    cfg = rs.resolve_gemini_config(db, settings)
    keys = [k for k in rs.list_gemini_keys(db, settings) if k["configured"]]
    return {
        "provider": (settings.REPORT_PROVIDER or "auto").lower(),
        "web": settings.LOCAL_LLM_WEB,
        "has_gemini": cfg.configured,
        "gemini": gemini_quota.status(db, settings),
        "gemini_model": cfg.effective_analysis_model,
        "gemini_models": rs.gemini_model_choices((cfg.model, cfg.research_model)),
        "gemini_key": cfg.key_id,
        "gemini_keys": keys,
        "budgets": {"web": settings.ANALYSIS_WEB_BUDGET_MIN, "report": settings.ANALYSIS_REPORT_BUDGET_MIN,
                    "total": settings.ANALYSIS_TOTAL_BUDGET_MIN},
        "playbooks": playbook_choices(),
    }


@router.get("/api/analiza/local-model")
def analysis_local_model():
    """The chat model loaded in LM Studio (null when the server is stopped or nothing is loaded)."""
    settings = get_settings()
    return JSONResponse({"model": loaded_model(settings.LOCAL_LLM_URL, settings.LOCAL_LLM_MODEL, timeout=1.5)})


@router.get("/analiza", response_class=HTMLResponse)
def analysis_index(request: Request, symbol: str | None = Query(None), db: Session = Depends(get_db)):
    if symbol:
        return RedirectResponse(url=f"/analiza/{normalize_symbol(symbol)}", status_code=303)
    return templates.TemplateResponse(request, "analysis.html", {"symbol": None, "recent": _recent(db),
                                                                 "gen": None})


@router.get("/analiza/{symbol}", response_class=HTMLResponse)
def analysis_page(request: Request, symbol: str, db: Session = Depends(get_db)):
    symbol = normalize_symbol(symbol)
    settings = get_settings()
    row = latest_analysis(db, symbol)
    payload = load_payload(row)
    age_hours = None
    if row:
        age_hours = (datetime.now(tz=timezone.utc) - utc(row.created_at)).total_seconds() / 3600
    report = report_view(payload) if payload else None
    # Raportul nou lipsește (ex. limita zilnică Gemini) → arătăm ultimul raport, verificat față de datele LUI
    report_payload = payload or {}
    report_fallback = None
    if payload and report is None:
        found = previous_report(db, row)
        if found:
            earlier, report_payload = found
            report = report_view(report_payload)
            report_fallback = {"when": local_time(earlier.created_at), "ago": time_ago(earlier.created_at)}
    # what changed since the previous report (ANL-16), only for a new report (not for the fallback)
    changes, changes_when = None, None
    if payload and payload.get("report") and not report_fallback:
        earlier = previous_report(db, row, max_age_days=CHANGES_MAX_AGE_DAYS)
        if earlier:
            changes = report_diff.compare(payload, earlier[1])
            changes_when = local_time(earlier[0].created_at)
    # a generation in progress, or one that stopped after the analysis shown (interrupted / failed / cancelled)
    run = None
    last_run = runs.latest_run(db, symbol)
    if last_run is not None:
        newer = row is None or utc(last_run.created_at) > utc(row.created_at)
        recent = datetime.now(tz=timezone.utc) - utc(last_run.created_at) < timedelta(hours=RUN_NOTICE_HOURS)
        if last_run.status in runs.ACTIVE or (newer and recent and last_run.status in runs.RESUMABLE):
            run = runs.run_view(db, last_run)
    if report:
        strengths = [{"title": s["title"], "detail": s["detail"], "evidence": s["evidence"]} for s in report["strengths"]]
        risks = [{"title": r["title"], "detail": r["detail"], "watch": r["signal"], "evidence": r["evidence"]}
                 for r in report["risks"]]
    else:  # analyses saved before the report existed keep their own top-level lists
        strengths = (payload or {}).get("strengths") or []
        risks = (payload or {}).get("risks") or []
    return templates.TemplateResponse(request, "analysis.html", {
        "symbol": symbol,
        "row": row,
        "thesis": thesis_bar(db, symbol),
        "payload": payload,
        "report": report,
        "report_fallback": report_fallback,
        "report_sources": report_payload.get("report_sources") or [],
        "report_by": {"provider": report_payload.get("report_provider"), "model": report_payload.get("report_model"),
                      "grounded": report_payload.get("report_grounded")}
        if report_payload.get("report_provider") else None,
        # cercetarea nouă se arată și când raportul nou a eșuat (ex. limita de timp a modelului local)
        "web": web_view((payload or {}).get("web_research") or report_payload.get("web_research")),
        "sector_profile": report_payload.get("sector_profile") or (payload or {}).get("sector_profile"),
        "release": report_payload.get("earnings_release"),
        "gen": _generation_options(settings, db),
        "run": run,
        "reddit": reddit_signal(db, symbol),
        "changes": changes,
        "changes_when": changes_when,
        "report_partial": bool(report_payload.get("report_partial")),
        "strengths": strengths,
        "risks": risks,
        # datele verificate trimise modelului pentru raportul afișat (la raportul anterior: cele de atunci)
        "facts": [{**f, "text": format_fact(f, report_payload.get("report_lang") or "en")}
                  for f in report_payload.get("facts") or []],
        "unknown_facts": report_payload.get("report_unknown_facts") or [],
        "repair": report_payload.get("report_repair"),
        "verified_json": json.dumps(report_payload.get("verified_data"), ensure_ascii=False, indent=1)
        if report_payload.get("verified_data") else None,
        "research_reused_when": local_time(payload.get("research_reused_from")) if payload else None,
        "charts": charts_view(payload) if payload else [],
        "estimates": estimates_view(payload) if payload else None,
        "analysts": analysts_view(payload) if payload else None,
        "health": health_view(payload) if payload else None,
        "insiders": insiders_view(payload) if payload else None,
        "holders": holders_view(payload) if payload else None,
        "fmt_metric": format_metric,
        "n_of": count_label,
        "fresh": bool(row and is_fresh(row, settings.ANALYSIS_CACHE_HOURS)),
        "age_hours": age_hours,
        "cache_hours": settings.ANALYSIS_CACHE_HOURS,
        "fmt": format_value,
        "recent": _recent(db),
    })


@router.post("/api/analiza/{symbol}")
def analysis_generate(symbol: str, force: bool = Query(False), provider: str | None = Query(None),
                      web: str | None = Query(None), sector: str | None = Query(None),
                      gemini_model: str | None = Query(None), gemini_key: str | None = Query(None),
                      db: Session = Depends(get_db)):
    """Queues a generation (background run) and answers at once; the page then follows /run.

    provider = auto / local / gemini; web = 1 / 0 (modelul local caută pe internet); sector = cheia profilului;
    gemini_model / gemini_key = optional per-run overrides (key is a safe profile id, never the raw secret).
    Without force, a fresh analysis (ANALYSIS_CACHE_HOURS) is returned instead of generating again."""
    symbol = normalize_symbol(symbol)
    if not force:
        cached = latest_analysis(db, symbol)
        if cached is not None and is_fresh(cached, get_settings().ANALYSIS_CACHE_HOURS):
            return JSONResponse({"status": "ok", "symbol": symbol, "created_at": cached.created_at.isoformat()})
    run = runs.start_run(db, symbol, ReportOptions.parse(provider, web, sector,
                                                         gemini_model=gemini_model, gemini_key=gemini_key))
    view = runs.run_view(db, run)
    if run.status == "failed":  # visible at once only when the queue runs inline (tests)
        return JSONResponse({**view, "status": "error", "error": run.error}, status_code=422)
    return JSONResponse(view, status_code=200 if run.status in runs.FINAL else 202)


def _run_for(db: Session, symbol: str, run_id: int | None) -> AnalysisRun | None:
    if run_id is not None:
        run = db.get(AnalysisRun, run_id)
        return run if run is not None and run.symbol == symbol else None
    return runs.latest_run(db, symbol)


@router.get("/api/analiza/{symbol}/run")
def analysis_run_status(symbol: str, run_id: int | None = Query(None, alias="id"), db: Session = Depends(get_db)):
    """The progress of the latest (or the given) generation of the symbol: status, stages, tokens/s, preview."""
    view = runs.run_view(db, _run_for(db, normalize_symbol(symbol), run_id))
    return JSONResponse(view or {"status": "none"})


@router.post("/api/analiza/{symbol}/run/cancel")
def analysis_run_cancel(symbol: str, run_id: int | None = Query(None, alias="id"), db: Session = Depends(get_db)):
    symbol = normalize_symbol(symbol)
    run = _run_for(db, symbol, run_id) if run_id is not None else runs.active_run(db, symbol)
    if run is None or run.status not in runs.ACTIVE:
        return JSONResponse({"status": "none", "error": _("No generation is running for this symbol.")},
                            status_code=404)
    runs.QUEUE.cancel(run.id, db.get_bind())
    db.expire_all()
    return JSONResponse(runs.run_view(db, db.get(AnalysisRun, run.id)))


def _busy_response() -> JSONResponse:
    return JSONResponse({"status": "busy", "error": _("An analysis for this symbol is already running.")},
                        status_code=409)


@router.post("/api/analiza/{symbol}/run/resume")
def analysis_run_resume(symbol: str, run_id: int | None = Query(None, alias="id"), db: Session = Depends(get_db)):
    symbol = normalize_symbol(symbol)
    if runs.active_run(db, symbol) is not None:
        return _busy_response()
    run = _run_for(db, symbol, run_id)
    if run is None or run.status not in runs.RESUMABLE:
        return JSONResponse({"status": "none", "error": _("There is no interrupted generation to resume.")},
                            status_code=404)
    try:
        run = runs.resume_run(db, run)
    except AnalysisBusyError:  # another request started one since the look above
        return _busy_response()
    return JSONResponse(runs.run_view(db, run), status_code=200 if run.status in runs.FINAL else 202)
