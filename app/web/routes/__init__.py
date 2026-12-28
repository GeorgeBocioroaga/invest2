from fastapi import APIRouter

from app.web.routes import admin, alerts, analysis, calendar, dashboard, lmstudio, pages, settings, ticker, watchlist

router = APIRouter()
for module in (dashboard, ticker, analysis, lmstudio, watchlist, alerts, calendar, settings, pages, admin):
    router.include_router(module.router)
