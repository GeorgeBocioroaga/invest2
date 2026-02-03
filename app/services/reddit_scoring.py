from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import TickerDailyAgg


def get_reddit_scores(db: Session, symbol: str) -> dict:
    agg = (
        db.execute(
            select(TickerDailyAgg)
            .where(TickerDailyAgg.symbol == symbol)
            .order_by(TickerDailyAgg.date.desc())
        )
        .scalars()
        .first()
    )
    if not agg:
        return {"trend_score": None, "sentiment_score": None}

    trend = agg.trend_24h
    if trend is None:
        trend_score = None
    else:
        trend_score = min(100.0, max(0.0, (trend * 10.0)))

    if agg.avg_sentiment is None:
        sentiment_score = None
    else:
        sentiment_score = (agg.avg_sentiment + 1.0) * 50.0

    return {"trend_score": trend_score, "sentiment_score": sentiment_score}
