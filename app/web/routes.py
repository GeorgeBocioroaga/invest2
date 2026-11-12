from __future__ import annotations

import calendar
import csv
import io
import json
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import (
    EarningsEvent,
    FundamentalsSnapshot,
    ScoreSnapshot,
    SettingsKV,
    SocialPost,
    SubredditConfig,
    Ticker,
    TickerDailyAgg,
    TickerMention,
    WatchlistItem,
)
from app.db.session import get_db
from app.services.finance_provider import (
    get_analyst_forecast,
    get_earnings_calendar,
    get_company_profile,
    get_ratios_and_financials,
)
from app.services.backtest import compute_performance
from app.services.movers import compute_movers
from app.services.ticker_validator import verify_ticker

router = APIRouter()
templates = Jinja2Templates(directory="app/web/templates")


def _sentiment_label(value: float | None) -> str:
    if value is None:
        return "neutral"
    if value >= 0.05:
        return "positive"
    if value <= -0.05:
        return "negative"
    return "neutral"


def _load_kv(db: Session, key: str) -> dict | None:
    row = db.get(SettingsKV, key)
    if not row:
        return None
    try:
        return json.loads(row.value)
    except Exception:
        return {"value": row.value}


def _get_kv_value(db: Session, key: str, default):
    row = db.get(SettingsKV, key)
    if not row or row.value is None:
        return default
    return row.value


def _scoreboard(db: Session, days: int, min_mentions: int, source: str) -> list[dict]:
    now = datetime.now(tz=timezone.utc)
    since_dt = now - timedelta(days=days)
    since_date = since_dt.date()

    subq = (
        select(
            ScoreSnapshot.symbol,
            func.max(ScoreSnapshot.as_of_ts).label("max_ts"),
        )
        .where(ScoreSnapshot.as_of_ts >= since_dt)
        .group_by(ScoreSnapshot.symbol)
        .subquery()
    )

    snapshots = (
        db.execute(
            select(ScoreSnapshot)
            .join(
                subq,
                and_(
                    ScoreSnapshot.symbol == subq.c.symbol,
                    ScoreSnapshot.as_of_ts == subq.c.max_ts,
                ),
            )
        )
        .scalars()
        .all()
    )

    mentions_map = {
        row[0]: int(row[1])
        for row in db.execute(
            select(TickerDailyAgg.symbol, func.sum(TickerDailyAgg.mentions_count))
            .where(TickerDailyAgg.date >= since_date)
            .group_by(TickerDailyAgg.symbol)
        ).all()
    }

    source_symbols: set[str] | None = None
    if source and source != "all":
        source_symbols = {
            row[0]
            for row in db.execute(
                select(TickerMention.symbol)
                .where(
                    TickerMention.source == source,
                    TickerMention.created_utc >= since_dt,
                )
                .distinct()
            ).all()
        }

    watchlist_symbols = {
        row[0]
        for row in db.execute(
            select(WatchlistItem.symbol).where(WatchlistItem.active.is_(True))
        ).all()
    }

    # Preload latest fundamentals for price_change_pct (batch)
    all_symbols = [s.symbol for s in snapshots]
    fund_subq = (
        select(
            FundamentalsSnapshot.symbol,
            func.max(FundamentalsSnapshot.as_of_date).label("max_date"),
        )
        .where(FundamentalsSnapshot.symbol.in_(all_symbols))
        .group_by(FundamentalsSnapshot.symbol)
        .subquery()
    )
    fund_rows = (
        db.execute(
            select(FundamentalsSnapshot)
            .join(
                fund_subq,
                and_(
                    FundamentalsSnapshot.symbol == fund_subq.c.symbol,
                    FundamentalsSnapshot.as_of_date == fund_subq.c.max_date,
                ),
            )
        )
        .scalars()
        .all()
    )
    fund_map: dict[str, FundamentalsSnapshot] = {f.symbol: f for f in fund_rows}

    rows: list[dict] = []
    for snapshot in snapshots:
        symbol = snapshot.symbol
        if source_symbols is not None and symbol not in source_symbols:
            continue
        mentions = mentions_map.get(symbol, 0)
        if mentions < min_mentions:
            continue
        ticker_obj = db.get(Ticker, symbol)
        fund_obj = fund_map.get(symbol)
        expl = {}
        if snapshot.explanation_json:
            try:
                expl = json.loads(snapshot.explanation_json)
            except Exception:
                pass
        fe = expl.get("future_explanation", {})
        rows.append(
            {
                "symbol": symbol,
                "company_name": ticker_obj.company_name if ticker_obj else None,
                "total_score": snapshot.total_score,
                "trend_score": snapshot.reddit_trend_score,
                "sentiment_score": snapshot.reddit_sentiment_score,
                "fundamental_score": snapshot.fundamental_score,
                "mentions": mentions,
                "total_mentions_7d": expl.get("total_mentions_7d", mentions),
                "as_of_ts": snapshot.as_of_ts,
                "in_watchlist": symbol in watchlist_symbols,
                "current_price": ticker_obj.current_price if ticker_obj else None,
                "sector": ticker_obj.sector if ticker_obj else None,
                "market_cap": ticker_obj.market_cap if ticker_obj else None,
                "price_change_pct": fund_obj.price_change_pct if fund_obj else None,
                "upside_pct": fe.get("analyst_upside", {}).get("upside_pct"),
                "earnings_growth_pct": fe.get("earnings_growth", {}).get("value_pct"),
                "revenue_growth_pct": fe.get("revenue_growth", {}).get("value_pct"),
                "analyst_label": fe.get("analyst_consensus", {}).get("label"),
                "analyst_count": fe.get("analyst_consensus", {}).get("analyst_count"),
                "peg": fe.get("peg", {}).get("value"),
            }
        )

    rows.sort(key=lambda r: r.get("total_score") or 0.0, reverse=True)
    return rows


