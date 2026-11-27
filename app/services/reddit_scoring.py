from __future__ import annotations

import math
import re
from collections.abc import Mapping
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import SocialComment, SocialPost, TickerDailyAgg, TickerMention
from app.services.reddit_attention import attention_signal
from app.services.runtime_settings import subreddit_weights as load_subreddit_weights


def _burst_multiplier(history_counts: list[int], current_count: int,
                      sensitivity: float = 0.15, lo: float = 0.5, hi: float = 2.0) -> float:
    """
    Detectare spike statistică (2026-06).

    Înlocuiește raportul simplu `azi / media_7d` (trend_24h) cu un z-score:
        z = (azi - media_istoric) / deviația_standard_istoric

    De ce: raportul simplu nu distinge între un ticker care variază natural mult
    (ex: 5→10 mențiuni = ×2, dar normal pentru el) și un spike real anormal.
    Z-score-ul normalizează la volatilitatea proprie a tickerului → mai puține
    alarme false, spike-urile reale ies în evidență.

    Multiplicator: 1 + sensitivity × z, clampat [lo, hi].
    Istoric constant (std≈0): boost modest dacă azi > medie, altfel neutru.
    """
    hist = [max(0, int(h)) for h in history_counts]
    if not hist:
        return 1.0
    n = len(hist)
    mean = sum(hist) / n
    variance = sum((h - mean) ** 2 for h in hist) / n
    std = variance ** 0.5
    if std < 1e-9:
        return min(hi, 1.3) if current_count > mean else 1.0
    z = (current_count - mean) / std
    return max(lo, min(hi, 1.0 + sensitivity * z))


# SCR-08: options wording in the Reddit texts (the plural / explicit forms only: "put" and "call" alone are common
# verbs). An approximate indicator, shown apart, never part of the score.
_CALLS_RE = re.compile(r"\b(?:calls|call options?|leaps)\b", re.IGNORECASE)
_PUTS_RE = re.compile(r"\b(?:puts|put options?)\b", re.IGNORECASE)
BASELINE_DAYS = 30
BASELINE_MIN_MENTIONS = 5  # below this the 30-day average is too thin to say what is "abnormal"


def options_mentions(db: Session, symbol: str, since: datetime) -> tuple[int, int]:
    """(mentions whose text speaks of calls, of puts) since `since`: a comment's body, else the post's title + body."""
    rows = db.execute(
        select(TickerMention.source_type, SocialPost.title, SocialPost.body, SocialComment.body)
        .outerjoin(SocialComment, SocialComment.source_id == TickerMention.comment_source_id)
        .outerjoin(SocialPost, SocialPost.source_id == TickerMention.post_source_id)
        .where(TickerMention.symbol == symbol, TickerMention.created_utc >= since)
    ).all()
    calls = puts = 0
    for source_type, title, body, comment in rows:
        text = (comment or "") if source_type == "comment" else f"{title or ''} {body or ''}"
        calls += bool(_CALLS_RE.search(text))
        puts += bool(_PUTS_RE.search(text))
    return calls, puts


def covered_days(db: Session, start: date, end: date) -> set[date]:
    """The days in [start, end] on which the app collected any Reddit post (it collects only while it runs)."""
    day = func.date(SocialPost.created_utc)
    rows = db.execute(select(day).where(SocialPost.created_utc >= datetime.combine(start, datetime.min.time()),
                                        SocialPost.created_utc < datetime.combine(end + timedelta(days=1),
                                                                                  datetime.min.time()))
                      .group_by(day)).scalars().all()
    return {date.fromisoformat(str(d)) for d in rows if d}


def abnormal_mentions(db: Session, symbol: str, mentions_7d: int, today: date) -> dict:
    """SCR-08: the last 7 days against the ticker's daily average over the 30 days before them, counted only on the
    days the app collected data (a day with the app stopped is not a day with zero mentions)."""
    start, end = today - timedelta(days=7 + BASELINE_DAYS), today - timedelta(days=8)
    days = covered_days(db, start, end)
    counts = dict(db.execute(select(TickerDailyAgg.date, TickerDailyAgg.mentions_count)
                             .where(TickerDailyAgg.symbol == symbol, TickerDailyAgg.date >= start,
                                    TickerDailyAgg.date <= end)).all())
    baseline_total = sum(int(counts.get(d) or 0) for d in days)
    if not days or baseline_total < BASELINE_MIN_MENTIONS:
        return {"mentions_vs_30d": None, "baseline_daily_30d": None, "baseline_days": len(days)}
    daily = baseline_total / len(days)
    return {"mentions_vs_30d": round(mentions_7d / (daily * 7), 2), "baseline_daily_30d": round(daily, 2),
            "baseline_days": len(days)}


