# Invest2 — Codebase complet

> Toate fișierele sursă relevante, gata pentru analiza de către un LLM.
> Generant: 2026-06-10 | Python 3.13, FastAPI, SQLite, yfinance, Gemini AI

---

## CONTEXT RAPID

Aplicație web de investment intelligence. Scanează Reddit fără API key, extrage tickere NYSE/NASDAQ,
calculează un **Future Score** forward-looking (analyst upside + EPS growth + revenue growth +
analyst consensus + PEG), combină cu semnal Reddit (trend + sentiment), afișează ranking.
Include backtesting (scor → randament real la +7/+30 zile vs SPY) și rezumat comentarii Gemini AI.

**Rulare**: `python -m uvicorn app.main:app --host 0.0.0.0 --port 8000`

---

## app/core/config.py

```python
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=False)

    APP_NAME: str = "Invest2"
    ENV: str = "dev"
    LOG_LEVEL: str = "INFO"

    DATABASE_URL: str = "sqlite:///./data/app.db"
    AUTO_CREATE_DB: bool = True

    SCHEDULER_ENABLED: bool = True
    INGEST_INTERVAL_MIN: int = 30

    SUBREDDITS: str = "wallstreetbets,stocks,investing,valueinvesting"
    REDDIT_LISTING: str = "hot"
    REDDIT_TOP_TIME: str = "day"
    REDDIT_LIMIT: int = 50
    REDDIT_MAX_PAGES: int = 2
    REDDIT_MODE: str = "public_json"
    REDDIT_BASE_URL: str = "https://www.reddit.com"
    REDDIT_USER_AGENT: str = "invest2-mvp (public json)"
    REDDIT_TIMEOUT_SEC: int = 15
    REDDIT_MIN_DELAY_SECONDS: float = 1.2
    REDDIT_MAX_RETRIES: int = 2
    REDDIT_BACKOFF_BASE_SECONDS: int = 2
    REDDIT_BACKOFF_MAX_SECONDS: int = 30
    REDDIT_MAX_REQUESTS_PER_MIN: int = 60
    STORE_SELFTEXT: bool = False

    JOB_REDDIT_ENABLED: bool = True
    JOB_REDDIT_INTERVAL_MINUTES: int = 10
    JOB_FINANCE_ENABLED: bool = True
    JOB_FINANCE_INTERVAL_MINUTES: int = 60

    FUNDAMENTALS_INTERVAL_HOURS: int = 24
    EARNINGS_INTERVAL_HOURS: int = 24
    RANKING_INTERVAL_MIN: int = 60
    BACKTEST_INTERVAL_HOURS: int = 24

    METRICS_ENABLED: bool = True

    GEMINI_API_KEY: str = ""

    TICKER_EXCLUSIONS: str = "US,USA,YOLO,CEO,CFO,AI,DD,ETF,IPO,ATH,USD,SEC,FED"

    SCORE_WEIGHT_TREND: float = 0.4
    SCORE_WEIGHT_SENTIMENT: float = 0.3
    SCORE_WEIGHT_FUNDAMENTAL: float = 0.3
    LOW_MENTIONS_THRESHOLD: int = 5
    PENALTY_LOW_MENTIONS: float = 10.0
    MICROCAP_THRESHOLD: float = 2_000_000_000
    PENALTY_MICROCAP: float = 10.0
    MICROCAP_PENALTY_ENABLED: bool = True

    @property
    def subreddits_list(self) -> list[str]:
        return [s.strip() for s in self.SUBREDDITS.split(",") if s.strip()]

    @property
    def ticker_exclusions_set(self) -> set[str]:
        return {s.strip().upper() for s in self.TICKER_EXCLUSIONS.split(",") if s.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

---

## app/db/models.py

```python
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, Index, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class SubredditConfig(Base):
    __tablename__ = "subreddit_configs"
    subreddit: Mapped[str] = mapped_column(String(80), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    weight: Mapped[float] = mapped_column(Float, default=1.0)


class SocialPost(Base):
    __tablename__ = "social_posts"
    source_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source: Mapped[str] = mapped_column(String(40), index=True)
    subreddit: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    author: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    num_comments: Mapped[int | None] = mapped_column(Integer, nullable=True)
    url: Mapped[str] = mapped_column(Text)
    permalink: Mapped[str] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        UniqueConstraint("source", "source_id", name="uq_social_posts_source_id"),
        Index("ix_social_posts_source_created", "source", "created_utc"),
    )


class SocialComment(Base):
    __tablename__ = "social_comments"
    source_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    post_source_id: Mapped[str] = mapped_column(ForeignKey("social_posts.source_id"), index=True)
    author: Mapped[str | None] = mapped_column(String(80), nullable=True)
    body: Mapped[str] = mapped_column(Text)
    created_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Ticker(Base):
    __tablename__ = "tickers"
    symbol: Mapped[str] = mapped_column(String(10), primary_key=True)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=True)
    company_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    exchange: Mapped[str | None] = mapped_column(String(50), nullable=True)
    market_cap: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    sector: Mapped[str | None] = mapped_column(String(100), nullable=True)


class TickerMention(Base):
    __tablename__ = "ticker_mentions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(ForeignKey("tickers.symbol"), index=True)
    post_source_id: Mapped[str] = mapped_column(ForeignKey("social_posts.source_id"), index=True)
    comment_source_id: Mapped[str | None] = mapped_column(ForeignKey("social_comments.source_id"), index=True, nullable=True)
    created_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source: Mapped[str] = mapped_column(String(40), index=True)
    subreddit: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    sentiment_compound: Mapped[float | None] = mapped_column(Float, nullable=True)
    quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_type: Mapped[str] = mapped_column(String(20))
    __table_args__ = (Index("ix_ticker_mentions_symbol_created", "symbol", "created_utc"),)


class TickerDailyAgg(Base):
    __tablename__ = "ticker_daily_aggs"
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    symbol: Mapped[str] = mapped_column(ForeignKey("tickers.symbol"), primary_key=True)
    mentions_count: Mapped[int] = mapped_column(Integer, default=0)
    unique_posts_count: Mapped[int] = mapped_column(Integer, default=0)
    unique_authors_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    avg_sentiment: Mapped[float | None] = mapped_column(Float, nullable=True)
    wt_sentiment: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_quality: Mapped[float | None] = mapped_column(Float, nullable=True)
    trend_24h: Mapped[float | None] = mapped_column(Float, nullable=True)
    trend_7d: Mapped[float | None] = mapped_column(Float, nullable=True)
    __table_args__ = (Index("ix_ticker_daily_symbol_date", "symbol", "date"),)


class FundamentalsSnapshot(Base):
    __tablename__ = "fundamentals_snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(ForeignKey("tickers.symbol"), index=True)
    as_of_date: Mapped[date] = mapped_column(Date)
    pe: Mapped[float | None] = mapped_column(Float, nullable=True)          # trailingPE
    ps: Mapped[float | None] = mapped_column(Float, nullable=True)
    ev_ebitda: Mapped[float | None] = mapped_column(Float, nullable=True)
    gross_margin: Mapped[float | None] = mapped_column(Float, nullable=True)
    operating_margin: Mapped[float | None] = mapped_column(Float, nullable=True)
    net_margin: Mapped[float | None] = mapped_column(Float, nullable=True)
    revenue_growth_yoy: Mapped[float | None] = mapped_column(Float, nullable=True)
    debt_to_equity: Mapped[float | None] = mapped_column(Float, nullable=True)
    fcf: Mapped[float | None] = mapped_column(Float, nullable=True)
    roe: Mapped[float | None] = mapped_column(Float, nullable=True)
    roa: Mapped[float | None] = mapped_column(Float, nullable=True)
    peg: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    current_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_change_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    week_52_high: Mapped[float | None] = mapped_column(Float, nullable=True)
    week_52_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    forward_pe: Mapped[float | None] = mapped_column(Float, nullable=True)
    forward_eps: Mapped[float | None] = mapped_column(Float, nullable=True)
    dividend_yield: Mapped[float | None] = mapped_column(Float, nullable=True)
    sector: Mapped[str | None] = mapped_column(String(100), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(150), nullable=True)
    earnings_growth: Mapped[float | None] = mapped_column(Float, nullable=True)
    recommendation_mean: Mapped[float | None] = mapped_column(Float, nullable=True)
    analyst_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_mean_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    __table_args__ = (Index("ix_fundamentals_symbol_date", "symbol", "as_of_date"),)


