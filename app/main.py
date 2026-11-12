from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db.session import SessionLocal, db_health, init_db
from app.tasks.scheduler import shutdown_scheduler, start_scheduler
from app.services.aggregations import compute_daily_aggs, process_posts
from app.services.backtest import run_backtest_cycle
from app.services.ranking import rank_all
from app.services.reddit_ingest import ingest_all_subreddits
from app.web.routes import router as web_router

settings = get_settings()
setup_logging(settings.LOG_LEVEL)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    start_scheduler(app)
    yield
    shutdown_scheduler(app)


app = FastAPI(title=settings.APP_NAME, lifespan=lifespan)
app.add_middleware(ProxyHeadersMiddleware, trusted_hosts="*")

app.mount(
    "/static",
    StaticFiles(directory=str(Path(__file__).resolve().parent / "web" / "static")),
    name="static",
)
app.include_router(web_router)


@app.get("/health")
def health():
    db_ok = db_health()
    return JSONResponse({"status": "ok", "db": "ok" if db_ok else "error"})


@app.get("/metrics")
def metrics():
    if not settings.METRICS_ENABLED:
        return Response(status_code=404)
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/admin/ingest/now")
def ingest_now():
    with SessionLocal() as db:
        stats = ingest_all_subreddits(db, settings)
    return JSONResponse({"status": "ok", "stats": stats})


@app.post("/admin/process/now")
def process_now():
    with SessionLocal() as db:
        stats_posts = process_posts(db, settings)
        stats_aggs = compute_daily_aggs(db)
        db.commit()
    return JSONResponse({"status": "ok", "posts": stats_posts, "aggregations": stats_aggs})


@app.post("/admin/rank/now")
def rank_now():
    with SessionLocal() as db:
        results = rank_all(db, settings)
    return JSONResponse({"status": "ok", "ranked": len(results)})


@app.post("/admin/backtest/now")
def backtest_now():
    with SessionLocal() as db:
        stats = run_backtest_cycle(db)
    return JSONResponse({"status": "ok", "stats": stats})
