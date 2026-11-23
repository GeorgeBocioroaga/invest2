from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.i18n import _
from app.db import kv
from app.db.models import AnalysisRun, RedditAttention, SocialComment, SocialPost, Ticker, TickerMention
from app.db.session import db_health, get_db
from app.services import gemini_quota
from app.services.coverage import daily_coverage
from app.services.runtime_settings import get_reddit_mode
from app.services.analysis import quality, runs
from app.tasks.jobs import JOBS, JobBusyError, last_run, run_job
from app.web.templating import templates

router = APIRouter()

# Nume vechi ale endpoint-urilor, păstrate pentru scripturile existente
JOB_ALIASES = {"rank": "ranking"}


@router.get("/health")
def health():
    ok = db_health()
    return JSONResponse({"status": "ok" if ok else "degraded", "db": "ok" if ok else "error"},
                        status_code=200 if ok else 503)


@router.get("/metrics")
def metrics():
    if not get_settings().METRICS_ENABLED:
        return Response(status_code=404)
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@router.get("/api/status/summary")
def status_summary(db: Session = Depends(get_db)):
    """The data status shown in the sidebar of every page: the newest ApeWisdom snapshot, whether the Reddit feeds
    answer, and the last 30 days with data. Database only."""
    coverage = daily_coverage(db)
    ape = db.execute(select(func.max(RedditAttention.fetched_at), func.max(RedditAttention.date))).first()
    ape_count = db.scalar(select(func.count()).select_from(RedditAttention).where(RedditAttention.date == ape[1])) if ape and ape[1] else 0
    reddit = (last_run(db, "reddit") or {}).get("stats") or {}
    ingest = reddit.get("ingest") or {}
    blocked = bool(ingest) and not ingest.get("subreddits_ok") and bool(ingest.get("rate_limited") or ingest.get("errors"))
    newest_post = coverage["newest_post"]
    mode = get_reddit_mode(db, get_settings())
    return JSONResponse({
        "ape": {"fetched_at": ape[0].isoformat() if ape and ape[0] else None, "count": ape_count} if ape and ape[0] else None,
        "reddit": {"blocked": blocked, "mode": mode, "last_post": newest_post.isoformat() if newest_post else None},
        "days": [bool(d["posts"] or d["ape"]) for d in coverage["days"]],
        "covered": sum(1 for d in coverage["days"] if d["posts"] or d["ape"]),
    })


@router.get("/admin/status", response_class=HTMLResponse)
def admin_status(request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    counts = {
        "posts": db.scalar(select(func.count()).select_from(SocialPost)),
        "comments": db.scalar(select(func.count()).select_from(SocialComment)),
        "mentions": db.scalar(select(func.count()).select_from(TickerMention)),
        "valid_tickers": db.scalar(select(func.count()).select_from(Ticker).where(Ticker.is_valid.is_(True))),
    }
    jobs = [{"name": name, "description": spec.description, "last": last_run(db, name)} for name, spec in JOBS.items()]
    return templates.TemplateResponse(request, "admin_status.html", {
        "ingest_mode": get_reddit_mode(db, settings),
        "oauth_configured": settings.reddit_oauth_configured,
        "errors_429": kv.get_json(db, "reddit_errors:429") or {"count": 0},
        "errors_403": kv.get_json(db, "reddit_errors:403") or {"count": 0},
        "counts": counts,
        "jobs": jobs,
        "gemini": gemini_quota.status(db, settings),
        "analysis_runs": [runs.run_view(db, r) for r in db.execute(
            select(AnalysisRun).order_by(AnalysisRun.created_at.desc()).limit(10)).scalars().all()],
        "quality": quality_view(db),
        "coverage": daily_coverage(db),
    })


def quality_view(db: Session) -> dict:
    """The reference set (Q-01): the latest saved report of each ticker, its figures by state."""
    table = quality.reference_table(db)
    return {"rows": table, "summary": quality.summary(table), "target": quality.RED_TARGET}


@router.post("/admin/{job}/now")
def run_now(job: str, request: Request):
    name = JOB_ALIASES.get(job, job)
    if name not in JOBS:
        raise HTTPException(status_code=404, detail=_("Unknown job. Available: %(jobs)s", jobs=", ".join(JOBS)))
    from_browser = "text/html" in request.headers.get("accept", "")
    try:
        result = run_job(name, raise_if_busy=True)
    except JobBusyError:
        if from_browser:
            return RedirectResponse(url="/admin/status", status_code=303)
        return JSONResponse({"status": "busy", "job": name}, status_code=409)
    if from_browser:  # butonul din /admin/status
        return RedirectResponse(url="/admin/status", status_code=303)
    return JSONResponse({"job": name, **result}, status_code=200 if result["status"] == "ok" else 500)