def _get_overview_data(db: Session) -> dict:
    subreddits = db.execute(select(SubredditConfig).order_by(SubredditConfig.subreddit)).scalars().all()

    posts_rows = (
        db.execute(select(SocialPost).order_by(SocialPost.created_utc.desc()).limit(12)).scalars().all()
    )

    post_ids = [post.source_id for post in posts_rows]
    ticker_map: dict[str, list[dict]] = {pid: [] for pid in post_ids}

    if post_ids:
        mentions_rows = (
            db.execute(select(TickerMention).where(TickerMention.post_source_id.in_(post_ids))).scalars().all()
        )
        for mention in mentions_rows:
            ticker_map[mention.post_source_id].append(
                {
                    "symbol": mention.symbol,
                    "sentiment": _sentiment_label(mention.sentiment_compound),
                }
            )

    posts = []
    for post in posts_rows:
        posts.append(
            {
                "id": post.source_id,
                "subreddit": post.subreddit or "N/A",
                "title": post.title,
                "url": post.url,
                "created_utc": post.created_utc,
                "score": post.score,
                "num_comments": post.num_comments,
                "tickers": ticker_map.get(post.source_id, []),
            }
        )

    return {
        "subreddits": subreddits,
        "posts": posts,
    }


def _latest_fundamentals(db: Session, symbol: str) -> FundamentalsSnapshot | None:
    return (
        db.execute(
            select(FundamentalsSnapshot)
            .where(FundamentalsSnapshot.symbol == symbol)
            .order_by(FundamentalsSnapshot.as_of_date.desc())
        )
        .scalars()
        .first()
    )


def _ensure_ticker(db: Session, symbol: str, warm_fundamentals: bool = True) -> None:
    try:
        verify_ticker(db, symbol)
        if warm_fundamentals:
            get_ratios_and_financials(db, symbol)
    except Exception:
        pass


def _chart_series(db: Session, symbol: str) -> dict:
    rows = (
        db.execute(
            select(TickerDailyAgg)
            .where(TickerDailyAgg.symbol == symbol)
            .order_by(TickerDailyAgg.date)
        )
        .scalars()
        .all()
    )
    rows = rows[-30:]
    return {
        "dates": [row.date.isoformat() for row in rows],
        "mentions": [row.mentions_count for row in rows],
        "sentiment": [round(row.avg_sentiment or 0.0, 3) for row in rows],
    }


def _parse_settings_json(value: str) -> tuple[dict | list | None, str | None]:
    try:
        return json.loads(value), None
    except Exception:
        return None, "Invalid JSON"


@router.get("/", response_class=HTMLResponse)
def dashboard(
    request: Request,
    db: Session = Depends(get_db),
    period: str = Query("30d"),
    min_mentions: int = Query(1),
    source: str = Query("all"),
):
    _period_map = {"1d": 1, "7d": 7, "14d": 14, "30d": 30}
    days = _period_map.get(period, 30)
    rows = _scoreboard(db, days=days, min_mentions=min_mentions, source=source)
    overview = _get_overview_data(db)

    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "rows": rows,
            "period": period,
            "min_mentions": min_mentions,
            "source": source,
            **overview,
        },
    )