class ScoreSnapshot(Base):
    __tablename__ = "score_snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(ForeignKey("tickers.symbol"), index=True)
    as_of_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reddit_trend_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    reddit_sentiment_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    fundamental_score: Mapped[float | None] = mapped_column(Float, nullable=True)  # = Future Score
    penalties: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    explanation_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    __table_args__ = (Index("ix_score_symbol_ts", "symbol", "as_of_ts"),)


class SignalOutcome(Base):
    """Backtesting: scor la ziua X → randament la X+7 și X+30 zile."""
    __tablename__ = "signal_outcomes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(ForeignKey("tickers.symbol"), index=True)
    as_of_date: Mapped[date] = mapped_column(Date)
    as_of_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    total_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    trend_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    sentiment_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    fundamental_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    mentions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    entry_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    return_7d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    return_30d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    bench_return_7d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    bench_return_30d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    excess_7d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    excess_30d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        UniqueConstraint("symbol", "as_of_date", name="uq_signal_outcome_symbol_date"),
        Index("ix_signal_outcomes_status_date", "status", "as_of_date"),
    )


class WatchlistItem(Base):
    __tablename__ = "watchlist_items"
    symbol: Mapped[str] = mapped_column(ForeignKey("tickers.symbol"), primary_key=True)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class EarningsEvent(Base):
    __tablename__ = "earnings_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(ForeignKey("tickers.symbol"), index=True)
    earnings_date: Mapped[date] = mapped_column(Date)
    eps_estimate: Mapped[float | None] = mapped_column(Float, nullable=True)
    eps_reported: Mapped[float | None] = mapped_column(Float, nullable=True)
    revenue_estimate: Mapped[float | None] = mapped_column(Float, nullable=True)
    revenue_reported: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (Index("ix_earnings_symbol_date", "symbol", "earnings_date"),)


class SettingsKV(Base):
    __tablename__ = "settings_kv"
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
```

---

## app/db/session.py

```python
from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import BASE_DIR, get_settings
from app.db.base import Base

logger = logging.getLogger(__name__)
settings = get_settings()


def _sqlite_engine_kwargs(url: str) -> dict:
    kwargs: dict = {"future": True, "pool_pre_ping": True, "connect_args": {"check_same_thread": False} if url.startswith("sqlite") else {}}
    if url.startswith("sqlite"):
        from sqlalchemy import event
        def set_wal(dbapi_conn, _conn_record):
            dbapi_conn.execute("PRAGMA journal_mode=WAL")
            dbapi_conn.execute("PRAGMA synchronous=NORMAL")
        kwargs["_events"] = set_wal
    return kwargs


_engine_kwargs = _sqlite_engine_kwargs(settings.DATABASE_URL)
_wal_event = _engine_kwargs.pop("_events", None)
engine = create_engine(settings.DATABASE_URL, **_engine_kwargs)

if _wal_event is not None:
    from sqlalchemy import event as sa_event
    sa_event.listen(engine, "connect", _wal_event)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)


def init_db() -> None:
    url = make_url(settings.DATABASE_URL)
    if url.drivername.startswith("sqlite") and url.database:
        db_path = Path(url.database)
        if not db_path.is_absolute():
            db_path = BASE_DIR / db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
    if settings.AUTO_CREATE_DB:
        Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def db_health() -> bool:
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
```

---

## app/main.py

```python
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
app.mount("/static", StaticFiles(directory=str(Path(__file__).resolve().parent / "web" / "static")), name="static")
app.include_router(web_router)


@app.get("/health")
def health():
    return JSONResponse({"status": "ok", "db": "ok" if db_health() else "error"})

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
```

---

## app/services/ticker_extractor.py

```python
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

EXCLUSIONS = {
    "A", "I",
    "AN", "THE", "AND", "OR", "BUT", "FOR", "NOR", "YET", "SO",
    "IN", "IS", "IT", "BE", "TO", "DO", "GO", "NO", "ON", "AT",
    "BY", "AS", "OF", "IF", "MY", "WE", "HE", "ME", "UP", "AM",
    "LOL", "LMAO", "ROFL", "IMO", "IMHO", "TBH", "TLDR", "TL", "DR",
    "YOLO", "FOMO", "FUD", "DD", "OC", "OP", "EDIT",
    "CEO", "CFO", "CTO", "COO", "IPO", "ICO", "SPAC", "ETF", "ETN",
    "MF", "NAV", "AUM", "FCF", "EBIT", "EBITDA", "ROE", "ROA",
    "PEG", "EPS", "PE", "PS", "IV", "OI", "ITM", "OTM", "ATM",
    "GDP", "GNP", "CPI", "PPI", "PCE", "PMI", "PPP", "ISM", "NFP",
    "FED", "FOMC", "ECB", "IMF", "WTO", "SEC", "CFTC", "FINRA",
    "USD", "EUR", "GBP", "JPY", "CAD", "AUD", "CHF", "CNY", "CNH",
    "USA", "US", "UK", "EU", "EM", "DM",
    "ATH", "ATL", "YOY", "QOQ", "MOM", "EOD", "APY", "APR",
    "FY", "Q1", "Q2", "Q3", "Q4", "YTD",
    "AI", "ML", "LLM", "API", "SaaS", "IaaS", "PaaS",
    "DEEP", "HIGH", "JUST", "ALSO", "MANY", "SOME", "WILL", "SAYS",
    "DATA", "NEAR", "OVER", "BACK", "SAID", "HELP", "LONG", "CALL",
    "PUTS", "GOOD", "VERY", "PART", "BEST", "NEXT", "MOST", "LAST",
    "FROM", "YOUR", "HAVE", "BEEN", "DOES", "THEN", "WHEN", "WITH",
    "THIS", "THAT", "THEY", "ALSO", "INTO", "THAN", "MORE", "MUCH",
    "WANT", "NEED", "TAKE", "MAKE", "LIKE", "KNOW", "WORK", "TIME",
    "WELL", "ONLY", "JUST", "EVEN", "BOTH", "EACH", "HERE", "THERE",
    "ABOUT", "AGAIN", "READY", "STOCK", "TRADE", "SPACE", "FUNDS",
    "THEIR", "BANK", "HURT", "FIRED", "MIKE", "CNBC", "NEWS",
    "FTSE", "DAX", "NIKKEI", "KOSPI", "HANG",
    "GAAP", "IFRS", "CAGR", "WACC", "DCF", "CAPM", "LBO", "MBO",
    "MUSK", "TRUMP", "BIDEN",
    "BTC", "ETH", "XRP", "SOL", "DOT", "ADA",
}

EXCHANGE_RE = re.compile(r"\b(?:NYSE|NASDAQ|NYSEARCA|AMEX|OTC|BATS|TSX|LSE|ASX)\s*[:\-]\s*([A-Z]{1,5}(?:\.[A-Z])?)\b")
DOLLAR_RE = re.compile(r"\$([A-Z]{1,5}(?:\.[A-Z])?)\b")
PLAIN_RE = re.compile(r"\b([A-Z]{2,5}(?:\.[A-Z])?)\b")


@dataclass(frozen=True)
class TickerMatch:
    symbol: str
    context: str


def extract_tickers(text: str, extra_exclusions=None) -> list[TickerMatch]:
    if not text:
        return []
    exclusions = set(EXCLUSIONS)
    if extra_exclusions:
        exclusions.update({e.upper() for e in extra_exclusions})
    matches: dict[str, TickerMatch] = {}
    for pattern in (EXCHANGE_RE, DOLLAR_RE, PLAIN_RE):
        for match in pattern.finditer(text):
            symbol = match.group(1).strip().upper()
            if len(symbol) < 2 or symbol in exclusions:
                continue
            start, end = match.start(1), match.end(1)
            context = text[max(start-40, 0):min(end+40, len(text))]
            matches[symbol] = TickerMatch(symbol=symbol, context=context)
    return list(matches.values())
