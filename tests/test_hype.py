"""The hype-risk warning (SCR-07) and the new default weights (the Reddit trend is not rewarded)."""

from datetime import date, timedelta

from app.core.config import Settings
from app.db.models import FundamentalsSnapshot, Ticker
from app.services.hype import hype_risk, price_run_up


def test_spike_on_a_small_stock_is_flagged():
    risk = hype_risk({"mentions_24h": 12, "mentions_daily_avg_7d": 2.0, "burst_multiplier": 1.2}, 3e9, None)
    assert risk["flag"] is True and risk["reasons"] == ["attention_spike", "small_cap"] and risk["spike_ratio"] == 6.0


def test_spike_after_a_run_up_on_a_large_stock_is_flagged():
    risk = hype_risk({"mentions_24h": 20, "mentions_daily_avg_7d": 4.0}, 2e12, 18.0)
    assert risk["flag"] is True and risk["reasons"] == ["attention_spike", "run_up"]


def test_no_flag_without_a_real_spike():
    # small company, but steady attention
    assert hype_risk({"mentions_24h": 6, "mentions_daily_avg_7d": 5.0, "burst_multiplier": 1.1}, 1e9, 30.0)["flag"] is False
    # a jump from 1 to 3 mentions is noise
    assert hype_risk({"mentions_24h": 3, "mentions_daily_avg_7d": 0.5}, 1e9, None)["flag"] is False
    # spike on a large company without a run-up
    assert hype_risk({"mentions_24h": 30, "mentions_daily_avg_7d": 3.0}, 3e12, 2.0)["flag"] is False


def test_spike_detected_by_burst_without_history():
    risk = hype_risk({"mentions_24h": 8, "mentions_daily_avg_7d": None, "burst_multiplier": 1.8}, 5e9, None)
    assert risk["flag"] is True and risk["spike_ratio"] is None


def test_price_run_up_from_daily_snapshots(db_session):
    today = date(2026, 11, 22)
    db_session.add(Ticker(symbol="XYZ", is_valid=True))
    for days_ago, price in ((25, 50.0), (15, 80.0), (8, 90.0), (0, 100.0)):
        db_session.add(FundamentalsSnapshot(symbol="XYZ", as_of_date=today - timedelta(days=days_ago), current_price=price))
    db_session.commit()
    # reference = the oldest snapshot 5–20 days ago (15 days: 80) → +25%
    assert price_run_up(db_session, "XYZ", today) == 25.0
    assert price_run_up(db_session, "NONE", today) is None


def test_default_weights_do_not_reward_the_trend():
    settings = Settings(_env_file=None)
    assert settings.SCORE_WEIGHT_TREND == 0.0
    assert settings.SCORE_WEIGHT_SENTIMENT == 0.0  # the tone predicted nothing either (history_backtest)
    assert settings.SCORE_WEIGHT_INSIDER == 0.0  # measured first, rewarded only once /performance confirms it
    assert abs(settings.SCORE_WEIGHT_FUNDAMENTAL + settings.SCORE_WEIGHT_REVISIONS + settings.SCORE_WEIGHT_QUALITY
               + settings.SCORE_WEIGHT_MOMENTUM - 1.0) < 1e-9


def test_short_interest_and_word_tickers_need_a_cashtag():
    from app.services.ticker_extractor import extract_tickers

    found = {m.symbol for m in extract_tickers("SI is 40% of float and I WISH I had bought NVDA")}
    assert found == {"NVDA"}
    assert {m.symbol for m in extract_tickers("Bought $WISH today")} == {"WISH"}


def test_index_etfs_are_not_ranked_unless_on_the_watchlist(db_session):
    from datetime import datetime, timezone

    from app.db.models import SocialPost, TickerMention, WatchlistItem
    from app.services.ranking import candidate_symbols

    now = datetime.now(tz=timezone.utc)
    db_session.add(SocialPost(source_id="t3_x", source="reddit", title="t", url="u", permalink="p", created_utc=now))
    for symbol in ("SPY", "QQQ", "NVDA"):
        db_session.add(Ticker(symbol=symbol, is_valid=True))
        db_session.add(TickerMention(symbol=symbol, post_source_id="t3_x", created_utc=now, source="reddit",
                                     source_type="post"))
    db_session.commit()
    assert candidate_symbols(db_session) == ["NVDA"]
    db_session.add(WatchlistItem(symbol="QQQ", active=True))
    db_session.commit()
    assert candidate_symbols(db_session) == ["NVDA", "QQQ"]