@router.post("/watchlist/toggle", response_class=HTMLResponse)
def watchlist_toggle(
    request: Request,
    symbol: str = Form(...),
    db: Session = Depends(get_db),
):
    symbol = symbol.strip().upper()
    item = db.get(WatchlistItem, symbol)
    if item:
        item.active = not item.active
        if item.active:
            _ensure_ticker(db, symbol)
    else:
        item = WatchlistItem(symbol=symbol, active=True)
        db.add(item)
        _ensure_ticker(db, symbol)
    db.commit()

    return templates.TemplateResponse(
        request,
        "partials/watchlist_button.html",
        {
            "symbol": symbol,
            "in_watchlist": item.active,
        },
    )


@router.get("/watchlist", response_class=HTMLResponse)
def watchlist(request: Request, db: Session = Depends(get_db)):
    items = (
        db.execute(select(WatchlistItem).where(WatchlistItem.active.is_(True))).scalars().all()
    )
    return templates.TemplateResponse(
        request,
        "watchlist.html",
        {
            "items": items,
        },
    )


@router.post("/watchlist")
def watchlist_post(
    request: Request,
    symbol: str = Form(...),
    notes: str | None = Form(None),
    action: str = Form("add"),
    db: Session = Depends(get_db),
):
    symbol = symbol.strip().upper()
    item = db.get(WatchlistItem, symbol)

    if action == "remove":
        if item:
            item.active = False
    else:
        if not item:
            item = WatchlistItem(symbol=symbol, active=True, notes=notes)
            db.add(item)
            _ensure_ticker(db, symbol)
        else:
            item.active = True
            if notes is not None:
                item.notes = notes
            _ensure_ticker(db, symbol)

    db.commit()
    return RedirectResponse(url="/watchlist", status_code=303)


@router.get("/ticker/{symbol}", response_class=HTMLResponse)
def ticker_detail(request: Request, symbol: str, db: Session = Depends(get_db)):
    symbol = symbol.strip().upper()
    ticker = db.get(Ticker, symbol)

    snapshot = (
        db.execute(
            select(ScoreSnapshot)
            .where(ScoreSnapshot.symbol == symbol)
            .order_by(ScoreSnapshot.as_of_ts.desc())
        )
        .scalars()
        .first()
    )

    explanation = None
    if snapshot and snapshot.explanation_json:
        try:
            explanation = json.loads(snapshot.explanation_json)
        except Exception:
            explanation = {"raw": snapshot.explanation_json}

    fundamentals = _latest_fundamentals(db, symbol)
    if fundamentals is None:
        get_ratios_and_financials(db, symbol)
        db.commit()
        fundamentals = _latest_fundamentals(db, symbol)
    profile = get_company_profile(symbol)
    forecast = get_analyst_forecast(symbol)
    earnings = get_earnings_calendar(db, symbol)

    posts = (
        db.execute(
            select(SocialPost)
            .join(TickerMention, TickerMention.post_source_id == SocialPost.source_id)
            .where(TickerMention.symbol == symbol)
            .order_by(SocialPost.created_utc.desc())
            .limit(20)
        )
        .scalars()
        .all()
    )

    charts = _chart_series(db, symbol)

    # Fetch price history pentru chart (30 zile)
    import yfinance as yf
    price_history: dict = {"dates": [], "prices": []}
    try:
        hist = yf.Ticker(symbol).history(period="30d")
        if hist is not None and not hist.empty:
            price_history = {
                "dates": [d.strftime("%Y-%m-%d") for d in hist.index],
                "prices": [round(float(p), 2) for p in hist["Close"].tolist()],
            }
    except Exception:
        pass

    return templates.TemplateResponse(
        request,
        "ticker.html",
        {
            "symbol": symbol,
            "ticker": ticker,
            "snapshot": snapshot,
            "explanation": explanation,
            "fundamentals": fundamentals,
            "profile": profile,
            "forecast": forecast,
            "earnings": earnings,
            "posts": posts,
            "charts": json.dumps(charts),
            "price_history": json.dumps(price_history),
        },
    )