```

---

## app/services/ticker_validator.py

```python
from __future__ import annotations

import logging
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

import yfinance as yf
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Ticker

logger = logging.getLogger(__name__)

_VALID_QUOTE_TYPES = {"EQUITY", "ETF", "MUTUALFUND", "INDEX", "FUTURE", "CURRENCY", "CRYPTOCURRENCY"}
MAJOR_EXCHANGES = {"NYQ", "NMS", "NGM", "NCM", "NYSEArca", "BATS", "TSX", "LSE", "XETRA", "ASX"}


@lru_cache(maxsize=2048)
def _fetch_meta(symbol: str) -> dict[str, Any]:
    try:
        ticker = yf.Ticker(symbol)
        info = {}
        try:
            info = ticker.get_info() or {}
        except Exception:
            pass

        quote_type = info.get("quoteType", "")
        if info and quote_type in _VALID_QUOTE_TYPES:
            price = info.get("regularMarketPrice") or info.get("currentPrice") or info.get("previousClose")
            if price:
                if float(price) < 0.50:
                    return {"valid": False, "company_name": None, "exchange": None, "market_cap": None, "current_price": None, "sector": None}
                market_cap = info.get("marketCap")
                if market_cap is not None and float(market_cap) < 50_000_000:
                    return {"valid": False, "company_name": None, "exchange": None, "market_cap": None, "current_price": None, "sector": None}
                exchange = info.get("exchange", "")
                if exchange and exchange not in MAJOR_EXCHANGES and quote_type == "EQUITY":
                    return {"valid": False, "company_name": None, "exchange": None, "market_cap": None, "current_price": None, "sector": None}
                return {
                    "valid": True,
                    "company_name": info.get("shortName") or info.get("longName"),
                    "exchange": info.get("exchange") or info.get("fullExchangeName"),
                    "market_cap": info.get("marketCap"),
                    "current_price": float(price),
                    "sector": info.get("sector"),
                }

        history = ticker.history(period="5d")
        if history is not None and not history.empty and len(history) >= 2:
            return {"valid": True, "company_name": info.get("shortName"), "exchange": info.get("exchange"), "market_cap": info.get("marketCap"), "current_price": None, "sector": info.get("sector")}
    except Exception as exc:
        logger.debug("yfinance_lookup_failed", extra={"ticker": symbol, "error": str(exc)})

    return {"valid": False, "company_name": None, "exchange": None, "market_cap": None, "current_price": None, "sector": None}


def verify_ticker(db: Session, symbol: str) -> tuple[bool, dict[str, Any]]:
    normalized = symbol.strip().upper()
    now = datetime.now(tz=timezone.utc)

    ticker = db.get(Ticker, normalized)
    if ticker is not None and ticker.is_valid is False:
        return False, {"cached": True}

    meta = _fetch_meta(normalized)
    valid = bool(meta.get("valid"))

    if ticker is not None:
        ticker.is_valid = valid
        ticker.last_seen = now
        if meta.get("company_name"):
            ticker.company_name = meta["company_name"]
        if meta.get("exchange"):
            ticker.exchange = meta["exchange"]
        if meta.get("market_cap") is not None:
            ticker.market_cap = meta["market_cap"]
        if meta.get("current_price") is not None:
            ticker.current_price = meta["current_price"]
        if meta.get("sector"):
            ticker.sector = meta["sector"]
    else:
        new_ticker = Ticker(symbol=normalized, first_seen=now, last_seen=now, is_valid=valid,
                            company_name=meta.get("company_name"), exchange=meta.get("exchange"),
                            market_cap=meta.get("market_cap"), current_price=meta.get("current_price"),
                            sector=meta.get("sector"))
        try:
            db.add(new_ticker)
            db.flush()
        except IntegrityError:
            db.rollback()
            existing = db.get(Ticker, normalized)
            if existing:
                existing.is_valid = valid
                existing.last_seen = now

    return valid, meta
```

---

## app/services/sentiment.py

```python
from __future__ import annotations

from dataclasses import dataclass
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

_analyzer = SentimentIntensityAnalyzer()


@dataclass(frozen=True)
class SentimentResult:
    compound: float
    label: str


def analyze_sentiment(text: str) -> SentimentResult:
    scores = _analyzer.polarity_scores(text or "")
    compound = float(scores.get("compound", 0.0))
    if compound >= 0.05:
        label = "positive"
    elif compound <= -0.05:
        label = "negative"
    else:
        label = "neutral"
    return SentimentResult(compound=compound, label=label)
```

---

## app/services/reddit_public_json_client.py

```python
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from app.core.config import Settings

logger = logging.getLogger(__name__)


class RedditUnavailableError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code

class RedditRateLimitError(Exception):
    pass


