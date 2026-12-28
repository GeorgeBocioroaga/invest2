from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, Index, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.thesis_models import InvestmentThesis, MarketAlert, ThesisJournalEntry  # noqa: F401 - registered, re-exported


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
    # when the ticker extraction last read this post (WP-03): the job reads only posts without it (migration 0012)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("source", "source_id", name="uq_social_posts_source_id"),
        Index("ix_social_posts_source_created", "source", "created_utc"),
        Index("ix_social_posts_created", "created_utc"),
    )


class SocialComment(Base):
    __tablename__ = "social_comments"

    source_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    post_source_id: Mapped[str] = mapped_column(ForeignKey("social_posts.source_id"), index=True)
    author: Mapped[str | None] = mapped_column(String(80), nullable=True)
    body: Mapped[str] = mapped_column(Text)
    created_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # as on posts

    __table_args__ = (Index("ix_social_comments_created", "created_utc"),)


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


class RedditAttention(Base):
    """Mentions of a ticker across Reddit from ApeWisdom (all stock subreddits, posts and comments, past 24 hours),
    one row per day and symbol: the latest snapshot of that day. No foreign key: a symbol may not be validated yet."""

    __tablename__ = "reddit_attention"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(10), primary_key=True, index=True)
    source: Mapped[str] = mapped_column(String(20), default="apewisdom")
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mentions: Mapped[int] = mapped_column(Integer, default=0)  # in the 24 hours before fetched_at
    upvotes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mentions_24h_ago: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rank_24h_ago: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RedditHistoryDaily(Base):
    """Historical Reddit mentions (Arctic Shift archive, post titles): per day, subreddit and symbol, how many posts
    named the ticker, their summed score and summed VADER tone. Aggregates only; the posts themselves are not kept."""

    __tablename__ = "reddit_history_daily"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    subreddit: Mapped[str] = mapped_column(String(80), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(10), primary_key=True, index=True)
    posts: Mapped[int] = mapped_column(Integer, default=0)
    score_sum: Mapped[int] = mapped_column(Integer, default=0)
    sentiment_sum: Mapped[float] = mapped_column(Float, default=0.0)


class SubredditDailyPosts(Base):
    """How many posts a subreddit had on a day in the Arctic Shift archive (to normalise the mentions)."""

    __tablename__ = "subreddit_daily_posts"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    subreddit: Mapped[str] = mapped_column(String(80), primary_key=True)
    posts: Mapped[int] = mapped_column(Integer, default=0)


class DailyPrice(Base):
    """Daily closing prices (yfinance) for the historical backtest."""

    __tablename__ = "daily_prices"

    symbol: Mapped[str] = mapped_column(String(10), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    close: Mapped[float] = mapped_column(Float)

    __table_args__ = (Index("ix_daily_prices_date", "date"),)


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
    pe: Mapped[float | None] = mapped_column(Float, nullable=True)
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
    fundamental_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    momentum_score: Mapped[float | None] = mapped_column(Float, nullable=True)  # price momentum, 0-100 (migration 0011)
    # migration 0013; NULL = no data for that factor
    revision_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    insider_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    penalties: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    explanation_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (Index("ix_score_symbol_ts", "symbol", "as_of_ts"), Index("ix_score_snapshots_ts", "as_of_ts"))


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


class SignalOutcome(Base):
    """Leagă un scor de la un moment dat de randamentul prețului la +7/+30 zile.

    Permite backtesting: răspunde la întrebarea „scorul prezice mișcarea prețului?".
    Componentele (trend/sentiment/fundamental) sunt stocate separat ca să putem
    măsura puterea predictivă a fiecăreia și să calibrăm weights-urile.
    """

    __tablename__ = "signal_outcomes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(ForeignKey("tickers.symbol"), index=True)
    as_of_date: Mapped[date] = mapped_column(Date)
    as_of_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    total_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    trend_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    sentiment_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    fundamental_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    momentum_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    revision_score: Mapped[float | None] = mapped_column(Float, nullable=True)  # 0013
    quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    insider_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    mentions: Mapped[int | None] = mapped_column(Integer, nullable=True)

    entry_price: Mapped[float | None] = mapped_column(Float, nullable=True)

    return_7d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    return_30d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    bench_return_7d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    bench_return_30d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    excess_7d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    excess_30d_pct: Mapped[float | None] = mapped_column(Float, nullable=True)

    # {"returns": {"1": {"ret", "excess"}, "5": …, "10": …, "20": …}, "prior_pct": return of the 20 days before}
    extra_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("symbol", "as_of_date", name="uq_signal_outcome_symbol_date"),
        Index("ix_signal_outcomes_status_date", "status", "as_of_date"),
    )


class SettingsKV(Base):
    __tablename__ = "settings_kv"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CompanyAnalysis(Base):
    """Analiza completă a unei companii (/analiza/{simbol}), păstrată ca JSON.

    Se regenerează la cerere; cache-ul de ANALYSIS_CACHE_HOURS evită apeluri repetate
    la Gemini / SEC / yfinance.
    """

    __tablename__ = "company_analyses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(10), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="ok")
    payload_json: Mapped[str] = mapped_column(Text)

    __table_args__ = (Index("ix_company_analyses_symbol_created", "symbol", "created_at"),)


class AnalysisRun(Base):
    """One attempt to generate an analysis, run in the background (app/services/analysis/runs.py).

    status: queued → running → done / done_partial / failed / cancelled; cancelling while stopping;
    interrupted = the app stopped mid-run (it can be resumed; finished stages are reused).
    """

    __tablename__ = "analysis_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(10), index=True)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    options_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    progress_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    analysis_id: Mapped[int | None] = mapped_column(ForeignKey("company_analyses.id"), nullable=True)

    __table_args__ = (Index("ix_analysis_runs_symbol_created", "symbol", "created_at"),)


class AnalysisRunStage(Base):
    """The output of a finished stage of a run (web research, Gemini research, report), reused on resume."""

    __tablename__ = "analysis_run_stages"

    run_id: Mapped[int] = mapped_column(ForeignKey("analysis_runs.id"), primary_key=True)
    stage: Mapped[str] = mapped_column(String(30), primary_key=True)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    data_json: Mapped[str] = mapped_column(Text)
