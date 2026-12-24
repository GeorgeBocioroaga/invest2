from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db.session import init_db
from app.services import gemini_quota
from app.services.analysis import runs as analysis_runs
from app.tasks.scheduler import shutdown_scheduler, start_scheduler
from app.web.language import LanguageMiddleware
from app.web.language import router as language_router
from app.web.routes import router as web_router
from app.web.security import LOCAL_NAMES, SameOriginMiddleware
from app.web.templating import STATIC_DIR

settings = get_settings()
setup_logging(settings.LOG_LEVEL)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    gemini_quota.install()  # counts every Gemini request (daily limit shown in the UI)
    analysis_runs.QUEUE.recover()  # running → interrupted (resumable), queued → back in the queue
    start_scheduler(app)
    yield
    analysis_runs.QUEUE.shutdown()  # cancel the running step at once; never wait for a long generation
    shutdown_scheduler(app)


app = FastAPI(title=settings.APP_NAME, lifespan=lifespan)
app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=settings.trusted_proxy_hosts)
# limba fiecărei cereri (cookie „lang", implicit DEFAULT_LANGUAGE = engleza)
app.add_middleware(LanguageMiddleware, default=settings.DEFAULT_LANGUAGE)
# a POST from another site open in the same browser is refused (no login: this is the app's CSRF protection)
app.add_middleware(SameOriginMiddleware, local_names=LOCAL_NAMES + tuple(settings.extra_local_hosts))
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.include_router(web_router)
app.include_router(language_router)