class RedditPublicJsonClient:
    def __init__(self, settings: Settings):
        self.base_url = settings.REDDIT_BASE_URL.rstrip("/")
        self.timeout = settings.REDDIT_TIMEOUT_SEC
        self.max_retries = settings.REDDIT_MAX_RETRIES
        self.backoff_base = settings.REDDIT_BACKOFF_BASE_SECONDS
        self.backoff_max = settings.REDDIT_BACKOFF_MAX_SECONDS
        self.min_delay = max(settings.REDDIT_MIN_DELAY_SECONDS, 60.0 / max(settings.REDDIT_MAX_REQUESTS_PER_MIN, 1))
        self._last_request_ts = 0.0
        self._client = httpx.Client(
            base_url=self.base_url,
            headers={"User-Agent": settings.REDDIT_USER_AGENT, "Accept": "application/json"},
        )

    def close(self):
        self._client.close()

    def fetch_listing(self, subreddit: str, sort: str = "hot", t: str = "day",
                      limit: int = 100, after: str | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if sort == "top":
            params["t"] = t
        if after:
            params["after"] = after

        for attempt in range(self.max_retries + 1):
            elapsed = time.time() - self._last_request_ts
            if elapsed < self.min_delay:
                time.sleep(self.min_delay - elapsed)
            try:
                response = self._client.get(f"/r/{subreddit}/{sort}.json", params=params, timeout=self.timeout)
            except httpx.RequestError as exc:
                time.sleep(min(self.backoff_base * (2**attempt), self.backoff_max))
                continue

            self._last_request_ts = time.time()
            if response.status_code in (403, 404):
                raise RedditUnavailableError(response.status_code, f"status_{response.status_code}")
            if response.status_code == 429:
                time.sleep(min(self.backoff_base * (2**attempt), self.backoff_max))
                continue
            if response.status_code >= 500:
                time.sleep(min(self.backoff_base * (2**attempt), self.backoff_max))
                continue
            if response.status_code != 200:
                raise RuntimeError(f"reddit_status_{response.status_code}")
            return response.json()
        raise RedditRateLimitError("reddit_rate_limited")


def parse_posts(listing_json: dict, base_url: str, store_selftext: bool = False) -> list[dict]:
    children = (listing_json.get("data") or {}).get("children") or []
    posts = []
    for item in children:
        payload = item.get("data") or {}
        if payload.get("stickied"):
            continue
        source_id = payload.get("id")
        if not source_id:
            continue
        permalink = payload.get("permalink") or ""
        if permalink and not permalink.startswith("http"):
            permalink = f"{base_url}{permalink}"
        created_dt = None
        ts = payload.get("created_utc")
        if isinstance(ts, (int, float)):
            created_dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        posts.append({
            "source_id": source_id,
            "source": "reddit_public_json",
            "subreddit": payload.get("subreddit"),
            "title": payload.get("title") or "",
            "body": payload.get("selftext") if store_selftext else None,
            "author": payload.get("author"),
            "created_utc": created_dt,
            "score": payload.get("score"),
            "num_comments": payload.get("num_comments"),
            "url": payload.get("url") or permalink,
            "permalink": permalink or (payload.get("url") or ""),
        })
    return posts
```

---

## app/services/aggregations.py

```python
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import mean

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import SocialComment, SocialPost, Ticker, TickerDailyAgg, TickerMention
from app.services.sentiment import analyze_sentiment
from app.services.ticker_extractor import extract_tickers
from app.services.ticker_validator import verify_ticker


def _quality_score(post: SocialPost) -> float:
    score = post.score or 0
    comments = post.num_comments or 0
    base = 0.4
    base += min(score / 1000.0, 0.4)
    base += min(comments / 500.0, 0.2)
    return max(0.0, min(1.0, base))


def process_posts(db: Session, settings: Settings) -> dict:
    """Extrage tickers + sentiment din postări și comentarii (ultimele 7 zile)."""
    now = datetime.now(tz=timezone.utc)
    lookback = now - timedelta(days=7)

    posts = db.execute(select(SocialPost).where(SocialPost.created_utc >= lookback)).scalars().all()
    comments = db.execute(select(SocialComment).where(SocialComment.created_utc >= lookback)).scalars().all()

    mentions_added = 0
    valid_cache: dict[str, bool] = {}

    for post in posts:
        text = f"{post.title}\n{post.body or ''}".strip()
        if not text:
            continue
        sentiment = analyze_sentiment(text)
        quality = _quality_score(post)
        for match in extract_tickers(text, settings.ticker_exclusions_set):
            if match.symbol not in valid_cache:
                valid, _ = verify_ticker(db, match.symbol)
                valid_cache[match.symbol] = valid
            if not valid_cache[match.symbol]:
                continue
            exists = db.execute(
                select(TickerMention.id).where(
                    TickerMention.symbol == match.symbol,
                    TickerMention.post_source_id == post.source_id,
                    TickerMention.source_type == "post",
                )
            ).scalar_one_or_none()
            if exists:
                continue
            db.add(TickerMention(
                symbol=match.symbol, post_source_id=post.source_id, comment_source_id=None,
                created_utc=post.created_utc, source=post.source, subreddit=post.subreddit,
                sentiment_compound=sentiment.compound, quality_score=quality, source_type="post",
            ))
            mentions_added += 1

    for comment in comments:
        if not comment.body:
            continue
        sentiment = analyze_sentiment(comment.body)
        for match in extract_tickers(comment.body, settings.ticker_exclusions_set):
            if match.symbol not in valid_cache:
                valid, _ = verify_ticker(db, match.symbol)
                valid_cache[match.symbol] = valid
            if not valid_cache[match.symbol]:
                continue
            exists = db.execute(
                select(TickerMention.id).where(
                    TickerMention.symbol == match.symbol,
                    TickerMention.comment_source_id == comment.source_id,
                    TickerMention.source_type == "comment",
                )
            ).scalar_one_or_none()
            if exists:
                continue
            db.add(TickerMention(
                symbol=match.symbol, post_source_id=comment.post_source_id,
                comment_source_id=comment.source_id, created_utc=comment.created_utc,
                source="reddit_public_json", subreddit=None,
                sentiment_compound=sentiment.compound, quality_score=None, source_type="comment",
            ))
            mentions_added += 1

    db.commit()
    return {"posts_processed": len(posts), "comments_processed": len(comments), "mentions_added": mentions_added}


def compute_daily_aggs(db: Session) -> dict:
    """Agregă mențiunile pe (symbol, zi), calculează trend și diversity."""
    now = datetime.now(tz=timezone.utc)
    mentions = db.execute(
        select(TickerMention).where(
            TickerMention.created_utc.is_not(None),
            TickerMention.created_utc >= now - timedelta(days=7),
        )
    ).scalars().all()

    by_symbol_date: dict[tuple, list] = defaultdict(list)
    for m in mentions:
        if m.created_utc:
            by_symbol_date[(m.symbol, m.created_utc.date())].append(m)

    updated = 0
    for (symbol, day), items in by_symbol_date.items():
        mentions_count = len(items)
        unique_posts = len({m.post_source_id for m in items if m.post_source_id})
        sentiments = [m.sentiment_compound for m in items if m.sentiment_compound is not None]
        avg_sentiment = sum(sentiments) / len(sentiments) if sentiments else None
        qualities = [m.quality_score for m in items if m.quality_score is not None]
        avg_quality = sum(qualities) / len(qualities) if qualities else None
        wt_pairs = [(m.sentiment_compound, m.quality_score) for m in items
                    if m.sentiment_compound is not None and m.quality_score is not None]
        wt_sum = sum(q for _, q in wt_pairs)
        wt_sentiment = (sum(s * q for s, q in wt_pairs) / wt_sum) if wt_sum > 0 else avg_sentiment

        agg = db.get(TickerDailyAgg, {"symbol": symbol, "date": day})
        if not agg:
            agg = TickerDailyAgg(symbol=symbol, date=day)
            db.add(agg)
        agg.mentions_count = mentions_count
        agg.unique_posts_count = unique_posts
        agg.avg_sentiment = avg_sentiment
        agg.wt_sentiment = wt_sentiment
        agg.avg_quality = avg_quality
        updated += 1

    db.commit()

    # trend calculations per symbol
    for symbol in {s for s, _ in by_symbol_date.keys()}:
        daily = db.execute(
            select(TickerDailyAgg).where(TickerDailyAgg.symbol == symbol).order_by(TickerDailyAgg.date)
        ).scalars().all()
        if not daily:
            continue
        counts = [row.mentions_count for row in daily[-7:]]
        avg_daily = sum(counts) / len(counts) if counts else 0
        last_24h = db.execute(
            select(TickerMention).where(TickerMention.symbol == symbol, TickerMention.created_utc >= now - timedelta(hours=24))
        ).scalars().all()
        trend_24h = (len(last_24h) / avg_daily) if avg_daily > 0 else None
        n = len(counts)
        if n >= 2:
            x_mean = (n - 1) / 2
            y_mean = sum(counts) / n
            num = sum((i - x_mean) * (counts[i] - y_mean) for i in range(n))
            den = sum((i - x_mean) ** 2 for i in range(n))
            trend_7d = num / den if den != 0 else None
        else:
            trend_7d = None
        latest = daily[-1]
        latest.trend_24h = trend_24h
        latest.trend_7d = trend_7d

    db.commit()
    return {"daily_aggs_updated": updated}
```

---

## app/services/reddit_scoring.py

```python
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import SettingsKV, TickerDailyAgg, TickerMention


def get_reddit_scores(db: Session, symbol: str) -> dict:
    now = datetime.now(tz=timezone.utc)
    week_ago = now - timedelta(days=7)

    total_mentions = db.execute(
        select(func.count()).select_from(TickerMention)
        .where(TickerMention.symbol == symbol, TickerMention.created_utc >= week_ago)
    ).scalar() or 0

    agg = db.execute(
        select(TickerDailyAgg).where(TickerDailyAgg.symbol == symbol).order_by(TickerDailyAgg.date.desc())
    ).scalars().first()

    quality_enabled_row = db.get(SettingsKV, "score.quality_weighting_enabled")
    quality_enabled = (quality_enabled_row.value.strip().lower() in {"1", "true", "yes"}) if quality_enabled_row else True

    # Trend: log scale, 1→8, 10→42, 100→100
    trend_score = min(100.0, math.log1p(total_mentions) / math.log1p(100) * 100.0) if total_mentions > 0 else 0.0

    # Multiplicator din trend_24h (raport față de medie săptămânală)
    if agg and agg.trend_24h is not None:
        trend_score = min(100.0, trend_score * min(2.0, max(0.5, agg.trend_24h)))

    raw_trend_score = trend_score

    # Quality factor: autoritatea medie a postărilor
    avg_quality = agg.avg_quality if agg else None
    quality_factor = 0.6 + 0.4 * avg_quality if avg_quality is not None else 1.0

    # Diversity factor: anti-pump — penalizează mențiuni din puțini autori
    diversity = None
    if agg and (agg.mentions_count or 0) > 0:
        if agg.unique_authors_count:
            diversity = agg.unique_authors_count / agg.mentions_count
        elif agg.unique_posts_count:
            diversity = agg.unique_posts_count / agg.mentions_count
    diversity_factor = 0.5 + 0.5 * min(1.0, diversity) if diversity is not None else 1.0

    if quality_enabled:
        trend_score = min(100.0, trend_score * quality_factor * diversity_factor)

    # Sentiment: VADER compound → 0-100, ponderat cu calitate
    sent_value = None
    if agg:
        sent_value = agg.wt_sentiment if (quality_enabled and agg.wt_sentiment is not None) else agg.avg_sentiment
    sentiment_score = (sent_value + 1.0) * 50.0 if sent_value is not None else 50.0

    return {
        "trend_score": round(trend_score, 2),
        "sentiment_score": round(sentiment_score, 2),
        "total_mentions_7d": total_mentions,
        "raw_trend_score": round(raw_trend_score, 2),
        "avg_quality": round(avg_quality, 3) if avg_quality is not None else None,
        "quality_factor": round(quality_factor, 3),
        "diversity_factor": round(diversity_factor, 3),
        "unique_authors": agg.unique_authors_count if agg else None,
        "quality_weighting_enabled": quality_enabled,
    }
```

---

## app/services/future_scoring.py

```python
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

"""
Forward-looking score 0-100.
Filozofie: cumperi rezultatele VIITOARE, nu trecutul.

Componente:
  1. Analyst upside   35% — cât cred analiștii că va crește prețul
  2. EPS growth       25% — rata de creștere EPS așteptată
  3. Revenue growth   15% — creștere venituri YoY
  4. Analyst consensus 15% — recomandare medie (1=Strong Buy, 5=Sell)
  5. PEG ratio        10% — creștere la preț rezonabil

Dacă un câmp lipsește, componenta e sărită și weights-urile se renormalizează.
"""


@dataclass(frozen=True)
class FutureScore:
    score: float
    explanation: dict[str, Any]
    components_used: int


def _scale(value: float, low: float, high: float) -> float:
    if value <= low:
        return 0.0
    if value >= high:
        return 100.0
    return (value - low) / (high - low) * 100.0


def _rec_label(mean: float) -> str:
    if mean <= 1.5: return "Strong Buy"
    if mean <= 2.5: return "Buy"
    if mean <= 3.5: return "Hold"
    if mean <= 4.5: return "Underperform"
    return "Sell"


def compute_future_score(metrics: dict[str, Any]) -> FutureScore:
    parts: list[tuple[float, float]] = []  # (score, weight)
    expl: dict[str, Any] = {}

    # 1. Analyst upside: target_mean_price / current_price - 1
    current_price = metrics.get("current_price")
    target_mean = metrics.get("target_mean_price")
    if current_price and target_mean and float(current_price) > 0:
        upside_pct = (float(target_mean) / float(current_price) - 1.0) * 100.0
        upside_score = _scale(upside_pct, -20.0, 40.0)
        parts.append((upside_score, 0.35))
        expl["analyst_upside"] = {"upside_pct": round(upside_pct, 1), "score": round(upside_score, 1), "weight": "35%"}

    # 2. EPS growth
    eg = metrics.get("earnings_growth")
    if eg is not None:
        eg_pct = float(eg) * 100.0
        eg_score = _scale(eg_pct, -30.0, 50.0)
        parts.append((eg_score, 0.25))
        expl["earnings_growth"] = {"value_pct": round(eg_pct, 1), "score": round(eg_score, 1), "weight": "25%"}

    # 3. Revenue growth
    rg = metrics.get("revenue_growth_yoy")
    if rg is not None:
        rg_pct = float(rg) * 100.0
        rg_score = _scale(rg_pct, -15.0, 35.0)
        parts.append((rg_score, 0.15))
        expl["revenue_growth"] = {"value_pct": round(rg_pct, 1), "score": round(rg_score, 1), "weight": "15%"}

    # 4. Analyst consensus
    rec = metrics.get("recommendation_mean")
    if rec is not None:
        rec_score = max(0.0, min(100.0, (5.0 - float(rec)) / 4.0 * 100.0))
        parts.append((rec_score, 0.15))
        expl["analyst_consensus"] = {
            "recommendation_mean": round(float(rec), 2),
            "label": _rec_label(float(rec)),
            "score": round(rec_score, 1),
            "weight": "15%",
            "analyst_count": metrics.get("analyst_count"),
        }

    # 5. PEG ratio
    peg = metrics.get("peg")
    if peg is not None and float(peg) > 0:
        peg_f = float(peg)
        if peg_f < 0.5:    peg_score = 100.0
        elif peg_f < 1.0:  peg_score = 70.0 + (1.0 - peg_f) / 0.5 * 30.0
        elif peg_f < 2.0:  peg_score = 70.0 - (peg_f - 1.0) * 30.0
        elif peg_f < 3.0:  peg_score = 40.0 - (peg_f - 2.0) * 30.0
        else:               peg_score = 10.0
        parts.append((peg_score, 0.10))
        expl["peg"] = {"value": round(peg_f, 2), "score": round(peg_score, 1), "weight": "10%"}

    if not parts:
        return FutureScore(score=0.0, explanation=expl, components_used=0)

    total_weight = sum(w for _, w in parts)
    score = sum(s * w for s, w in parts) / total_weight
    expl["note"] = "Score reflects FUTURE potential: analyst price targets, earnings/revenue growth, analyst consensus."

    return FutureScore(score=round(score, 2), explanation=expl, components_used=len(parts))
```

---

## app/services/finance_provider.py

```python
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

import yfinance as yf
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import EarningsEvent, FundamentalsSnapshot

logger = logging.getLogger(__name__)


def _to_float(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _snapshot_fresh(snapshot: FundamentalsSnapshot, now: datetime) -> bool:
    # Stale dacă câmpurile forward-looking lipsesc (adăugate în migrarea 0003)
    if snapshot.current_price is None or snapshot.earnings_growth is None:
        return False
    if snapshot.notes_json:
        try:
            payload = json.loads(snapshot.notes_json)
            fetched_at = payload.get("fetched_at")
            if fetched_at:
                return (now - datetime.fromisoformat(fetched_at)) < timedelta(hours=24)
        except Exception:
            pass
    return snapshot.as_of_date >= now.date() - timedelta(days=1)


def get_ratios_and_financials(db: Session, symbol: str) -> dict[str, Any]:
    now = datetime.now(tz=timezone.utc)
    latest = db.execute(
        select(FundamentalsSnapshot).where(FundamentalsSnapshot.symbol == symbol)
        .order_by(FundamentalsSnapshot.as_of_date.desc())
    ).scalars().first()

    if latest and _snapshot_fresh(latest, now):
        return {f: getattr(latest, f) for f in [
            "pe", "ps", "ev_ebitda", "gross_margin", "operating_margin", "net_margin",
            "revenue_growth_yoy", "debt_to_equity", "fcf", "roe", "roa", "peg",
            "current_price", "price_change_pct", "week_52_high", "week_52_low",
            "forward_pe", "forward_eps", "dividend_yield", "sector", "industry",
            "earnings_growth", "recommendation_mean", "analyst_count", "target_mean_price",
        ]}

    metrics: dict[str, Any] = {k: None for k in [
        "pe", "ps", "ev_ebitda", "gross_margin", "operating_margin", "net_margin",
        "revenue_growth_yoy", "debt_to_equity", "fcf", "roe", "roa", "peg",
        "current_price", "price_change_pct", "week_52_high", "week_52_low",
        "forward_pe", "forward_eps", "dividend_yield", "sector", "industry",
    ]}

    try:
        info = yf.Ticker(symbol).get_info() or {}
        metrics.update({
            "pe": _to_float(info.get("trailingPE")),        # STRICT: trailing, nu forward
            "ps": _to_float(info.get("priceToSalesTrailing12Months")),
            "ev_ebitda": _to_float(info.get("enterpriseToEbitda")),
            "gross_margin": _to_float(info.get("grossMargins")),
            "operating_margin": _to_float(info.get("operatingMargins")),
            "net_margin": _to_float(info.get("profitMargins")),
            "revenue_growth_yoy": _to_float(info.get("revenueGrowth")),
            "debt_to_equity": _to_float(info.get("debtToEquity")),
            "fcf": _to_float(info.get("freeCashflow")),
            "roe": _to_float(info.get("returnOnEquity")),
            "roa": _to_float(info.get("returnOnAssets")),
            "peg": _to_float(info.get("pegRatio")),
            "current_price": _to_float(info.get("regularMarketPrice") or info.get("currentPrice")),
            "price_change_pct": _to_float(info.get("regularMarketChangePercent")),
            "week_52_high": _to_float(info.get("fiftyTwoWeekHigh")),
            "week_52_low": _to_float(info.get("fiftyTwoWeekLow")),
            "forward_pe": _to_float(info.get("forwardPE")),
            "forward_eps": _to_float(info.get("forwardEps")),
            "dividend_yield": _to_float(info.get("dividendYield")),
            "sector": info.get("sector"),
            "industry": info.get("industry"),
            "earnings_growth": _to_float(info.get("earningsGrowth")),
            "recommendation_mean": _to_float(info.get("recommendationMean")),
            "analyst_count": info.get("numberOfAnalystOpinions"),
            "target_mean_price": _to_float(info.get("targetMeanPrice")),
        })
    except Exception as exc:
        logger.warning("fundamentals_failed", extra={"symbol": symbol, "error": str(exc)})

    db.add(FundamentalsSnapshot(
        symbol=symbol, as_of_date=now.date(),
        notes_json=json.dumps({"fetched_at": now.isoformat(), "source": "yfinance"}),
        **{k: metrics[k] for k in metrics},
    ))
    return metrics
```

---

## app/services/ranking.py

```python
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import SettingsKV, ScoreSnapshot, Ticker, TickerDailyAgg
from app.services.finance_provider import get_ratios_and_financials
from app.services.future_scoring import compute_future_score
from app.services.reddit_scoring import get_reddit_scores


def _get_setting(db: Session, key: str, default: float) -> float:
    row = db.get(SettingsKV, key)
    return float(row.value) if row else default


def _get_bool_setting(db: Session, key: str, default: bool) -> bool:
    row = db.get(SettingsKV, key)
    return row.value.lower() in {"1", "true", "yes", "y"} if row else default


def _penalty_low_mentions(count: int, threshold: int, penalty: float) -> float:
    if count >= threshold:
        return 0.0
    return penalty * (1.0 - count / threshold)  # liniar, nu binar


def _penalty_microcap(market_cap: float | None, threshold: float, penalty: float, enabled: bool) -> float:
    if not enabled or market_cap is None or market_cap >= threshold:
        return 0.0
    return penalty


def compute_total_score(db: Session, symbol: str, settings: Settings) -> dict[str, Any]:
    weights = {
        "trend": _get_setting(db, "score.weight.trend", settings.SCORE_WEIGHT_TREND),
        "sentiment": _get_setting(db, "score.weight.sentiment", settings.SCORE_WEIGHT_SENTIMENT),
        "future": _get_setting(db, "score.weight.fundamental", settings.SCORE_WEIGHT_FUNDAMENTAL),
    }
    low_mentions_threshold = int(_get_setting(db, "score.low_mentions_threshold", settings.LOW_MENTIONS_THRESHOLD))
    low_mentions_penalty = _get_setting(db, "score.penalty.low_mentions", settings.PENALTY_LOW_MENTIONS)
    microcap_threshold = _get_setting(db, "score.microcap_threshold", settings.MICROCAP_THRESHOLD)
    microcap_penalty = _get_setting(db, "score.penalty.microcap", settings.PENALTY_MICROCAP)
    microcap_enabled = _get_bool_setting(db, "score.microcap_penalty_enabled", settings.MICROCAP_PENALTY_ENABLED)

    reddit = get_reddit_scores(db, symbol)
    fundamentals = get_ratios_and_financials(db, symbol)
    future = compute_future_score(fundamentals)

    trend_score = reddit.get("trend_score") or 0.0
    sentiment_score = reddit.get("sentiment_score") or 0.0
    future_score = future.score

    base_score = (weights["trend"] * trend_score
                  + weights["sentiment"] * sentiment_score
                  + weights["future"] * future_score)

    latest_agg = db.execute(
        select(TickerDailyAgg).where(TickerDailyAgg.symbol == symbol).order_by(TickerDailyAgg.date.desc())
    ).scalars().first()
    mentions_count = latest_agg.mentions_count if latest_agg else 0

    ticker = db.get(Ticker, symbol)
    market_cap = ticker.market_cap if ticker else None

    penalties = {
        "low_mentions": _penalty_low_mentions(mentions_count, low_mentions_threshold, low_mentions_penalty),
        "microcap": _penalty_microcap(market_cap, microcap_threshold, microcap_penalty, microcap_enabled),
    }

    total_score = max(0.0, base_score - sum(penalties.values()))

    explanation = {
        "weights": weights,
        "trend_score": trend_score,
        "sentiment_score": sentiment_score,
        "future_score": future_score,
        "future_components_used": future.components_used,
        "future_explanation": future.explanation,
        "mentions_count": mentions_count,
        "total_mentions_7d": reddit.get("total_mentions_7d", 0),
        "signal_quality": {
            "avg_quality": reddit.get("avg_quality"),
            "quality_factor": reddit.get("quality_factor"),
            "diversity_factor": reddit.get("diversity_factor"),
            "unique_authors": reddit.get("unique_authors"),
        },
        "market_cap": market_cap,
        "penalties": penalties,
        "base_score": base_score,
        "total_score": total_score,
    }

    db.add(ScoreSnapshot(
        symbol=symbol, as_of_ts=datetime.now(tz=timezone.utc),
        reddit_trend_score=trend_score, reddit_sentiment_score=sentiment_score,
        fundamental_score=future_score, penalties=sum(penalties.values()),
        total_score=total_score, explanation_json=json.dumps(explanation),
    ))

    return {"symbol": symbol, "total_score": total_score, "explanation": explanation}


def rank_all(db: Session, settings: Settings) -> list[dict[str, Any]]:
    results = []
    for ticker in db.execute(select(Ticker).where(Ticker.is_valid.is_(True))).scalars().all():
        results.append(compute_total_score(db, ticker.symbol, settings))
    db.commit()
    return results
```

---

## app/services/backtest.py

```python
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

import yfinance as yf
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import FundamentalsSnapshot, ScoreSnapshot, SignalOutcome, Ticker

logger = logging.getLogger(__name__)
BENCHMARK_SYMBOL = "SPY"
HORIZONS = (7, 30)


def capture_signals(db: Session) -> dict[str, Any]:
    """Salvează un SignalOutcome(pending) per (simbol, zi) din toate ScoreSnapshot-urile."""
    today = datetime.now(tz=timezone.utc).date()
    snapshots = db.execute(select(ScoreSnapshot).order_by(ScoreSnapshot.as_of_ts.desc())).scalars().all()

    latest_per_key: dict[tuple, ScoreSnapshot] = {}
    for snap in snapshots:
        key = (snap.symbol, snap.as_of_ts.date())
        if key not in latest_per_key:
            latest_per_key[key] = snap

    existing = {(r[0], r[1]) for r in db.execute(select(SignalOutcome.symbol, SignalOutcome.as_of_date)).all()}

    captured = 0
    for (symbol, snap_date), snap in latest_per_key.items():
        if (symbol, snap_date) in existing:
            continue
        entry_price = None
        if snap_date == today:
            ticker = db.get(Ticker, symbol)
            if ticker and ticker.current_price:
                entry_price = float(ticker.current_price)

        db.add(SignalOutcome(
            symbol=symbol, as_of_date=snap_date, as_of_ts=snap.as_of_ts,
            total_score=snap.total_score, trend_score=snap.reddit_trend_score,
            sentiment_score=snap.reddit_sentiment_score, fundamental_score=snap.fundamental_score,
            entry_price=entry_price, status="pending",
        ))
        captured += 1

    db.commit()
    return {"captured": captured, "date": today.isoformat()}


def update_outcomes(db: Session) -> dict[str, Any]:
    """Completează randamentele când fereastra +7/+30 zile s-a maturat."""
    today = datetime.now(tz=timezone.utc).date()
    pending = db.execute(select(SignalOutcome).where(SignalOutcome.status != "complete")).scalars().all()
    if not pending:
        return {"updated": 0, "completed": 0}

    earliest = min(o.as_of_date for o in pending)
    bench_hist = {}
    try:
        hist = yf.Ticker(BENCHMARK_SYMBOL).history(start=earliest.isoformat(), auto_adjust=True)
        if hist is not None and not hist.empty:
            bench_hist = {idx.date(): round(float(c), 4) for idx, c in hist["Close"].items()}
    except Exception:
        pass

    by_symbol: dict[str, list] = {}
    for o in pending:
        by_symbol.setdefault(o.symbol, []).append(o)

    updated = completed = 0
    for symbol, outcomes in by_symbol.items():
        sym_start = min(o.as_of_date for o in outcomes)
        sym_hist = {}
        try:
            h = yf.Ticker(symbol).history(start=sym_start.isoformat(), auto_adjust=True)
            if h is not None and not h.empty:
                sym_hist = {idx.date(): round(float(c), 4) for idx, c in h["Close"].items()}
        except Exception:
            pass
        if not sym_hist:
            continue

        def close_on_or_after(hist, target):
            for offset in range(7):
                p = hist.get(target + timedelta(days=offset))
                if p is not None:
                    return p
            return None

        for o in outcomes:
            changed = False
            if not o.entry_price:
                ep = close_on_or_after(sym_hist, o.as_of_date)
                if ep:
                    o.entry_price = ep
                    changed = True

            for horizon in HORIZONS:
                target = o.as_of_date + timedelta(days=horizon)
                ret_attr = f"return_{horizon}d_pct"
                if getattr(o, ret_attr) is not None or today < target:
                    continue
                future_close = close_on_or_after(sym_hist, target)
                if future_close and o.entry_price:
                    ret_pct = (future_close - o.entry_price) / o.entry_price * 100.0
                    setattr(o, ret_attr, round(ret_pct, 3))
                    bench_entry = close_on_or_after(bench_hist, o.as_of_date)
                    bench_future = close_on_or_after(bench_hist, target)
                    if bench_entry and bench_future:
                        bench_pct = (bench_future - bench_entry) / bench_entry * 100.0
                        setattr(o, f"bench_return_{horizon}d_pct", round(bench_pct, 3))
                        setattr(o, f"excess_{horizon}d_pct", round(ret_pct - bench_pct, 3))
                    changed = True

            if changed:
                updated += 1
            if all(getattr(o, f"return_{h}d_pct") is not None for h in HORIZONS):
                o.status = "complete"
                completed += 1
            elif today >= o.as_of_date + timedelta(days=max(HORIZONS) + 6):
                o.status = "complete"
            else:
                o.status = "partial"

    db.commit()
    return {"updated": updated, "completed": completed}


def compute_performance(db: Session, horizon: int = 30, buckets: int = 4) -> dict[str, Any]:
    """Corelație Spearman scor→randament + randament per quartile."""
    ret_attr = f"return_{horizon}d_pct"
    rows = db.execute(
        select(SignalOutcome).where(getattr(SignalOutcome, ret_attr).is_not(None))
    ).scalars().all()

    returns = [getattr(r, ret_attr) for r in rows]
    excess = [getattr(r, f"excess_{horizon}d_pct") for r in rows if getattr(r, f"excess_{horizon}d_pct") is not None]

    def stats(lst):
        n = len(lst)
        if n == 0:
            return {"count": 0, "avg": None, "hit_rate": None}
        s = sorted(lst)
        return {"count": n, "avg": round(sum(lst) / n, 3), "hit_rate": round(sum(1 for x in lst if x > 0) / n * 100, 1)}

    def spearman(pairs):
        n = len(pairs)
        if n < 3:
            return None
        def ranks(vals):
            order = sorted(range(n), key=lambda i: vals[i])
            r = [0.0] * n
            i = 0
            while i < n:
                j = i
                while j + 1 < n and vals[order[j+1]] == vals[order[i]]:
                    j += 1
                avg_r = (i + j) / 2.0 + 1.0
                for k in range(i, j+1):
                    r[order[k]] = avg_r
                i = j + 1
            return r
        xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
        rx, ry = ranks(xs), ranks(ys)
        mx, my = sum(rx)/n, sum(ry)/n
        cov = sum((rx[i]-mx)*(ry[i]-my) for i in range(n))
        vx = sum((r-mx)**2 for r in rx)
        vy = sum((r-my)**2 for r in ry)
        return round(cov / (vx*vy)**0.5, 3) if vx and vy else None

    correlations = {}
    for label, attr in (("total","total_score"),("trend","trend_score"),("sentiment","sentiment_score"),("fundamental","fundamental_score")):
        pairs = [(getattr(r, attr), getattr(r, ret_attr)) for r in rows if getattr(r, attr) is not None]
        correlations[label] = spearman(pairs)

    scored = sorted([r for r in rows if r.total_score is not None], key=lambda r: r.total_score)
    bucket_rows = []
    if len(scored) >= buckets:
        size = len(scored) / buckets
        for b in range(buckets):
            lo, hi = int(round(b*size)), int(round((b+1)*size)) if b < buckets-1 else len(scored)
            chunk = scored[lo:hi]
            chunk_returns = [getattr(r, ret_attr) for r in chunk]
            st = stats(chunk_returns)
            bucket_rows.append({"bucket": f"Q{b+1}", "score_min": round(chunk[0].total_score,1),
                                 "score_max": round(chunk[-1].total_score,1), **st})

    overall = stats(returns)
    overall["avg_excess"] = round(sum(excess)/len(excess), 3) if excess else None

    return {"horizon": horizon, "overall": overall, "correlations": correlations,
            "buckets": bucket_rows, "total_outcomes": len(rows),
            "pending_count": db.execute(select(SignalOutcome).where(SignalOutcome.status != "complete")).scalars().__iter__().__length_hint__()}


def run_backtest_cycle(db: Session) -> dict[str, Any]:
    return {"capture": capture_signals(db), "update": update_outcomes(db)}
```

---

## app/services/gemini_summarizer.py

```python
from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_COMMENT_URLS = [
    "https://old.reddit.com/r/{subreddit}/comments/{post_id}.json",
    "https://www.reddit.com/comments/{post_id}.json",
    "https://www.reddit.com/r/{subreddit}/comments/{post_id}.json",
]


def _clean_post_id(source_id: str) -> str:
    """Strip Reddit prefix: t3_abc123 → abc123."""
    if "_" in source_id:
        return source_id.split("_", 1)[1]
    return source_id


def _fetch_comments(subreddit: str, post_id: str, limit: int = 30) -> list[str]:
    clean_id = _clean_post_id(post_id)
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
        "Accept": "application/json",
    }
    data = None
    for url_tpl in _COMMENT_URLS:
        url = url_tpl.format(subreddit=subreddit, post_id=clean_id)
        try:
            resp = httpx.get(url, params={"limit": limit, "depth": 2, "raw_json": 1},
                             headers=headers, timeout=20, follow_redirects=True)
            if resp.status_code == 200:
                data = resp.json()
                break
        except Exception:
            continue

    if data is None:
        return []

    comments: list[str] = []
    def _extract(listing):
        if not isinstance(listing, dict):
            return
        for child in (listing.get("data") or {}).get("children") or []:
            payload = child.get("data") or {}
            body = payload.get("body", "")
            if body and body not in ("[deleted]", "[removed]") and len(body) > 10:
                comments.append(body[:500])
            if payload.get("replies"):
                _extract(payload["replies"])

    if isinstance(data, list) and len(data) >= 2:
        _extract(data[1])
    return comments[:limit]


def summarize_post_comments(subreddit: str, post_id: str, post_title: str,
                             symbol: str, api_key: str, post_body: str = "") -> dict[str, Any]:
    comments = _fetch_comments(subreddit, post_id)

    if comments:
        content = "\n".join(f"- {c}" for c in comments[:20])
        source_label = f"{len(comments)} comentarii Reddit"
        prompt = (f"Rezuma SCURT (max 4 bullet points, max 15 cuvinte fiecare) ce spun investitorii "
                  f"despre {symbol} in aceste comentarii Reddit. Doar faptele cheie.\n\n"
                  f"Post: {post_title}\n\nComentarii:\n{content}\n\nRaspunde in romana, 3-4 bullets scurte.")
    elif post_body and len(post_body.strip()) > 50:
        content = post_body[:1500]
        source_label = "continut postare"
        prompt = (f"Rezuma SCURT (max 4 bullet points, max 15 cuvinte fiecare) teza acestei postari "
                  f"despre {symbol}.\n\nTitlu: {post_title}\nContinut: {content}\n\nRaspunde in romana, 3-4 bullets scurte.")
    else:
        source_label = "analiza titlu"
        prompt = (f"Pe baza titlului '{post_title}' din r/{subreddit}, da 3 puncte scurte "
                  f"despre ce discuta investitorii legat de {symbol}. Max 12 cuvinte per bullet.\n\nRaspunde in romana.")

    try:
        import google.generativeai as genai
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel("gemini-2.5-flash")
        response = model.generate_content(
            prompt,
            generation_config=genai.types.GenerationConfig(temperature=0.2, max_output_tokens=200),
        )
        text = response.text.strip() if response.text else ""
        if not text:
            return {"error": "Gemini nu a returnat un raspuns.", "comments_count": len(comments), "source": source_label}
        return {"summary": text, "comments_count": len(comments), "source": source_label}
    except Exception as exc:
        logger.warning("gemini_summarize_failed", extra={"error": str(exc)})
        return {"error": f"Eroare Gemini: {str(exc)[:200]}", "comments_count": len(comments)}
```

---

## app/tasks/scheduler.py (rezumat — structura joburilor)

```python
# 6 joburi cu APScheduler BackgroundScheduler + locking via settings_kv

# Joburi:
# - ingest_job    → la 30 min → ingest_all_subreddits()
# - process_job   → la 30 min → process_posts() + compute_daily_aggs()
# - fundamentals_job → la 24h → get_ratios_and_financials() pentru toți tickerii
# - ranking_job   → la 60 min → rank_all()
# - earnings_job  → la 24h → get_earnings_calendar() pentru watchlist
# - backtest_job  → la 24h → run_backtest_cycle()

# Locking: _acquire_lock() stochează "job_lock:{name}" cu TTL în settings_kv
# → previne rulări paralele dacă job-ul durează mai mult decât intervalul

# Pattern job:
def _job_wrapper(name, fn, ttl_seconds=300):
    with SessionLocal() as db:
        if not _acquire_lock(db, name, ttl_seconds):
            return  # job deja rulează
        try:
            stats = fn(db)
            _record_last_run(db, name, "ok", stats)
            db.commit()
        except Exception as exc:
            _record_last_run(db, name, "error", {"error": str(exc)})
            db.rollback()
```

---

## app/web/routes.py (endpoint-uri principale)

```
GET  /                          → dashboard (scoreboard cu filtre perioadă + sursă)
GET  /ticker/{symbol}           → detaliu acțiune (hero, KPI, Future Score, charts, posturi)
GET  /performance?horizon=7|30  → backtesting analytics
GET  /watchlist                 → lista de urmărire
POST /watchlist/toggle          → toggle acțiune în watchlist (HTMX partial)
GET  /calendar                  → calendar earnings pentru watchlist
GET  /settings                  → configurare (GET + POST)
GET  /admin/status              → status joburi scheduler
POST /api/post/{source_id}/summarize → Gemini AI rezumat comentarii
GET  /export.csv                → export scor board
GET  /health                    → health check
GET  /metrics                   → Prometheus metrics
```

### _scoreboard() — funcția care alimentează dashboard-ul

```python
# Returnează lista de acțiuni cu scor, sortată descrescător
# Precompute: cel mai recent ScoreSnapshot per ticker din fereastra de timp
# Precompute: suma mențiunilor din ticker_daily_aggs pentru perioada selectată
# Precompute: ultimul FundamentalsSnapshot per ticker (batch query)
# Returnează: symbol, company_name, total_score, trend_score, sentiment_score,
#             fundamental_score, mentions, current_price, price_change_pct,
#             sector, market_cap, upside_pct, earnings_growth_pct,
#             revenue_growth_pct, analyst_label, analyst_count, peg
```

### summarize_post endpoint

```python
@router.post("/api/post/{source_id}/summarize")
def summarize_post(source_id: str, db: Session = Depends(get_db)):
    # 1. Găsește postarea în DB
    # 2. Verifică GEMINI_API_KEY configurat
    # 3. Găsește tickerele asociate postării
    # 4. Apelează summarize_post_comments()
    # 5. Returnează JSONResponse cu summary sau error
```

---

## Migrări Alembic (istoricul schimbărilor DB)

```
0001_create_tables.py            → tabele inițiale: posts, comments, tickers, mentions, daily_aggs, score_snapshots, watchlist, earnings, settings_kv, subreddit_configs
0002_add_fundamentals_fields.py  → fundamentals_snapshots: current_price, price_change_pct, week_52_high/low, forward_pe, forward_eps, dividend_yield, sector, industry; tickers: current_price, sector
0003_add_future_fields.py        → fundamentals_snapshots: earnings_growth, recommendation_mean, analyst_count, target_mean_price
0004_add_signal_outcomes.py      → tabel signal_outcomes pentru backtesting
0005_add_signal_quality_fields.py → ticker_daily_aggs: unique_authors_count, wt_sentiment, avg_quality, trend_24h, trend_7d; ticker_mentions: quality_score
```

---

## Configurare `.env` (exemplu complet)

```env
DATABASE_URL=sqlite:///./data/app.db
AUTO_CREATE_DB=true

SUBREDDITS=wallstreetbets,stocks,investing,valueinvesting,ValueInvesting,DueDiligence,StockMarket,dividends
REDDIT_LISTING=hot
REDDIT_LIMIT=100
REDDIT_MAX_PAGES=3
STORE_SELFTEXT=true
REDDIT_USER_AGENT=invest2-mvp (public json)
REDDIT_MIN_DELAY_SECONDS=1.2
REDDIT_MAX_REQUESTS_PER_MIN=60

GEMINI_API_KEY=<cheia_ta>   # de la aistudio.google.com/apikey — NICIODATĂ nu o împărți

SCORE_WEIGHT_TREND=0.20         # 20% semnal Reddit trend
SCORE_WEIGHT_SENTIMENT=0.10     # 10% semnal Reddit sentiment
SCORE_WEIGHT_FUNDAMENTAL=0.70   # 70% Future Score

LOW_MENTIONS_THRESHOLD=5
PENALTY_LOW_MENTIONS=10.0
MICROCAP_THRESHOLD=2000000000   # $2B
PENALTY_MICROCAP=10.0
MICROCAP_PENALTY_ENABLED=true

FUNDAMENTALS_INTERVAL_HOURS=24
RANKING_INTERVAL_MIN=60
BACKTEST_INTERVAL_HOURS=24
SCHEDULER_ENABLED=true
METRICS_ENABLED=true
```

---

## Probleme cunoscute și limitări tehnice

| Problemă | Cauză | Impact |
|---|---|---|
| Future Score = 0 pentru ~40% din acțiuni | yfinance nu returnează date analyst pentru small caps | Aceste acțiuni sunt sub-evaluate în ranking |
| Reddit 403 la fetch comentarii | Reddit blochează crawler-ele | Gemini AI face fallback la selftext sau titlu |
| yfinance rate limit | Prea multe cereri rapid | Cache 24h rezolvă; fundamentals_job poate fi lent |
| False positives tickers | Cuvinte comune valide în yfinance | Exclusion list + filtre preț/market cap |
| Teste picate | `compute_fundamental_score` redenumit `compute_future_score` | Datorie tehnică nerezolvată |
| Backtesting date insuficiente | Aplicație relativ nouă | Rezultate statistice nesemnificative momentan |
| SQLite concurență | Un singur writer | WAL mode rezolvă parțial; la >10 useri simultan → migrare Postgres |
