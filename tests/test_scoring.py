"""
Teste pentru scoring — înlocuiește vechiul test_scoring.py (picat după
redenumirea compute_fundamental_score → compute_future_score).

Rulare:  pytest tests/test_scoring.py -q
Nu necesită rețea: testează doar funcțiile pure + DB SQLite in-memory.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.models import ScoreSnapshot, SocialComment, SocialPost, Ticker, TickerMention
from app.services.future_scoring import FULL_WEIGHT, _scale, compute_future_score
from app.services.ranking import (_effective_weights, _penalty_low_data,
                                  _penalty_low_mentions, _penalty_microcap)
from app.services.reddit_scoring import _burst_multiplier
from app.services.sentiment import analyze_sentiment


# ─────────────────────────── Future Score ───────────────────────────

FULL_METRICS = {
    "current_price": 100.0,
    "target_mean_price": 120.0,   # +20% upside → scale(-20,40) = 66.67
    "earnings_growth": 0.10,      # +10% → scale(-30,50) = 50
    "revenue_growth_yoy": 0.10,   # +10% → scale(-15,35) = 50
    "recommendation_mean": 2.0,   # Buy → 75
    "peg": 1.0,                   # → 70
}


def test_scale_bounds():
    assert _scale(-25.0, -20.0, 40.0) == 0.0
    assert _scale(50.0, -20.0, 40.0) == 100.0
    assert _scale(10.0, -20.0, 40.0) == pytest.approx(50.0)


def test_future_score_full_coverage():
    fs = compute_future_score(FULL_METRICS)
    assert fs.components_used == 5
    assert fs.weight_coverage == pytest.approx(1.0)
    expected = (66.6667 * 0.35 + 50 * 0.25 + 50 * 0.15 + 75 * 0.15 + 70 * 0.10) / FULL_WEIGHT
    assert fs.score == pytest.approx(expected, abs=0.05)
    assert fs.explanation["data_coverage_pct"] == 100.0


def test_future_score_partial_renormalizes():
    metrics = {"peg": 1.0}  # doar PEG (10% pondere)
    fs = compute_future_score(metrics)
    assert fs.components_used == 1
    assert fs.weight_coverage == pytest.approx(0.10)
    assert fs.score == pytest.approx(70.0)  # renormalizat: scorul PEG pur


def test_future_score_empty():
    fs = compute_future_score({})
    assert fs.score == 0.0
    assert fs.components_used == 0
    assert fs.weight_coverage == 0.0


def test_future_score_ignores_invalid_price():
    metrics = dict(FULL_METRICS, current_price=0.0)
    fs = compute_future_score(metrics)
    assert "analyst_upside" not in fs.explanation
    assert fs.weight_coverage == pytest.approx(1.0 - 0.35)


def test_peg_curve_monotonic_decreasing():
    scores = [compute_future_score({"peg": p}).score for p in (0.4, 0.8, 1.5, 2.5, 4.0)]
    assert scores == sorted(scores, reverse=True)


# ─────────────────────────── Ponderi adaptive ───────────────────────────

WEIGHTS = {"trend": 0.20, "sentiment": 0.10, "future": 0.70}


def test_effective_weights_full_coverage_unchanged():
    ew = _effective_weights(WEIGHTS, 1.0)
    assert ew["trend"] == pytest.approx(0.20)
    assert ew["sentiment"] == pytest.approx(0.10)
    assert ew["future"] == pytest.approx(0.70)


def test_effective_weights_zero_coverage_redistributes_pro_rata():
    ew = _effective_weights(WEIGHTS, 0.0)
    assert ew["future"] == 0.0
    assert ew["trend"] == pytest.approx(0.20 / 0.30)      # 2/3
    assert ew["sentiment"] == pytest.approx(0.10 / 0.30)  # 1/3
    assert sum(ew.values()) == pytest.approx(1.0)


def test_effective_weights_partial_coverage_sums_to_one():
    ew = _effective_weights(WEIGHTS, 0.35)
    assert sum(ew.values()) == pytest.approx(1.0)
    assert 0.0 < ew["future"] < 0.70


def test_effective_weights_all_zero_guard():
    ew = _effective_weights({"trend": 0.0, "sentiment": 0.0, "future": 0.0}, 1.0)
    assert ew == {"trend": 0.0, "sentiment": 0.0, "future": 0.0, "momentum": 0.0}


def test_total_score_no_longer_buries_missing_data():
    """Scenariul-problemă: trend bun, zero date analyst.
    Vechi: 0.2×80 + 0.1×60 + 0.7×0 = 22.  Nou: redistribuit minus penalizare low_data."""
    trend, sentiment = 80.0, 60.0
    ew = _effective_weights(WEIGHTS, 0.0)
    base = ew["trend"] * trend + ew["sentiment"] * sentiment
    total = base - _penalty_low_data(0.0, 8.0, True)
    assert base == pytest.approx(73.333, abs=0.01)
    assert total == pytest.approx(65.333, abs=0.01)
    assert total > 22.0  # net mai bine decât comportamentul vechi


# ─────────────────────────── Penalități ───────────────────────────

def test_penalty_low_mentions_linear():
    assert _penalty_low_mentions(5, 5, 10.0) == 0.0
    assert _penalty_low_mentions(0, 5, 10.0) == 10.0
    assert _penalty_low_mentions(3, 5, 10.0) == pytest.approx(4.0)


def test_penalty_microcap():
    assert _penalty_microcap(1e9, 2e9, 10.0, True) == 10.0
    assert _penalty_microcap(3e9, 2e9, 10.0, True) == 0.0
    assert _penalty_microcap(1e9, 2e9, 10.0, False) == 0.0
    assert _penalty_microcap(None, 2e9, 10.0, True) == 0.0


def test_penalty_low_data_proportional():
    assert _penalty_low_data(1.0, 8.0, True) == 0.0
    assert _penalty_low_data(0.0, 8.0, True) == 8.0
    assert _penalty_low_data(0.5, 8.0, True) == pytest.approx(4.0)
    assert _penalty_low_data(0.0, 8.0, False) == 0.0


# ─────────────────────────── Burst (z-score) ───────────────────────────

def test_burst_neutral_on_flat_history():
    assert _burst_multiplier([5, 5, 5, 5, 5, 5, 5], 5) == 1.0


def test_burst_modest_boost_on_flat_history_with_spike():
    assert _burst_multiplier([5, 5, 5, 5, 5, 5, 5], 9) == pytest.approx(1.3)


def test_burst_boost_on_real_spike():
    m = _burst_multiplier([2, 3, 2, 4, 3, 2, 3], 20)
    assert m == 2.0  # z mare → clamp la maxim


def test_burst_dampens_on_drop():
    m = _burst_multiplier([20, 25, 22, 18, 24, 21, 23], 2)
    assert m == 0.5  # z foarte negativ → clamp la minim


def test_burst_volatile_history_resists_false_alarms():
    """Același salt absolut: pe istoric volatil multiplicatorul e mai mic decât pe istoric stabil."""
    stable = _burst_multiplier([10, 10, 10, 10, 10, 10, 10], 16)
    volatile = _burst_multiplier([2, 18, 5, 15, 8, 12, 10], 16)
    assert volatile < stable


def test_burst_empty_history():
    assert _burst_multiplier([], 10) == 1.0


# ─────────────────────────── Sentiment WSB ───────────────────────────

def test_wsb_bullish_slang_detected():
    r = analyze_sentiment("TSLA to the moon, tendies incoming, this is mooning hard")
    assert r.compound > 0.2
    assert r.label == "positive"


def test_wsb_bearish_slang_detected():
    r = analyze_sentiment("guh... bagholders everywhere, stock keeps drilling after the downgrade")
    assert r.compound < -0.2
    assert r.label == "negative"


def test_plain_text_still_works():
    assert analyze_sentiment("This company has great products and amazing growth").label == "positive"
    assert analyze_sentiment("Terrible results, awful management").label == "negative"
    assert analyze_sentiment("").label == "neutral"


# ─────────────────────────── DB in-memory: aggs + movers ───────────────────────────

@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    with Session() as session:
        yield session


def _utc(days_ago: float = 0.0) -> datetime:
    return datetime.now(tz=timezone.utc) - timedelta(days=days_ago)


def test_compute_daily_aggs_counts_unique_authors(db_session):
    from app.services.aggregations import compute_daily_aggs

    db = db_session
    db.add(Ticker(symbol="ABCD", is_valid=True))
    for i, author in enumerate(["alice", "bob", "alice"]):
        pid = f"p{i}"
        db.add(SocialPost(source_id=pid, source="reddit_public_json", subreddit="stocks",
                          title=f"post {i}", author=author, created_utc=_utc(0.1),
                          url="u", permalink="u"))
        db.add(TickerMention(symbol="ABCD", post_source_id=pid, created_utc=_utc(0.1),
                             source="reddit_public_json", subreddit="stocks",
                             sentiment_compound=0.2, quality_score=0.5, source_type="post"))
    # + o mențiune din comentariu, autor nou
    db.add(SocialComment(source_id="c1", post_source_id="p0", author="carol",
                         body="ABCD looks good", created_utc=_utc(0.1)))
    db.add(TickerMention(symbol="ABCD", post_source_id="p0", comment_source_id="c1",
                         created_utc=_utc(0.1), source="reddit_public_json",
                         sentiment_compound=0.3, source_type="comment"))
    db.commit()

    compute_daily_aggs(db)

    from app.db.models import TickerDailyAgg
    agg = db.query(TickerDailyAgg).filter_by(symbol="ABCD").one()
    assert agg.mentions_count == 4
    assert agg.unique_authors_count == 3  # alice, bob, carol


def test_compute_movers_risers_fallers_fresh(db_session):
    from app.services.movers import compute_movers

    db = db_session
    for sym in ("UPUP", "DOWN", "FRSH"):
        db.add(Ticker(symbol=sym, is_valid=True, company_name=f"{sym} Inc"))
    # UPUP: 40 → 60 (+20) ; DOWN: 70 → 50 (−20) ; FRSH: doar snapshot recent
    db.add(ScoreSnapshot(symbol="UPUP", as_of_ts=_utc(2), total_score=40.0))
    db.add(ScoreSnapshot(symbol="UPUP", as_of_ts=_utc(0.1), total_score=60.0))
    db.add(ScoreSnapshot(symbol="DOWN", as_of_ts=_utc(2), total_score=70.0))
    db.add(ScoreSnapshot(symbol="DOWN", as_of_ts=_utc(0.1), total_score=50.0))
    db.add(ScoreSnapshot(symbol="FRSH", as_of_ts=_utc(0.1), total_score=55.0))
    db.commit()

    result = compute_movers(db, window_hours=24, limit=5)

    assert [r["symbol"] for r in result["risers"]] == ["UPUP"]
    assert result["risers"][0]["delta"] == pytest.approx(20.0)
    assert [f["symbol"] for f in result["fallers"]] == ["DOWN"]
    assert result["fallers"][0]["delta"] == pytest.approx(-20.0)
    assert [f["symbol"] for f in result["fresh"]] == ["FRSH"]


def test_movers_ignore_a_baseline_from_months_ago(db_session):
    """After a pause the snapshot before the window can be from June: that is not a 24-hour move, nor a new symbol."""
    from app.services.movers import compute_movers

    db = db_session
    db.add(Ticker(symbol="OLDB", is_valid=True, company_name="Old Baseline"))
    db.add(ScoreSnapshot(symbol="OLDB", as_of_ts=_utc(150), total_score=20.0))
    db.add(ScoreSnapshot(symbol="OLDB", as_of_ts=_utc(0.1), total_score=90.0))
    db.commit()
    result = compute_movers(db, window_hours=24, limit=5)
    assert result["risers"] == [] and result["fresh"] == [] and result["without_baseline"] == 1


# ─────────────────────────── Subreddit weights (WP-01, F-06) ───────────────────────────

def _weighted_mentions(db, weights: dict[str, float]):
    from app.db.models import SubredditConfig

    db.add(Ticker(symbol="WGHT", is_valid=True))
    for sub, weight in weights.items():
        db.add(SubredditConfig(subreddit=sub, enabled=True, weight=weight))
    for i, (sub, tone) in enumerate((("Stocks", 0.8), ("wallstreetbets", -0.8))):
        db.add(SocialPost(source_id=f"w{i}", source="reddit_arctic", subreddit=sub, title="WGHT", author=f"a{i}",
                          created_utc=_utc(0.2), url="u", permalink="u"))
        db.add(TickerMention(symbol="WGHT", post_source_id=f"w{i}", created_utc=_utc(0.2), source="reddit_arctic",
                             subreddit=sub, sentiment_compound=tone, source_type="post"))
    db.commit()


def test_subreddit_weight_scales_the_sentiment(db_session):
    """r/stocks at 2.0 counts four times r/wallstreetbets at 0.5: (2·0.8 − 0.5·0.8) / 2.5 = 0.48 (names matched
    case-insensitively); unweighted the two cancel out."""
    from app.services.reddit_scoring import get_reddit_scores

    _weighted_mentions(db_session, {"stocks": 2.0, "WallStreetBets": 0.5})
    result = get_reddit_scores(db_session, "WGHT")
    assert result["sentiment_raw"] == pytest.approx(0.48)
    assert result["mentions_7d_weighted"] == pytest.approx(2.5)
    assert result["total_mentions_7d"] == 2  # the raw count is still shown as is


def test_default_subreddit_weights_change_nothing(db_session):
    from app.services.reddit_scoring import get_reddit_scores

    _weighted_mentions(db_session, {"stocks": 1.0, "wallstreetbets": 1.0})
    weighted = get_reddit_scores(db_session, "WGHT")
    unconfigured = get_reddit_scores(db_session, "WGHT", subreddit_weights={})
    assert weighted["sentiment_raw"] == pytest.approx(0.0)
    assert weighted["trend_score"] == unconfigured["trend_score"]
    assert weighted["sentiment_score"] == unconfigured["sentiment_score"]


def test_subreddit_weight_scales_the_trend(db_session):
    from app.services.reddit_scoring import get_reddit_scores

    _weighted_mentions(db_session, {"stocks": 0.0, "wallstreetbets": 0.0})
    muted = get_reddit_scores(db_session, "WGHT")
    assert muted["mentions_7d_weighted"] == 0.0
    assert muted["raw_trend_score"] == 0.0
    assert muted["sentiment_score"] == 50.0  # no weighted sentiment left: neutral
