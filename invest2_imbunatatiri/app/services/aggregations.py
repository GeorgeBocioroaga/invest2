from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import SocialComment, SocialPost, Ticker, TickerDailyAgg, TickerMention
from app.services.sentiment import analyze_sentiment
from app.services.ticker_extractor import extract_tickers
from app.services.ticker_validator import verify_ticker

# SQLite are limită de ~999 parametri per query → chunk-uim listele IN(...)
_SQL_IN_CHUNK = 800


def _chunks(ids: Iterable[str], size: int = _SQL_IN_CHUNK):
    items = [i for i in ids if i]
    for i in range(0, len(items), size):
        yield items[i:i + size]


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

    # FIX 2026-06: mențiunile din comentarii primeau subreddit=None.
    # Preluăm subreddit-ul postării părinte (batch query, chunk-uit).
    post_subreddit: dict[str, str | None] = {}
    comment_post_ids = {c.post_source_id for c in comments if c.post_source_id}
    for chunk in _chunks(comment_post_ids):
        rows = db.execute(
            select(SocialPost.source_id, SocialPost.subreddit).where(SocialPost.source_id.in_(chunk))
        ).all()
        post_subreddit.update({sid: sub for sid, sub in rows})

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
                source="reddit_public_json",
                subreddit=post_subreddit.get(comment.post_source_id),
                sentiment_compound=sentiment.compound, quality_score=None, source_type="comment",
            ))
            mentions_added += 1

    db.commit()
    return {"posts_processed": len(posts), "comments_processed": len(comments), "mentions_added": mentions_added}


def _load_author_maps(db: Session, post_ids: set[str], comment_ids: set[str]) -> tuple[dict, dict]:
    """Hărți source_id → author pentru postări și comentarii (batch, chunk-uit)."""
    post_author: dict[str, str | None] = {}
    for chunk in _chunks(post_ids):
        rows = db.execute(
            select(SocialPost.source_id, SocialPost.author).where(SocialPost.source_id.in_(chunk))
        ).all()
        post_author.update({sid: a for sid, a in rows})
    comment_author: dict[str, str | None] = {}
    for chunk in _chunks(comment_ids):
        rows = db.execute(
            select(SocialComment.source_id, SocialComment.author).where(SocialComment.source_id.in_(chunk))
        ).all()
        comment_author.update({sid: a for sid, a in rows})
    return post_author, comment_author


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

    # FIX 2026-06: unique_authors_count nu era niciodată calculat, deși modelul
    # are coloana și reddit_scoring o folosește pentru diversity factor (anti-pump).
    # Acum factorul de diversitate funcționează pe autori reali, nu doar pe postări.
    post_author, comment_author = _load_author_maps(
        db,
        {m.post_source_id for m in mentions if m.post_source_id},
        {m.comment_source_id for m in mentions if m.comment_source_id},
    )

    updated = 0
    for (symbol, day), items in by_symbol_date.items():
        mentions_count = len(items)
        unique_posts = len({m.post_source_id for m in items if m.post_source_id})

        authors = set()
        for m in items:
            author = comment_author.get(m.comment_source_id) if m.comment_source_id else post_author.get(m.post_source_id)
            if author and author not in ("[deleted]", "AutoModerator"):
                authors.add(author)
        unique_authors = len(authors) if authors else None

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
        agg.unique_authors_count = unique_authors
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
