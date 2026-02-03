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


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _quality_score(post: SocialPost) -> float:
    score = post.score or 0
    comments = post.num_comments or 0
    base = 0.4
    base += min(score / 1000.0, 0.4)
    base += min(comments / 500.0, 0.2)
    return _clamp(base, 0.0, 1.0)


def process_posts(db: Session, settings: Settings) -> dict:
    now = datetime.now(tz=timezone.utc)
    lookback = now - timedelta(days=7)

    posts = (
        db.execute(select(SocialPost).where(SocialPost.created_utc >= lookback)).scalars().all()
    )
    comments = (
        db.execute(select(SocialComment).where(SocialComment.created_utc >= lookback)).scalars().all()
    )

    mentions_added = 0
    tickers_seen = 0
    valid_cache: dict[str, bool] = {}

    for post in posts:
        text = f"{post.title}\n{post.body or ''}".strip()
        if not text:
            continue
        sentiment = analyze_sentiment(text)
        quality = _quality_score(post)

        matches = extract_tickers(text, settings.ticker_exclusions_set)
        for match in matches:
            tickers_seen += 1
            cached = valid_cache.get(match.symbol)
            if cached is None:
                valid, _meta = verify_ticker(db, match.symbol)
                valid_cache[match.symbol] = valid
            else:
                valid = cached
            if not valid:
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

            mention = TickerMention(
                symbol=match.symbol,
                post_source_id=post.source_id,
                comment_source_id=None,
                created_utc=post.created_utc,
                source=post.source,
                subreddit=post.subreddit,
                sentiment_compound=sentiment.compound,
                quality_score=quality,
                source_type="post",
            )
            db.add(mention)
            mentions_added += 1

    for comment in comments:
        if not comment.body:
            continue
        text = comment.body
        sentiment = analyze_sentiment(text)
        matches = extract_tickers(text, settings.ticker_exclusions_set)
        for match in matches:
            tickers_seen += 1
            cached = valid_cache.get(match.symbol)
            if cached is None:
                valid, _meta = verify_ticker(db, match.symbol)
                valid_cache[match.symbol] = valid
            else:
                valid = cached
            if not valid:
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

            mention = TickerMention(
                symbol=match.symbol,
                post_source_id=comment.post_source_id,
                comment_source_id=comment.source_id,
                created_utc=comment.created_utc,
                source="reddit_public_json",
                subreddit=None,
                sentiment_compound=sentiment.compound,
                quality_score=None,
                source_type="comment",
            )
            db.add(mention)
            mentions_added += 1

    for ticker in db.execute(select(Ticker)).scalars().all():
        if ticker.last_seen is None:
            ticker.last_seen = now

    db.commit()

    return {
        "posts_processed": len(posts),
        "comments_processed": len(comments),
        "tickers_seen": tickers_seen,
        "mentions_added": mentions_added,
    }


def _compute_slope(values: list[int]) -> float | None:
    if len(values) < 2:
        return None
    n = len(values)
    x = list(range(n))
    x_mean = mean(x)
    y_mean = mean(values)
    num = sum((xi - x_mean) * (yi - y_mean) for xi, yi in zip(x, values))
    den = sum((xi - x_mean) ** 2 for xi in x)
    if den == 0:
        return None
    return num / den


def compute_daily_aggs(db: Session) -> dict:
    now = datetime.now(tz=timezone.utc)
    start = (now - timedelta(days=7)).date()

    mentions = (
        db.execute(
            select(TickerMention).where(
                TickerMention.created_utc.is_not(None),
                TickerMention.created_utc >= now - timedelta(days=7),
            )
        )
        .scalars()
        .all()
    )

    by_symbol_date: dict[tuple[str, datetime.date], list[TickerMention]] = defaultdict(list)
    for mention in mentions:
        if mention.created_utc is None:
            continue
        day = mention.created_utc.date()
        if day < start:
            continue
        by_symbol_date[(mention.symbol, day)].append(mention)

    updated = 0
    for (symbol, day), items in by_symbol_date.items():
        mentions_count = len(items)
        unique_posts = len({m.post_source_id for m in items if m.post_source_id})
        sentiments = [m.sentiment_compound for m in items if m.sentiment_compound is not None]
        avg_sentiment = sum(sentiments) / len(sentiments) if sentiments else None

        agg = db.get(TickerDailyAgg, {"symbol": symbol, "date": day})
        if not agg:
            agg = TickerDailyAgg(symbol=symbol, date=day)
            db.add(agg)
        agg.mentions_count = mentions_count
        agg.unique_posts_count = unique_posts
        agg.avg_sentiment = avg_sentiment
        updated += 1

    db.commit()

    # trend calculations
    trends_updated = 0
    symbols = {symbol for symbol, _ in by_symbol_date.keys()}
    for symbol in symbols:
        daily = (
            db.execute(
                select(TickerDailyAgg)
                .where(TickerDailyAgg.symbol == symbol)
                .order_by(TickerDailyAgg.date)
            )
            .scalars()
            .all()
        )
        if not daily:
            continue

        counts = [row.mentions_count for row in daily[-7:]]
        avg_daily = sum(counts) / len(counts) if counts else 0

        last_24h_mentions = (
            db.execute(
                select(TickerMention)
                .where(
                    TickerMention.symbol == symbol,
                    TickerMention.created_utc >= now - timedelta(hours=24),
                )
            )
            .scalars()
            .all()
        )
        last_24h_count = len(last_24h_mentions)

        trend_24h = (last_24h_count / avg_daily) if avg_daily > 0 else None
        trend_7d = _compute_slope(counts)

        latest = daily[-1]
        latest.trend_24h = trend_24h
        latest.trend_7d = trend_7d
        trends_updated += 1

    db.commit()

    return {"daily_aggs_updated": updated, "trends_updated": trends_updated}
