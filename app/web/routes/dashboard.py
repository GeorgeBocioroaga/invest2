from __future__ import annotations

import csv
import io
import re

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db
from app.services import runtime_settings as rs
from app.services.finance_provider import fetch_price_histories
from app.services.coverage import STALE_HOURS, latest_post_age_hours
from app.services.movers import compute_movers
from app.web.queries import DEFAULT_PERIOD, PERIODS, period_days, scoreboard, scoreboard_position, scoreboard_row
from app.web.dashboard_views import detail_context, weight_percents
from app.web.routes.ticker import SYMBOL_RE, normalize_symbol
from app.web.templating import templates

router = APIRouter()


_SUFFIX_RE = re.compile(r",?\s+(Inc\.?|Corporation|Corp\.?|Holdings?\s+N\.V\..*|Limited|LIMITED|plc|Group\s+N\.V\.|N\.V\.|"
                        r"Ltd\.?|S\.A\.)$", re.IGNORECASE)


def short_name(name: str | None) -> str:
    """"Advanced Micro Devices, Inc." → "Advanced Micro Devices"; "ASML Holding N.V. - New York Re" → "ASML"."""
    text = re.sub(r"\s+-\s+New York.*$", "", (name or "").strip())
    return _SUFFIX_RE.sub("", text).strip(" ,")


def _board(db: Session, period: str, min_mentions: int, source: str) -> tuple[str, list[dict]]:
    if period not in PERIODS:
        period = DEFAULT_PERIOD
    rows = scoreboard(db, days=period_days(period), min_mentions=min_mentions, source=source)
    for row in rows:
        row["short_name"] = short_name(row.get("company_name")) or row["symbol"]
    return period, rows


def _selected(rows: list[dict], symbol: str | None) -> tuple[str | None, dict | None, int | None]:
    wanted = (symbol or "").strip().upper()
    for i, row in enumerate(rows, 1):
        if row["symbol"] == wanted:
            return wanted, row, i
    if wanted and SYMBOL_RE.match(wanted):
        return wanted, None, None
    return (rows[0]["symbol"], rows[0], 1) if rows else (None, None, None)


@router.get("/", response_class=HTMLResponse)
def dashboard(
    request: Request,
    db: Session = Depends(get_db),
    period: str = Query(DEFAULT_PERIOD),
    min_mentions: int = Query(1, ge=0),
    source: str = Query("all"),
    s: str | None = Query(None),
):
    """The console: the ranking on the left, the selected company (?s=) beside it."""
    period, rows = _board(db, period, min_mentions, source)
    age = latest_post_age_hours(db)
    # the newest Reddit data is old (the app was stopped, or the sources refuse): the ranking rests on old data
    stale_days = round(age / 24) if age is not None and age > STALE_HOURS else None
    symbol, row, position = _selected(rows, s)
    weights = rs.load_scoring_config(db, get_settings()).weights
    return templates.TemplateResponse(
        request,
        "index.html",
        {"rows": rows, "period": period, "min_mentions": min_mentions, "source": source, "stale_days": stale_days,
         "selected": symbol, "detail": detail_context(db, symbol, row, position) if symbol else None,
         "weights": weight_percents(weights), "periods": PERIODS},
    )


@router.get("/api/dashboard/detail/{symbol}", response_class=HTMLResponse)
def dashboard_detail(
    request: Request,
    symbol: str,
    db: Session = Depends(get_db),
    period: str = Query(DEFAULT_PERIOD),
    min_mentions: int = Query(1, ge=0),
    source: str = Query("all"),
    pos: int | None = Query(None, ge=1),
):
    """The selected company's panel (HTML), when another row is chosen: the data of that symbol only (WP-02, F-09;
    the arrow keys ask for it on every row). `pos`: its place in the list the page shows."""
    symbol = normalize_symbol(symbol)
    days = period_days(period if period in PERIODS else DEFAULT_PERIOD)
    row = scoreboard_row(db, symbol, days=days, min_mentions=min_mentions, source=source)
    if row is not None:
        row["short_name"] = short_name(row.get("company_name")) or symbol
    position = (pos or scoreboard_position(db, days, row.get("total_score"))) if row is not None else None
    return templates.TemplateResponse(request, "partials/dashboard/detail.html",
                                      {"d": detail_context(db, symbol, row, position)})


@router.get("/api/prices")
def prices(symbols: str = Query(""), period: str = Query("1mo")):
    """Closing prices of up to 60 symbols (the sparklines and the chart), from the cache or one yfinance download."""
    wanted = [x for x in (part.strip().upper() for part in symbols.split(",")) if SYMBOL_RE.match(x)][:60]
    if period not in ("1mo", "3mo", "6mo", "1y"):
        period = "1mo"
    data = fetch_price_histories(wanted, period) if wanted else {}
    return JSONResponse({symbol: data.get(symbol, {}).get("prices", []) for symbol in wanted})


@router.get("/api/movers")
def api_movers(
    window: int = Query(24, ge=1, le=168),
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    return JSONResponse(compute_movers(db, window_hours=window, limit=limit))


CSV_COLUMNS = (
    "symbol", "company_name", "total_score", "trend_score", "sentiment_score", "fundamental_score", "momentum_score",
    "revision_score", "quality_score", "insider_score", "mentions", "current_price", "upside_pct", "data_coverage", "sector", "ape_mentions",
)


@router.get("/export.csv")
def export_csv(
    db: Session = Depends(get_db),
    period: str = Query(DEFAULT_PERIOD),
    min_mentions: int = Query(1, ge=0),
    source: str = Query("all"),
):
    if period not in PERIODS:
        period = DEFAULT_PERIOD
    rows = scoreboard(db, days=period_days(period), min_mentions=min_mentions, source=source)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([*CSV_COLUMNS, "link"])
    for row in rows:
        writer.writerow([*(row.get(col) for col in CSV_COLUMNS), f"/ticker/{row['symbol']}"])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="invest2_{period}.csv"'},
    )
