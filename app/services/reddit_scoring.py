from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import SettingsKV, TickerDailyAgg, TickerMention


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


def get_reddit_scores(db: Session, symbol: str) -> dict:
    now = datetime.now(tz=timezone.utc)
    week_ago = now - timedelta(days=7)
    today = now.date()

    total_mentions = db.execute(
        select(func.count()).select_from(TickerMention)
        .where(TickerMention.symbol == symbol, TickerMention.created_utc >= week_ago)
    ).scalar() or 0

    # Ultimele 8 zile de agregate — pentru burst detection și quality/diversity
    recent_aggs = db.execute(
        select(TickerDailyAgg)
        .where(TickerDailyAgg.symbol == symbol,
               TickerDailyAgg.date >= today - timedelta(days=8))
        .order_by(TickerDailyAgg.date.desc())
    ).scalars().all()
    agg = recent_aggs[0] if recent_aggs else None

    quality_enabled_row = db.get(SettingsKV, "score.quality_weighting_enabled")
    quality_enabled = (quality_enabled_row.value.strip().lower() in {"1", "true", "yes"}) if quality_enabled_row else True

    # Trend: log scale, 1→8, 10→42, 100→100
    trend_score = min(100.0, math.log1p(total_mentions) / math.log1p(100) * 100.0) if total_mentions > 0 else 0.0

    # Burst multiplier (z-score): mențiunile din ultimele 24h vs istoricul zilnic 7 zile
    counts_by_date = {a.date: (a.mentions_count or 0) for a in recent_aggs}
    history_counts = [counts_by_date.get(today - timedelta(days=i), 0) for i in range(1, 8)]
    last_24h_count = db.execute(
        select(func.count()).select_from(TickerMention)
        .where(TickerMention.symbol == symbol,
               TickerMention.created_utc >= now - timedelta(hours=24))
    ).scalar() or 0
    burst = _burst_multiplier(history_counts, last_24h_count)
    if total_mentions > 0:
        trend_score = min(100.0, trend_score * burst)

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
        "burst_multiplier": round(burst, 3),
        "mentions_24h": last_24h_count,
        "trend_24h": round(agg.trend_24h, 3) if (agg and agg.trend_24h is not None) else None,
        "avg_quality": round(avg_quality, 3) if avg_quality is not None else None,
        "quality_factor": round(quality_factor, 3),
        "diversity_factor": round(diversity_factor, 3),
        "unique_authors": agg.unique_authors_count if agg else None,
        "quality_weighting_enabled": quality_enabled,
    }
