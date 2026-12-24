"""Interogări de citire pentru paginile web (fără apeluri de rețea)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.db.models import (
    FundamentalsSnapshot,
    RedditAttention,
    ScoreSnapshot,
    SocialPost,
    SubredditConfig,
    Ticker,
    TickerDailyAgg,
    TickerMention,
    WatchlistItem,
)
from app.services.reddit_attention import attention_signal

PERIODS = {"1d": 1, "7d": 7, "14d": 14, "30d": 30}
DEFAULT_PERIOD = "30d"


def period_days(period: str | None) -> int:
    return PERIODS.get(period or DEFAULT_PERIOD, PERIODS[DEFAULT_PERIOD])


def sentiment_label(value: float | None) -> str:
    if value is None:
        return "neutral"
    if value >= 0.05:
        return "positive"
    if value <= -0.05:
        return "negative"
    return "neutral"


def parse_explanation(snapshot: ScoreSnapshot | None) -> dict[str, Any]:
    if snapshot is None or not snapshot.explanation_json:
        return {}
    try:
        data = json.loads(snapshot.explanation_json)
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def active_watchlist_symbols(db: Session) -> set[str]:
    return set(db.execute(select(WatchlistItem.symbol).where(WatchlistItem.active.is_(True))).scalars().all())


def _latest_snapshots(db: Session, since: datetime, symbol: str | None = None) -> list[ScoreSnapshot]:
    latest = select(ScoreSnapshot.symbol, func.max(ScoreSnapshot.as_of_ts).label("max_ts")).where(
        ScoreSnapshot.as_of_ts >= since)
    if symbol is not None:
        latest = latest.where(ScoreSnapshot.symbol == symbol)
    latest = latest.group_by(ScoreSnapshot.symbol).subquery()
    return list(db.execute(
        select(ScoreSnapshot)
        .join(latest, and_(ScoreSnapshot.symbol == latest.c.symbol, ScoreSnapshot.as_of_ts == latest.c.max_ts))
        .join(Ticker, Ticker.symbol == ScoreSnapshot.symbol)
        .where(Ticker.is_valid.is_(True))
    ).scalars().all())


def _latest_fundamentals(db: Session, symbols: list[str]) -> dict[str, FundamentalsSnapshot]:
    if not symbols:
        return {}
    latest = (
        select(FundamentalsSnapshot.symbol, func.max(FundamentalsSnapshot.id).label("max_id"))
        .where(FundamentalsSnapshot.symbol.in_(symbols))
        .group_by(FundamentalsSnapshot.symbol)
        .subquery()
    )
    rows = db.execute(select(FundamentalsSnapshot).join(latest, FundamentalsSnapshot.id == latest.c.max_id)).scalars()
    return {f.symbol: f for f in rows}


def latest_apewisdom_rows(db: Session, fresh_days: int = 2,
                          symbol: str | None = None) -> dict[str, tuple[int, int | None]]:
    """symbol → (mentions in the past 24 hours, mentions in the 24 hours before), from the newest ApeWisdom snapshot
    of the last `fresh_days` days."""
    since = datetime.now(tz=timezone.utc).date() - timedelta(days=fresh_days)
    query = select(RedditAttention.symbol, RedditAttention.mentions, RedditAttention.mentions_24h_ago).where(
        RedditAttention.date >= since)
    if symbol is not None:
        query = query.where(RedditAttention.symbol == symbol)
    rows = db.execute(query.order_by(RedditAttention.date)).all()
    return {symbol: (int(m or 0), ago) for symbol, m, ago in rows}  # later dates overwrite earlier ones


def latest_apewisdom(db: Session, fresh_days: int = 2) -> dict[str, int]:
    """symbol → mentions in the past 24 hours, from the newest ApeWisdom snapshot of the last `fresh_days` days."""
    return {symbol: m for symbol, (m, _ago) in latest_apewisdom_rows(db, fresh_days).items()}


def _change_pct(now: int, before: int | None) -> float | None:
    return round((now / before - 1) * 100, 1) if before else None


def _mention_counts(db: Session, since: datetime, symbol: str | None = None) -> dict[str, int]:
    query = select(TickerDailyAgg.symbol, func.sum(TickerDailyAgg.mentions_count)).where(
        TickerDailyAgg.date >= since.date())
    if symbol is not None:
        query = query.where(TickerDailyAgg.symbol == symbol)
    return dict(db.execute(query.group_by(TickerDailyAgg.symbol)).all())


def _source_symbols(db: Session, source: str, since: datetime, ape_map: dict[str, int],
                    symbol: str | None = None) -> set[str] | None:
    """The symbols the chosen source mentioned in the period; None = every source."""
    if source == "apewisdom":
        return set(ape_map)
    if not source or source == "all":
        return None
    query = select(TickerMention.symbol).where(TickerMention.source == source, TickerMention.created_utc >= since)
    if symbol is not None:
        query = query.where(TickerMention.symbol == symbol)
    return set(db.execute(query.distinct()).scalars().all())


def _board_row(snapshot: ScoreSnapshot, mentions: int, ape_rows: dict[str, tuple[int, int | None]],
               in_watchlist: bool, ticker: Ticker | None, fund: FundamentalsSnapshot | None) -> dict[str, Any]:
    symbol = snapshot.symbol
    ape = ape_rows[symbol][0] if symbol in ape_rows else None
    expl = parse_explanation(snapshot)
    fe = expl.get("future_explanation") or {}
    return {
        "symbol": symbol,
        "company_name": ticker.company_name if ticker else None,
        "total_score": snapshot.total_score,
        "trend_score": snapshot.reddit_trend_score,
        "sentiment_score": snapshot.reddit_sentiment_score,
        "fundamental_score": snapshot.fundamental_score,
        "momentum_score": snapshot.momentum_score,
        "revision_score": snapshot.revision_score,
        "quality_score": snapshot.quality_score,
        "insider_score": snapshot.insider_score,
        "mentions": mentions,
        "ape_mentions": ape,
        "ape_change_pct": _change_pct(*ape_rows[symbol]) if symbol in ape_rows else None,
        "total_mentions_7d": expl.get("total_mentions_7d", mentions),
        "as_of_ts": snapshot.as_of_ts,
        "in_watchlist": in_watchlist,
        "current_price": (fund.current_price if fund and fund.current_price is not None
                          else (ticker.current_price if ticker else None)),
        "sector": ticker.sector if ticker else None,
        "market_cap": ticker.market_cap if ticker else None,
        "price_change_pct": fund.price_change_pct if fund else None,
        "upside_pct": (fe.get("analyst_upside") or {}).get("upside_pct"),
        "earnings_growth_pct": (fe.get("earnings_growth") or {}).get("value_pct"),
        "revenue_growth_pct": (fe.get("revenue_growth") or {}).get("value_pct"),
        "analyst_label": (fe.get("analyst_consensus") or {}).get("label"),
        "analyst_count": (fe.get("analyst_consensus") or {}).get("analyst_count"),
        "peg": (fe.get("peg") or {}).get("value"),
        "data_coverage": expl.get("future_data_coverage"),
        "hype_risk": expl.get("hype_risk") or {},
    }


def _kept(symbol: str, mentions: int, ape: int | None, min_mentions: int, source_symbols: set[str] | None) -> bool:
    return (source_symbols is None or symbol in source_symbols) and max(mentions, ape or 0) >= min_mentions


def scoreboard(db: Session, days: int, min_mentions: int, source: str) -> list[dict[str, Any]]:
    """The latest score of each valid ticker in the period, with its mentions in the period."""
    since_dt = datetime.now(tz=timezone.utc) - timedelta(days=days)
    snapshots = _latest_snapshots(db, since_dt)
    symbols = [s.symbol for s in snapshots]
    mentions_map = _mention_counts(db, since_dt)
    # ApeWisdom (D2): the latest 24-hour mention count of each symbol, from a snapshot of the last 2 days
    ape_rows = latest_apewisdom_rows(db)
    ape_map = {symbol: m for symbol, (m, _ago) in ape_rows.items()}
    source_symbols = _source_symbols(db, source, since_dt, ape_map)
    watchlist = active_watchlist_symbols(db)
    tickers = {t.symbol: t for t in db.execute(select(Ticker).where(Ticker.symbol.in_(symbols))).scalars()} if symbols else {}
    fundamentals = _latest_fundamentals(db, symbols)

    rows: list[dict[str, Any]] = []
    for snapshot in snapshots:
        symbol = snapshot.symbol
        mentions = int(mentions_map.get(symbol) or 0)
        if not _kept(symbol, mentions, ape_map.get(symbol), min_mentions, source_symbols):
            continue
        rows.append(_board_row(snapshot, mentions, ape_rows, symbol in watchlist, tickers.get(symbol),
                               fundamentals.get(symbol)))
    rows.sort(key=lambda r: r.get("total_score") or 0.0, reverse=True)
    return rows


def scoreboard_row(db: Session, symbol: str, days: int, min_mentions: int, source: str) -> dict[str, Any] | None:
    """The ranking row of one symbol, read for that symbol only (the detail panel on every arrow key, WP-02):
    the same dict as its row in scoreboard(), or None when the symbol is not in the ranking with these filters."""
    since_dt = datetime.now(tz=timezone.utc) - timedelta(days=days)
    snapshots = _latest_snapshots(db, since_dt, symbol=symbol)
    if not snapshots:
        return None
    snapshot = snapshots[0]
    mentions = int(_mention_counts(db, since_dt, symbol).get(symbol) or 0)
    ape_rows = latest_apewisdom_rows(db, symbol=symbol)
    ape_map = {s: m for s, (m, _ago) in ape_rows.items()}
    if not _kept(symbol, mentions, ape_map.get(symbol), min_mentions,
                 _source_symbols(db, source, since_dt, ape_map, symbol)):
        return None
    watched = db.get(WatchlistItem, symbol)
    return _board_row(snapshot, mentions, ape_rows, bool(watched and watched.active), db.get(Ticker, symbol),
                      _latest_fundamentals(db, [symbol]).get(symbol))


def scoreboard_position(db: Session, days: int, score: float | None) -> int | None:
    """1 + the number of valid tickers whose latest score in the period is higher (one COUNT, no JSON): the place in
    the ranking when the page did not send it. The mention / source filters are not applied here."""
    if score is None:
        return None
    since_dt = datetime.now(tz=timezone.utc) - timedelta(days=days)
    latest = (select(ScoreSnapshot.symbol, func.max(ScoreSnapshot.as_of_ts).label("max_ts"))
              .where(ScoreSnapshot.as_of_ts >= since_dt).group_by(ScoreSnapshot.symbol).subquery())
    higher = db.scalar(
        select(func.count()).select_from(ScoreSnapshot)
        .join(latest, and_(ScoreSnapshot.symbol == latest.c.symbol, ScoreSnapshot.as_of_ts == latest.c.max_ts))
        .join(Ticker, Ticker.symbol == ScoreSnapshot.symbol)
        .where(Ticker.is_valid.is_(True), ScoreSnapshot.total_score > score))
    return int(higher or 0) + 1


def overview(db: Session, limit: int = 12) -> dict[str, Any]:
    subreddits = db.execute(select(SubredditConfig).order_by(SubredditConfig.subreddit)).scalars().all()
    posts_rows = db.execute(
        select(SocialPost).order_by(SocialPost.created_utc.desc().nulls_last()).limit(limit)
    ).scalars().all()

    post_ids = [p.source_id for p in posts_rows]
    ticker_map: dict[str, list[dict]] = {pid: [] for pid in post_ids}
    if post_ids:
        mentions = db.execute(
            select(TickerMention).where(TickerMention.post_source_id.in_(post_ids), TickerMention.source_type == "post")
        ).scalars().all()
        for mention in mentions:
            ticker_map[mention.post_source_id].append(
                {"symbol": mention.symbol, "sentiment": sentiment_label(mention.sentiment_compound)}
            )

    posts = [{
        "id": p.source_id,
        "subreddit": p.subreddit or "N/A",
        "title": p.title,
        "url": p.url,
        "created_utc": p.created_utc,
        "score": p.score,
        "num_comments": p.num_comments,
        "tickers": ticker_map.get(p.source_id, []),
    } for p in posts_rows]
    return {"subreddits": subreddits, "posts": posts}


def latest_score(db: Session, symbol: str) -> ScoreSnapshot | None:
    return db.execute(
        select(ScoreSnapshot).where(ScoreSnapshot.symbol == symbol).order_by(ScoreSnapshot.as_of_ts.desc()).limit(1)
    ).scalars().first()


def reddit_signal(db: Session, symbol: str) -> dict[str, Any] | None:
    """The symbol's Reddit signal for the analysis page (ANL-17): latest score and its parts, mentions, hype risk.
    Database only (no network); None when the symbol was never scored or mentioned."""
    snapshot = latest_score(db, symbol)
    since = datetime.now(tz=timezone.utc).date() - timedelta(days=30)
    mentions_30d = int(db.scalar(select(func.sum(TickerDailyAgg.mentions_count))
                                 .where(TickerDailyAgg.symbol == symbol, TickerDailyAgg.date >= since)) or 0)
    ape = attention_signal(db, symbol)
    if snapshot is None and not mentions_30d and not ape:
        return None
    expl = parse_explanation(snapshot)
    raw = expl.get("sentiment_raw")
    return {
        "as_of": snapshot.as_of_ts if snapshot else None,
        "total_score": snapshot.total_score if snapshot else None,
        "trend_score": snapshot.reddit_trend_score if snapshot else None,
        "sentiment_score": snapshot.reddit_sentiment_score if snapshot else None,
        "sentiment_raw": raw,
        "sentiment": sentiment_label(raw),
        # the posts the app read itself (total_mentions_7d is ApeWisdom's estimate when the trend comes from it)
        "mentions_7d": expl.get("own_mentions_7d", expl.get("total_mentions_7d")),
        "mentions_30d": mentions_30d,
        "hype_risk": expl.get("hype_risk") or {},
        "attention": expl.get("attention") or {},
        "apewisdom": ape,
        "trend_source": expl.get("trend_source", "own"),
    }


def chart_series(db: Session, symbol: str, days: int = 30) -> dict[str, list]:
    since = datetime.now(tz=timezone.utc).date() - timedelta(days=days)
    rows = db.execute(
        select(TickerDailyAgg)
        .where(TickerDailyAgg.symbol == symbol, TickerDailyAgg.date >= since)
        .order_by(TickerDailyAgg.date)
    ).scalars().all()
    return {
        "dates": [r.date.isoformat() for r in rows],
        "mentions": [r.mentions_count for r in rows],
        "sentiment": [round(r.avg_sentiment or 0.0, 3) for r in rows],
    }


def posts_for_symbol(db: Session, symbol: str, limit: int = 20) -> list[SocialPost]:
    mentioned = select(TickerMention.post_source_id).where(TickerMention.symbol == symbol).distinct()
    return list(db.execute(
        select(SocialPost)
        .where(SocialPost.source_id.in_(mentioned))
        .order_by(SocialPost.created_utc.desc().nulls_last())
        .limit(limit)
    ).scalars().all())
