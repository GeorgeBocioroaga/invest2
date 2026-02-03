from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import SettingsKV, ScoreSnapshot, Ticker, TickerDailyAgg
from app.services.finance_provider import get_ratios_and_financials
from app.services.fundamental_scoring import compute_fundamental_score
from app.services.reddit_scoring import get_reddit_scores


def _get_setting(db: Session, key: str, default: float) -> float:
    row = db.get(SettingsKV, key)
    if row:
        try:
            return float(row.value)
        except ValueError:
            return default
    return default


def _get_bool_setting(db: Session, key: str, default: bool) -> bool:
    row = db.get(SettingsKV, key)
    if row:
        return row.value.lower() in {"1", "true", "yes", "y"}
    return default


def _penalty_low_mentions(count: int, threshold: int, penalty: float) -> float:
    if count < threshold:
        return penalty
    return 0.0


def _penalty_microcap(market_cap: float | None, threshold: float, penalty: float, enabled: bool) -> float:
    if not enabled:
        return 0.0
    if market_cap is None:
        return 0.0
    if market_cap < threshold:
        return penalty
    return 0.0


def compute_total_score(db: Session, symbol: str, settings: Settings) -> dict[str, Any]:
    weights = {
        "trend": _get_setting(db, "score.weight.trend", settings.SCORE_WEIGHT_TREND),
        "sentiment": _get_setting(db, "score.weight.sentiment", settings.SCORE_WEIGHT_SENTIMENT),
        "fundamental": _get_setting(db, "score.weight.fundamental", settings.SCORE_WEIGHT_FUNDAMENTAL),
    }
    low_mentions_threshold = int(_get_setting(db, "score.low_mentions_threshold", settings.LOW_MENTIONS_THRESHOLD))
    low_mentions_penalty = _get_setting(db, "score.penalty.low_mentions", settings.PENALTY_LOW_MENTIONS)
    microcap_threshold = _get_setting(db, "score.microcap_threshold", settings.MICROCAP_THRESHOLD)
    microcap_penalty = _get_setting(db, "score.penalty.microcap", settings.PENALTY_MICROCAP)
    microcap_enabled = _get_bool_setting(db, "score.microcap_penalty_enabled", settings.MICROCAP_PENALTY_ENABLED)

    reddit = get_reddit_scores(db, symbol)
    fundamentals = get_ratios_and_financials(db, symbol)
    fundamental_score = compute_fundamental_score(fundamentals)

    trend_score = reddit.get("trend_score") or 0.0
    sentiment_score = reddit.get("sentiment_score") or 0.0

    base_score = (
        weights["trend"] * trend_score
        + weights["sentiment"] * sentiment_score
        + weights["fundamental"] * fundamental_score.score
    )

    latest_agg = (
        db.execute(
            select(TickerDailyAgg)
            .where(TickerDailyAgg.symbol == symbol)
            .order_by(TickerDailyAgg.date.desc())
        )
        .scalars()
        .first()
    )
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
        "fundamental_score": fundamental_score.score,
        "fundamental_explanation": fundamental_score.explanation,
        "mentions_count": mentions_count,
        "market_cap": market_cap,
        "penalties": penalties,
        "base_score": base_score,
        "total_score": total_score,
    }

    snapshot = ScoreSnapshot(
        symbol=symbol,
        as_of_ts=datetime.now(tz=timezone.utc),
        reddit_trend_score=trend_score,
        reddit_sentiment_score=sentiment_score,
        fundamental_score=fundamental_score.score,
        penalties=sum(penalties.values()),
        total_score=total_score,
        explanation_json=json.dumps(explanation),
    )
    db.add(snapshot)

    return {"symbol": symbol, "total_score": total_score, "explanation": explanation}


def rank_all(db: Session, settings: Settings) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for ticker in db.execute(select(Ticker).where(Ticker.is_valid.is_(True))).scalars().all():
        results.append(compute_total_score(db, ticker.symbol, settings))
    db.commit()
    return results