@router.get("/calendar", response_class=HTMLResponse)
def calendar_view(request: Request, db: Session = Depends(get_db), month: str | None = None):
    now = datetime.now(tz=timezone.utc)
    if month:
        try:
            year, mon = [int(x) for x in month.split("-")]
            current = date(year, mon, 1)
        except Exception:
            current = date(now.year, now.month, 1)
    else:
        current = date(now.year, now.month, 1)

    next_month = (current.replace(day=28) + timedelta(days=4)).replace(day=1)
    prev_month = (current.replace(day=1) - timedelta(days=1)).replace(day=1)

    watchlist_symbols = [
        row[0]
        for row in db.execute(
            select(WatchlistItem.symbol).where(WatchlistItem.active.is_(True))
        ).all()
    ]

    events = []
    if watchlist_symbols:
        events = (
            db.execute(
                select(EarningsEvent)
                .where(
                    EarningsEvent.symbol.in_(watchlist_symbols),
                    EarningsEvent.earnings_date >= current,
                    EarningsEvent.earnings_date < next_month,
                )
                .order_by(EarningsEvent.earnings_date)
            )
            .scalars()
            .all()
        )

    events_by_date: dict[str, list[dict]] = {}
    for event in events:
        day = event.earnings_date.isoformat()
        events_by_date.setdefault(day, []).append(
            {
                "symbol": event.symbol,
                "eps_estimate": event.eps_estimate,
                "eps_reported": event.eps_reported,
                "revenue_estimate": event.revenue_estimate,
                "revenue_reported": event.revenue_reported,
                "forecast": get_analyst_forecast(event.symbol),
            }
        )

    weeks = calendar.monthcalendar(current.year, current.month)

    return templates.TemplateResponse(
        request,
        "calendar.html",
        {
            "current": current,
            "prev_month": prev_month.isoformat()[:7],
            "next_month": next_month.isoformat()[:7],
            "weeks": weeks,
            "events_by_date": json.dumps(events_by_date),
        },
    )


