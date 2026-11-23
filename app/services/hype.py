"""The "hype risk" warning (requirement SCR-07, problem T12).

Studies of retail attention (Robinhood herding, Stocktwits, WallStreetBets) find that a sudden spike in attention is
followed, on average, by negative abnormal returns over 1–20 trading days, especially for small stocks that have just
risen. The ranking therefore no longer rewards the Reddit trend (its default weight is 0) and flags the pattern instead:

    attention spike (mentions in the last 24h far above the ticker's daily average)
    AND (small company OR a recent price run-up)

The flag is a warning shown on the dashboard and the ticker page; it does not change the score.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import FundamentalsSnapshot

SPIKE_RATIO = 3.0  # mentions in 24h vs. the daily average of the previous 7 days
SPIKE_MIN_MENTIONS = 5  # below this a "spike" is noise (2 → 6 mentions)
SPIKE_MIN_BURST = 1.5  # or the z-score multiplier from reddit_scoring (≈ z ≥ 3.3)
SMALL_CAP = 10_000_000_000  # USD
RUN_UP_PCT = 10.0  # price change over the last 5–20 days
RUN_UP_WINDOW = (5, 20)  # days back: the reference price is the oldest snapshot in this window


def price_run_up(db: Session, symbol: str, today: date | None = None) -> float | None:
    """Price change (%) from the oldest daily snapshot 5–20 days ago to the latest one; None without data."""
    today = today or date.today()
    oldest_day, newest_day = today - timedelta(days=RUN_UP_WINDOW[1]), today - timedelta(days=RUN_UP_WINDOW[0])
    reference = db.execute(
        select(FundamentalsSnapshot.current_price)
        .where(FundamentalsSnapshot.symbol == symbol, FundamentalsSnapshot.current_price.is_not(None),
               FundamentalsSnapshot.as_of_date >= oldest_day, FundamentalsSnapshot.as_of_date <= newest_day)
        .order_by(FundamentalsSnapshot.as_of_date).limit(1)
    ).scalar()
    latest = db.execute(
        select(FundamentalsSnapshot.current_price)
        .where(FundamentalsSnapshot.symbol == symbol, FundamentalsSnapshot.current_price.is_not(None))
        .order_by(FundamentalsSnapshot.as_of_date.desc()).limit(1)
    ).scalar()
    if not reference or latest is None:
        return None
    return round((latest / reference - 1) * 100, 1)


def hype_risk(reddit: dict[str, Any], market_cap: float | None, run_up_pct: float | None) -> dict[str, Any]:
    """{"flag", "reasons", "spike_ratio", "run_up_pct"}; reasons ⊂ {attention_spike, small_cap, run_up}."""
    mentions_24h = int(reddit.get("mentions_24h") or 0)
    average = reddit.get("mentions_daily_avg_7d")
    ratio = None
    if average is not None:
        ratio = round(mentions_24h / average, 1) if average > 0 else (float(mentions_24h) if mentions_24h else 0.0)
    burst = float(reddit.get("burst_multiplier") or 1.0)
    spike = mentions_24h >= SPIKE_MIN_MENTIONS and (
        (ratio is not None and ratio >= SPIKE_RATIO) or burst >= SPIKE_MIN_BURST)
    reasons = []
    if spike:
        reasons.append("attention_spike")
    if market_cap is not None and market_cap < SMALL_CAP:
        reasons.append("small_cap")
    if run_up_pct is not None and run_up_pct >= RUN_UP_PCT:
        reasons.append("run_up")
    return {"flag": spike and len(reasons) > 1, "reasons": reasons, "spike_ratio": ratio,
            "run_up_pct": run_up_pct, "mentions_24h": mentions_24h}
