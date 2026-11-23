from fastapi import APIRouter

from app.web.routes import admin, analysis, calendar, dashboard, lmstudio, pages, settings, ticker, watchlist

router = APIRouter()
for module in (dashboard, ticker, analysis, lmstudio, watchlist, calendar, settings, pages, admin):
    router.include_router(module.router)