SENTIMENT_PRIOR_MENTIONS = 2.0  # câte mențiuni „neutre" fictive trag sentimentul spre 50


def _window_mentions(db: Session, symbol: str, since: datetime) -> list[tuple]:
    """(source_type, post_id, comment author, post author, sentiment, quality, subreddit) for the mentions in the
    window."""
    return db.execute(
        select(
            TickerMention.source_type,
            TickerMention.post_source_id,
            SocialComment.author,
            SocialPost.author,
            TickerMention.sentiment_compound,
            TickerMention.quality_score,
            func.coalesce(TickerMention.subreddit, SocialPost.subreddit),
        )
        .outerjoin(SocialComment, SocialComment.source_id == TickerMention.comment_source_id)
        .outerjoin(SocialPost, SocialPost.source_id == TickerMention.post_source_id)
        .where(TickerMention.symbol == symbol, TickerMention.created_utc >= since)
    ).all()


def shrink_sentiment(compound_avg: float | None, n: float, prior: float = SENTIMENT_PRIOR_MENTIONS) -> float | None:
    """Media compound „micșorată" spre 0 când sunt puține mențiuni (estimare bayesiană simplă)."""
    if compound_avg is None or n <= 0:
        return None
    return compound_avg * n / (n + prior)


def apewisdom_trend(ape: dict, scale: int) -> tuple[float, float]:
    """(trend score, burst multiplier) from ApeWisdom: the same log scale as the app's own mentions, but on
    `scale` mentions in 7 days (ApeWisdom counts every comment across the stock subreddits), times the z-score burst
    of the latest 24 hours against the previous days (with at least 3 days of history)."""
    mentions = ape.get("mentions_7d_est") or 0
    score = min(100.0, math.log1p(mentions) / math.log1p(max(scale, 2)) * 100.0) if mentions > 0 else 0.0
    history = ape.get("history") or []
    burst = _burst_multiplier(history, ape.get("mentions_24h") or 0) if len(history) >= 3 else 1.0
    return round(min(100.0, score * burst), 2), round(burst, 3)


def _subreddit_weight(weights: Mapping[str, float], subreddit: str | None) -> float:
    return float(weights.get((subreddit or "").lower(), 1.0))


