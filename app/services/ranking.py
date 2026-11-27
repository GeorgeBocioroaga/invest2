from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import ScoreSnapshot, Ticker, TickerMention, WatchlistItem
from app.services.finance_provider import get_ratios_and_financials
from app.services.future_scoring import compute_future_score
from app.services import momentum
from app.services.hype import hype_risk, price_run_up
from app.services.reddit_attention import recent_symbols
from app.services.reddit_scoring import get_reddit_scores
from app.services.ticker_extractor import INDEX_ETFS
from app.services.runtime_settings import ScoringConfig, load_scoring_config


MOMENTUM_NEUTRAL = 50.0  # the momentum used for a stock without enough price history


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


def _effective_weights(weights: dict[str, float], coverage: float, has_momentum: bool = True) -> dict[str, float]:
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

    Momentum (2026-11-24): ponderea lui iese doar când rularea nu are deloc date de momentum (has_momentum=False);
    o acțiune fără istoric de prețuri primește valoarea neutră 50, nu ponderea mutată la Future Score.
    """
    coverage = max(0.0, min(1.0, coverage))
    eff = {
        "trend": max(0.0, weights.get("trend", 0.0)),
        "sentiment": max(0.0, weights.get("sentiment", 0.0)),
        "future": max(0.0, weights.get("future", 0.0)) * coverage,
        "momentum": max(0.0, weights.get("momentum", 0.0)) if has_momentum else 0.0,
    }
    total = sum(eff.values())
    if total <= 0.0:
        return {key: 0.0 for key in eff}
    return {k: v / total for k, v in eff.items()}


def candidate_symbols(db: Session, lookback_days: int = 7, ape_top_rank: int | None = None) -> list[str]:
    """Tickere valide discutate în fereastră + cele din watchlist activ + (ape_top_rank) the tickers ranked that high
    by ApeWisdom in the last 2 days.

    Broad-market index ETFs (SPY, QQQ…) are the benchmark, not ideas: left out unless on the watchlist (TKR-04)."""
    since = datetime.now(tz=timezone.utc) - timedelta(days=lookback_days)
    mentioned = (select(TickerMention.symbol)
                 .where(TickerMention.created_utc >= since, TickerMention.symbol.not_in(INDEX_ETFS)).distinct())
    watchlist = select(WatchlistItem.symbol).where(WatchlistItem.active.is_(True))
    sources = [Ticker.symbol.in_(mentioned), Ticker.symbol.in_(watchlist)]
    if ape_top_rank:
        trending = [s for s in recent_symbols(db, ape_top_rank) if s not in INDEX_ETFS]
        if trending:
            sources.append(Ticker.symbol.in_(trending))
    rows = db.execute(
        select(Ticker.symbol).where(Ticker.is_valid.is_(True), or_(*sources)).order_by(Ticker.symbol)
    ).scalars().all()
    return list(rows)


def ape_rank_limit(settings: Settings) -> int | None:
    return settings.APEWISDOM_TOP_RANK if settings.APEWISDOM_ENABLED else None


def compute_total_score(db: Session, symbol: str, settings: Settings,
                        config: ScoringConfig | None = None, momentum_row: dict[str, Any] | None = None) -> dict[str, Any]:
    """`momentum_row`: this stock's row from momentum.compute (the percentile among the stocks of the same run)."""
    config = config or load_scoring_config(db, settings)
    weights = config.weights

    reddit = get_reddit_scores(db, symbol, quality_enabled=config.quality_weighting_enabled,
                               ape_scale=settings.APEWISDOM_TREND_SCALE, subreddit_weights=config.subreddit_weights)
    fundamentals = get_ratios_and_financials(db, symbol)
    future = compute_future_score(fundamentals)

    trend_score = reddit.get("trend_score") or 0.0
    sentiment_score = reddit.get("sentiment_score") or 0.0
    future_score = future.score
    coverage = future.weight_coverage

    momentum_score = (momentum_row or {}).get("score")
    # without ~6 months of prices (a recent listing) the momentum is unknown: the neutral middle (50) counts, not
    # nothing — moving its weight to the Future Score (often 95-100) put such stocks at the top of the ranking
    momentum_used = momentum_score if momentum_score is not None else MOMENTUM_NEUTRAL
    eff_weights = _effective_weights(weights, coverage, has_momentum=momentum_row is not None)
    base_score = (eff_weights["trend"] * trend_score
                  + eff_weights["sentiment"] * sentiment_score
                  + eff_weights["future"] * future_score
                  + eff_weights["momentum"] * momentum_used)

    # the mentions behind the trend: the app's own, or ApeWisdom's when it sees more (trend_source)
    mentions_7d = int(reddit.get("mentions_7d_effective") or reddit.get("total_mentions_7d") or 0)
    ticker = db.get(Ticker, symbol)
    market_cap = ticker.market_cap if ticker else None

    penalties = {
        "low_mentions": _penalty_low_mentions(mentions_7d, config.low_mentions_threshold, config.penalty_low_mentions),
        "microcap": _penalty_microcap(market_cap, config.microcap_threshold, config.penalty_microcap, config.microcap_enabled),
        "low_data": _penalty_low_data(coverage, config.penalty_low_data, config.low_data_enabled),
    }
    total_score = max(0.0, base_score - sum(penalties.values()))

    explanation = {
        "weights": weights,
        "effective_weights": {k: round(v, 4) for k, v in eff_weights.items()},
        "future_data_coverage": round(coverage, 3),
        "trend_score": trend_score,
        "sentiment_score": sentiment_score,
        "sentiment_raw": reddit.get("sentiment_raw"),
        "sentiment_mentions": reddit.get("sentiment_mentions"),
        "future_score": future_score,
        "future_components_used": future.components_used,
        "future_explanation": future.explanation,
        "momentum_score": momentum_score,
        "momentum_used": momentum_used,
        # the price factors behind it: 12-month momentum without the last month, price / 52-week high, 6-month
        "momentum": {k: (momentum_row or {}).get(k) for k in ("mom_12_1", "high_52w", "mom_6_1", "days")},
        "mentions_count": mentions_7d,
        "total_mentions_7d": mentions_7d,
        "own_mentions_7d": int(reddit.get("total_mentions_7d") or 0),
        "trend_source": reddit.get("trend_source", "own"),
        "apewisdom": reddit.get("apewisdom"),
        "signal_quality": {
            "avg_quality": reddit.get("avg_quality"),
            "quality_factor": reddit.get("quality_factor"),
            "diversity_factor": reddit.get("diversity_factor"),
            "unique_authors": reddit.get("unique_authors"),
            "burst_multiplier": reddit.get("burst_multiplier"),
            "mentions_24h": reddit.get("mentions_24h"),
        },
        # SCR-08, shown apart (not in the score): the last 7 days vs. the ticker's own 30-day daily average, and
        # how many mentions speak of calls / puts
        "attention": {
            "mentions_vs_30d": reddit.get("mentions_vs_30d"),
            "baseline_daily_30d": reddit.get("baseline_daily_30d"),
            "baseline_days": reddit.get("baseline_days"),
            "calls_7d": reddit.get("calls_7d"),
            "puts_7d": reddit.get("puts_7d"),
        },
        "market_cap": market_cap,
        # warning only (SCR-07): an attention spike on a small stock / after a run-up tends to be followed by drops
        "hype_risk": hype_risk(reddit, market_cap, price_run_up(db, symbol)),
        "penalties": penalties,
        "base_score": base_score,
        "total_score": total_score,
    }

    db.add(ScoreSnapshot(
        symbol=symbol, as_of_ts=datetime.now(tz=timezone.utc),
        reddit_trend_score=trend_score, reddit_sentiment_score=sentiment_score,
        fundamental_score=future_score, momentum_score=momentum_score, penalties=sum(penalties.values()),
        total_score=total_score, explanation_json=json.dumps(explanation),
    ))
    return {"symbol": symbol, "total_score": round(total_score, 2)}


def rank_all(db: Session, settings: Settings) -> list[dict[str, Any]]:
    config = load_scoring_config(db, settings)
    results = []
    symbols = candidate_symbols(db, settings.RANKING_LOOKBACK_DAYS, ape_rank_limit(settings))
    # momentum is relative: each stock's percentile among the stocks of this run (prices from daily_prices only)
    momentum_rows = momentum.compute(db, symbols)
    for symbol in symbols:
        results.append(compute_total_score(db, symbol, settings, config, momentum_rows.get(symbol)))
        db.commit()  # tranzacții scurte: fundamentalele pot face apeluri de rețea
    return results