@router.get("/settings", response_class=HTMLResponse)
def settings_view(request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    sub_json = _get_kv_value(db, "ui.subreddits", None)
    if not sub_json:
        subreddits = db.execute(select(SubredditConfig).order_by(SubredditConfig.subreddit)).scalars().all()
        sub_json = json.dumps(
            [{"subreddit": s.subreddit, "enabled": s.enabled, "weight": s.weight} for s in subreddits],
            indent=2,
        )

    weights_json = _get_kv_value(db, "ui.weights", None)
    if not weights_json:
        weights = {
            "trend": float(_get_kv_value(db, "score.weight.trend", settings.SCORE_WEIGHT_TREND)),
            "sentiment": float(_get_kv_value(db, "score.weight.sentiment", settings.SCORE_WEIGHT_SENTIMENT)),
            "fundamental": float(_get_kv_value(db, "score.weight.fundamental", settings.SCORE_WEIGHT_FUNDAMENTAL)),
        }
        weights_json = json.dumps(weights, indent=2)

    microcap = _get_kv_value(db, "ui.min_market_cap", None)
    if microcap is None:
        microcap = _get_kv_value(db, "score.microcap_threshold", settings.MICROCAP_THRESHOLD)

    sorts = _get_kv_value(db, "ui.ingest_sorts", None)
    if not sorts:
        sorts = _get_kv_value(db, "reddit.sorts", settings.REDDIT_LISTING)

    return templates.TemplateResponse(
        request,
        "settings.html",
        {
            "subreddits_json": sub_json,
            "weights_json": weights_json,
            "microcap": microcap if isinstance(microcap, (int, float, str)) else settings.MICROCAP_THRESHOLD,
            "sorts": sorts if isinstance(sorts, str) else settings.REDDIT_LISTING,
            "message": None,
            "error": None,
        },
    )


@router.post("/settings", response_class=HTMLResponse)
def settings_post(
    request: Request,
    subreddits_json: str = Form(...),
    weights_json: str = Form(...),
    min_market_cap: str = Form(...),
    ingest_sorts: str = Form(...),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    error = None

    sub_data, err = _parse_settings_json(subreddits_json)
    if err or not isinstance(sub_data, list):
        error = "Invalid subreddits JSON"
    else:
        existing = {s.subreddit: s for s in db.execute(select(SubredditConfig)).scalars().all()}
        incoming = set()
        for item in sub_data:
            name = str(item.get("subreddit", "")).strip()
            if not name:
                continue
            incoming.add(name)
            enabled = bool(item.get("enabled", True))
            weight = float(item.get("weight", 1.0))
            if name in existing:
                existing[name].enabled = enabled
                existing[name].weight = weight
            else:
                db.add(SubredditConfig(subreddit=name, enabled=enabled, weight=weight))
        for name, obj in existing.items():
            if name not in incoming:
                obj.enabled = False

    if error is None:
        weights_data, err = _parse_settings_json(weights_json)
        if err or not isinstance(weights_data, dict):
            error = "Invalid weights JSON"
        else:
            for key, env_key in (
                ("trend", "score.weight.trend"),
                ("sentiment", "score.weight.sentiment"),
                ("fundamental", "score.weight.fundamental"),
            ):
                if key in weights_data:
                    db.merge(SettingsKV(key=env_key, value=str(weights_data[key])))

    if error is None:
        try:
            microcap_value = float(min_market_cap)
            db.merge(SettingsKV(key="score.microcap_threshold", value=str(microcap_value)))
        except ValueError:
            error = "Invalid min market cap"

    if error is None and ingest_sorts:
        db.merge(SettingsKV(key="reddit.sorts", value=ingest_sorts))
        db.merge(SettingsKV(key="ui.ingest_sorts", value=ingest_sorts))

    if error is None:
        db.merge(SettingsKV(key="ui.subreddits", value=subreddits_json))
        db.merge(SettingsKV(key="ui.weights", value=weights_json))
        db.merge(SettingsKV(key="ui.min_market_cap", value=str(min_market_cap)))

    if error is None:
        db.commit()
        message = "Settings saved"
    else:
        db.rollback()
        message = None

    return templates.TemplateResponse(
        request,
        "settings.html",
        {
            "subreddits_json": subreddits_json,
            "weights_json": weights_json,
            "microcap": min_market_cap,
            "sorts": ingest_sorts,
            "message": message,
            "error": error,
        },
    )


@router.post("/api/post/{source_id}/summarize")
def summarize_post(source_id: str, db: Session = Depends(get_db)):
    try:
        from app.services.gemini_summarizer import summarize_post_comments
        post = db.get(SocialPost, source_id)
        if not post:
            return JSONResponse({"error": "Post negasit in baza de date."}, status_code=404)

        settings = get_settings()
        if not settings.GEMINI_API_KEY:
            return JSONResponse({"error": "GEMINI_API_KEY nu este configurat in .env."}, status_code=503)

        mentions = db.execute(
            select(TickerMention.symbol)
            .where(TickerMention.post_source_id == source_id)
            .distinct()
        ).scalars().all()
        symbol = ", ".join(mentions) if mentions else "actiune"

        result = summarize_post_comments(
            subreddit=post.subreddit or "investing",
            post_id=source_id,
            post_title=post.title or "",
            symbol=symbol,
            api_key=settings.GEMINI_API_KEY,
            post_body=post.body or "",
        )
        return JSONResponse(result)
    except Exception as exc:
        return JSONResponse({"error": f"Eroare server: {str(exc)[:200]}"}, status_code=500)


@router.get("/api/movers")
def api_movers(
    window: int = Query(24, ge=1, le=168),
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    return JSONResponse(compute_movers(db, window_hours=window, limit=limit))


@router.get("/export.csv")
def export_csv(
    db: Session = Depends(get_db),
    period: str = Query("7d"),
    min_mentions: int = Query(1),
    source: str = Query("all"),
):
    days = 1 if period == "1d" else 7
    rows = _scoreboard(db, days=days, min_mentions=min_mentions, source=source)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "symbol",
            "total_score",
            "trend_score",
            "sentiment_score",
            "fundamental_score",
            "mentions",
            "link",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                row["symbol"],
                row.get("total_score"),
                row.get("trend_score"),
                row.get("sentiment_score"),
                row.get("fundamental_score"),
                row.get("mentions"),
                f"/ticker/{row['symbol']}",
            ]
        )

    return Response(content=buf.getvalue(), media_type="text/csv")


@router.get("/performance", response_class=HTMLResponse)
def performance(request: Request, db: Session = Depends(get_db), horizon: int = Query(30)):
    if horizon not in (7, 30):
        horizon = 30
    data = compute_performance(db, horizon=horizon)
    return templates.TemplateResponse(
        request,
        "performance.html",
        {
            "horizon": horizon,
            "perf": data,
        },
    )


@router.get("/disclaimer", response_class=HTMLResponse)
def disclaimer(request: Request):
    return templates.TemplateResponse(
        request,
        "disclaimer.html",
        {},
    )


@router.get("/admin/status", response_class=HTMLResponse)
def admin_status(request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    data = {
        "ingest_mode": settings.REDDIT_MODE,
        "errors_429": _load_kv(db, "reddit_errors:429") or {"count": 0},
        "errors_403": _load_kv(db, "reddit_errors:403") or {"count": 0},
        "last_ingest": _load_kv(db, "job_last:ingest"),
        "last_process": _load_kv(db, "job_last:process"),
        "last_fundamentals": _load_kv(db, "job_last:fundamentals"),
        "last_ranking": _load_kv(db, "job_last:ranking"),
        "last_earnings": _load_kv(db, "job_last:earnings"),
    }
    return templates.TemplateResponse(
        request,
        "admin_status.html",
        data,
    )