def get_reddit_scores(db: Session, symbol: str, quality_enabled: bool = True, ape_scale: int = 2000,
                      subreddit_weights: Mapping[str, float] | None = None) -> dict:
    """`subreddit_weights`: {lower-case subreddit: weight} from /settings (read from the DB when None); each
    mention counts its subreddit's weight in the trend's mention count and in the sentiment average. All 1.0 (the
    default) = every mention counts once."""
    now = datetime.now(tz=timezone.utc)
    week_ago = now - timedelta(days=7)
    today = now.date()

    rows = _window_mentions(db, symbol, week_ago)
    total_mentions = len(rows)
    weights = load_subreddit_weights(db) if subreddit_weights is None else subreddit_weights
    row_weights = [_subreddit_weight(weights, row[6]) for row in rows]
    weighted_mentions = sum(row_weights)

    # Trend: log scale on the weighted mentions, 1→15, 10→52, 100→100
    trend_score = (min(100.0, math.log1p(weighted_mentions) / math.log1p(100) * 100.0)
                   if weighted_mentions > 0 else 0.0)

    # Burst (z-score): mențiunile din ultimele 24h vs. istoricul zilnic pe 7 zile
    daily = db.execute(
        select(TickerDailyAgg.date, TickerDailyAgg.mentions_count)
        .where(TickerDailyAgg.symbol == symbol, TickerDailyAgg.date >= today - timedelta(days=8))
    ).all()
    counts_by_date = {d: (c or 0) for d, c in daily}
    history_counts = [counts_by_date.get(today - timedelta(days=i), 0) for i in range(1, 8)]
    last_24h_count = db.execute(
        select(func.count()).select_from(TickerMention)
        .where(TickerMention.symbol == symbol, TickerMention.created_utc >= now - timedelta(hours=24))
    ).scalar() or 0
    burst = _burst_multiplier(history_counts, last_24h_count)
    if total_mentions > 0:
        trend_score = min(100.0, trend_score * burst)
    raw_trend_score = trend_score

    # Calitate: autoritatea medie a postărilor/comentariilor (None pentru RSS — fără scoruri)
    qualities = [row[5] for row in rows if row[5] is not None]
    avg_quality = sum(qualities) / len(qualities) if qualities else None
    quality_factor = 0.6 + 0.4 * avg_quality if avg_quality is not None else 1.0

    # Diversitate (anti-pump): autori unici / mențiuni cu autor cunoscut, pe toată fereastra
    authors: list[str] = []
    for source_type, _post_id, comment_author, post_author, *_rest in rows:
        author = comment_author if source_type == "comment" else post_author
        if author and author not in ("[deleted]", "AutoModerator"):
            authors.append(author)
    if authors:
        unique_authors: int | None = len(set(authors))
        diversity = unique_authors / len(authors)
    else:
        unique_authors = None
        unique_posts = len({row[1] for row in rows if row[1]})
        diversity = unique_posts / total_mentions if total_mentions else None
    diversity_factor = 0.5 + 0.5 * min(1.0, diversity) if diversity is not None else 1.0

    if quality_enabled:
        trend_score = min(100.0, trend_score * quality_factor * diversity_factor)

    # Sentiment: compound average (weighted by quality when known, and by the subreddit's weight), shrunk to neutral
    scored = [(row[4], row[5], w) for row, w in zip(rows, row_weights) if row[4] is not None]
    pairs = [(s, q) for s, q, _w in scored]
    effective_n = sum(w for *_, w in scored)
    raw_sentiment = None
    if scored and effective_n > 0:
        weighted = [(s, q, w) for s, q, w in scored if q is not None and q > 0 and w > 0]
        if quality_enabled and weighted:
            raw_sentiment = sum(s * q * w for s, q, w in weighted) / sum(q * w for _s, q, w in weighted)
        else:
            raw_sentiment = sum(s * w for s, _q, w in scored) / effective_n
    sent_value = shrink_sentiment(raw_sentiment, effective_n)
    sentiment_score = (sent_value + 1.0) * 50.0 if sent_value is not None else 50.0

    calls, puts = options_mentions(db, symbol, week_ago)
    result = {
        **abnormal_mentions(db, symbol, total_mentions, today),
        "calls_7d": calls,
        "puts_7d": puts,
        "trend_score": round(trend_score, 2),
        "sentiment_score": round(sentiment_score, 2),
        "sentiment_raw": round(raw_sentiment, 3) if raw_sentiment is not None else None,
        "sentiment_mentions": len(pairs),
        "total_mentions_7d": total_mentions,
        "mentions_7d_weighted": round(weighted_mentions, 2),
        "raw_trend_score": round(raw_trend_score, 2),
        "burst_multiplier": round(burst, 3),
        "mentions_24h": last_24h_count,
        # daily average of the 7 days before today (the baseline for the hype-risk spike test)
        "mentions_daily_avg_7d": round(sum(history_counts) / len(history_counts), 2) if history_counts else None,
        "avg_quality": round(avg_quality, 3) if avg_quality is not None else None,
        "quality_factor": round(quality_factor, 3),
        "diversity_factor": round(diversity_factor, 3),
        "unique_authors": unique_authors,
        "quality_weighting_enabled": quality_enabled,
        "trend_source": "own",
        "mentions_7d_effective": total_mentions,
    }
    return _with_apewisdom(result, attention_signal(db, symbol, today), ape_scale)


def _with_apewisdom(result: dict, ape: dict | None, scale: int) -> dict:
    """Adds the ApeWisdom block; when ApeWisdom counts more mentions in 7 days than the posts the app read itself
    (it sees every stock subreddit, comments included), the trend, the hype-risk inputs and the attention ratio come
    from it (trend_source = "apewisdom"). The sentiment always comes from the app's own texts."""
    if not ape:
        return result
    trend, burst = apewisdom_trend(ape, scale)
    result["apewisdom"] = {**{k: v for k, v in ape.items() if k != "history"}, "trend_score": trend,
                           "burst_multiplier": burst}
    if ape["mentions_7d_est"] > result["total_mentions_7d"]:
        result.update(trend_source="apewisdom", trend_score=trend, raw_trend_score=trend,
                      mentions_7d_effective=ape["mentions_7d_est"], mentions_24h=ape["mentions_24h"],
                      mentions_daily_avg_7d=ape["daily_avg_prev"], burst_multiplier=burst)
        if ape["mentions_vs_30d"] is not None or result.get("mentions_vs_30d") is None:
            result.update(mentions_vs_30d=ape["mentions_vs_30d"], baseline_daily_30d=ape["baseline_daily_30d"],
                          baseline_days=ape["baseline_days"])
    return result
