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


def _penalty_low_data(coverage: float, penalty: float, enabled: bool) -> float:
    """Penalizare proporțională cu datele analyst lipsă: 0 la coverage=1.0, max la coverage=0."""
    if not enabled:
        return 0.0
    coverage = max(0.0, min(1.0, coverage))
    return penalty * (1.0 - coverage)


def _effective_weights(weights: dict[str, float], coverage: float) -> dict[str, float]:
    """
    Ponderi adaptive (2026-06) — rezolvă problema "Future Score = 0 pentru ~40% din acțiuni".

    Problema veche: dacă yfinance nu are date analyst (small caps), Future Score = 0
    intra cu pondere 70% în scorul total → acțiunea era îngropată indiferent de semnalul Reddit.

    Soluția: ponderea Future se scalează cu acoperirea datelor (weight_coverage),
    iar diferența se redistribuie automat pro-rata către trend și sentiment
    prin renormalizare la sumă 1.0:

        coverage = 1.0  → ponderi neschimbate
        coverage = 0.0  → future iese complet, trend+sentiment preiau tot pro-rata
        coverage = 0.35 → future contează cu 70%×0.35 = 24.5%, restul redistribuit

    Lipsa datelor rămâne vizibilă în scor prin penalizarea separată `low_data`
    (vezi _penalty_low_data) — astfel o acțiune cu date complete păstrează un
    avantaj corect față de una identică dar fără date analyst.
    """
    coverage = max(0.0, min(1.0, coverage))
    eff = {
        "trend": max(0.0, weights.get("trend", 0.0)),
        "sentiment": max(0.0, weights.get("sentiment", 0.0)),
        "future": max(0.0, weights.get("future", 0.0)) * coverage,
    }
    total = sum(eff.values())
    if total <= 0.0:
        return {"trend": 0.0, "sentiment": 0.0, "future": 0.0}
    return {k: v / total for k, v in eff.items()}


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
    low_data_penalty = _get_setting(db, "score.penalty.low_data", getattr(settings, "PENALTY_LOW_DATA", 8.0))
    low_data_enabled = _get_bool_setting(db, "score.low_data_penalty_enabled", getattr(settings, "LOW_DATA_PENALTY_ENABLED", True))

    reddit = get_reddit_scores(db, symbol)
    fundamentals = get_ratios_and_financials(db, symbol)
    future = compute_future_score(fundamentals)

    trend_score = reddit.get("trend_score") or 0.0
    sentiment_score = reddit.get("sentiment_score") or 0.0
    future_score = future.score

    # Acoperirea datelor analyst (0..1); fallback defensiv pentru compatibilitate
    coverage = getattr(future, "weight_coverage", 1.0 if future.components_used > 0 else 0.0)

    eff_weights = _effective_weights(weights, coverage)
    base_score = (eff_weights["trend"] * trend_score
                  + eff_weights["sentiment"] * sentiment_score
                  + eff_weights["future"] * future_score)

    latest_agg = db.execute(
        select(TickerDailyAgg).where(TickerDailyAgg.symbol == symbol).order_by(TickerDailyAgg.date.desc())
    ).scalars().first()
    mentions_count = latest_agg.mentions_count if latest_agg else 0

    ticker = db.get(Ticker, symbol)
    market_cap = ticker.market_cap if ticker else None

    penalties = {
        "low_mentions": _penalty_low_mentions(mentions_count, low_mentions_threshold, low_mentions_penalty),
        "microcap": _penalty_microcap(market_cap, microcap_threshold, microcap_penalty, microcap_enabled),
        "low_data": _penalty_low_data(coverage, low_data_penalty, low_data_enabled),
    }

    total_score = max(0.0, base_score - sum(penalties.values()))

    explanation = {
        "weights": weights,
        "effective_weights": {k: round(v, 4) for k, v in eff_weights.items()},
        "future_data_coverage": round(coverage, 3),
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
            "burst_multiplier": reddit.get("burst_multiplier"),
            "mentions_24h": reddit.get("mentions_24h"),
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
