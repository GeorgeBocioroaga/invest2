"""Evaluation of the score per capture date (SCR-05/06): per-date IC, independent periods, the prior-return control,
quartiles averaged over dates, the extra horizons and the additive column sync."""

import json
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, inspect, text

from app.db.models import SignalOutcome, Ticker
from app.services import backtest, evaluation


def _outcome(symbol, day, score, ret30, trend=None, extra=None):
    return SignalOutcome(symbol=symbol, as_of_date=day, as_of_ts=datetime.combine(day, datetime.min.time(), timezone.utc),
                         total_score=score, trend_score=trend if trend is not None else score, sentiment_score=50.0,
                         fundamental_score=score, return_30d_pct=ret30, excess_30d_pct=ret30, entry_price=100.0,
                         status="complete", extra_json=json.dumps(extra) if extra else None)


def _seed(db, days, per_day=6, sign=1.0, start=date(2026, 1, 1), step=31):
    for i in range(per_day):
        db.add(Ticker(symbol=f"S{i}", is_valid=True))
    for d in range(days):
        day = start + timedelta(days=d * step)
        for i in range(per_day):
            symbol = f"S{i}"
            # mostly ordered by score, with one pair swapped on some dates (ICs vary between dates)
            rank = i if not (d % 3 == 0 and i in (1, 2)) else (2 if i == 1 else 1)
            db.add(_outcome(symbol, day, score=10.0 * i, ret30=sign * rank,
                            extra={"returns": {}, "prior_pct": 0.0}))
    db.commit()


def test_independent_dates():
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(70)]
    assert evaluation.independent_dates(days, 30) == [date(2026, 1, 1), date(2026, 1, 31), date(2026, 3, 2)]
    assert len(evaluation.independent_dates(days, 1)) == 70


def test_two_dates_are_never_enough(db_session):
    _seed(db_session, days=2, step=28)
    result = evaluation.evaluate_by_date(db_session, 30)
    assert result["dates"] == 2 and result["independent"] == 1
    assert result["components"]["total"]["verdict"] == "not_enough"
    assert result["components"]["total"]["all"]["mean"] > 0.9  # (almost) perfectly ordered on both dates


def test_consistent_signal_gets_a_verdict(db_session):
    _seed(db_session, days=22)
    result = evaluation.evaluate_by_date(db_session, 30)
    total = result["components"]["total"]
    assert result["independent"] == 22 and total["verdict"] == "positive" and total["all"]["pct_positive"] == 100.0
    assert total["independent"]["t"] > 2
    assert result["quartiles"][3]["avg"] > result["quartiles"][0]["avg"] and result["spread"] > 0


def test_negative_signal(db_session):
    _seed(db_session, days=22, sign=-1.0)
    assert evaluation.evaluate_by_date(db_session, 30)["components"]["trend"]["verdict"] == "negative"


def test_dates_with_too_few_stocks_are_ignored(db_session):
    _seed(db_session, days=3, per_day=4)
    assert evaluation.evaluate_by_date(db_session, 30)["dates"] == 0


def test_prior_return_control_removes_a_proxy_effect(db_session):
    # the score only mirrors the run-up before the signal, and the return only depends on that run-up
    day = date(2026, 3, 1)
    for i in range(8):
        db_session.add(Ticker(symbol=f"P{i}", is_valid=True))
        prior = float(i)
        db_session.add(_outcome(f"P{i}", day, score=prior * 10, ret30=prior * 2 + (0.5 if i % 2 else -0.5),
                                extra={"returns": {}, "prior_pct": prior}))
    db_session.commit()
    total = evaluation.evaluate_by_date(db_session, 30)["components"]["total"]
    assert total["all"]["mean"] > 0.9 and total["controlled"]["mean"] is None  # score == prior: nothing left


def test_extra_horizon_returns_from_extra_json(db_session):
    db_session.add(Ticker(symbol="X", is_valid=True))
    row = _outcome("X", date(2026, 3, 1), 50.0, 3.0, extra={"returns": {"5": {"ret": 2.0, "excess": 1.5}}})
    db_session.add(row)
    db_session.commit()
    assert backtest.outcome_return(row, 5) == 1.5 and backtest.outcome_return(row, 5, excess=False) == 2.0
    assert backtest.outcome_return(row, 30) == 3.0 and backtest.outcome_return(row, 10) is None


def test_fill_extra_computes_short_horizons_and_prior_return():
    day = date(2026, 3, 2)
    hist = {day - timedelta(days=20): 80.0, day: 100.0, day + timedelta(days=1): 101.0,
            day + timedelta(days=5): 105.0, day + timedelta(days=10): 110.0, day + timedelta(days=20): 90.0}
    bench = {day: 500.0, day + timedelta(days=1): 505.0, day + timedelta(days=5): 500.0,
             day + timedelta(days=10): 500.0, day + timedelta(days=20): 500.0}
    row = SignalOutcome(symbol="X", as_of_date=day, as_of_ts=datetime.now(tz=timezone.utc), entry_price=100.0,
                        status="pending")
    assert backtest._fill_extra(row, hist, bench, today=day + timedelta(days=40)) is True
    extra = json.loads(row.extra_json)
    assert extra["returns"]["1"] == {"ret": 1.0, "excess": 0.0}
    assert extra["returns"]["20"]["ret"] == -10.0 and extra["prior_pct"] == 25.0


def test_add_missing_columns_on_an_old_table(tmp_path):
    from app.db.session import add_missing_columns

    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:  # the table as it was before extra_json
        conn.execute(text("CREATE TABLE signal_outcomes (id INTEGER PRIMARY KEY, symbol VARCHAR(10), "
                          "as_of_date DATE, as_of_ts DATETIME, status VARCHAR(20))"))
    added = add_missing_columns(engine)
    assert "signal_outcomes.extra_json" in added
    assert "extra_json" in {c["name"] for c in inspect(engine).get_columns("signal_outcomes")}
    assert add_missing_columns(engine) == []  # idempotent


# ── WP-03: HAC t, block bootstrap, sector-neutral IC, factor correlations ────

def _ar1(n=120, phi=0.8, mean=0.05, seed=7):
    import random

    rng = random.Random(seed)
    values, previous = [], 0.0
    for _ in range(n):
        previous = phi * previous + rng.gauss(0, 0.05)
        values.append(mean + previous)
    return values


def test_newey_west_t_is_smaller_than_the_naive_t_on_an_autocorrelated_series():
    from app.services import eval_stats

    series = _ar1()
    naive = evaluation._summary(series)["t"]
    hac = eval_stats.newey_west_t(series, lag=19)
    assert naive is not None and hac is not None
    assert 0 < hac < naive
    assert eval_stats.newey_west_t([0.1, 0.2], lag=5) is None  # too short for that lag
    # 6 dates with a lag of 4: the long-run variance is noise (on the real data it gave t = -4.9 against -2.9)
    assert eval_stats.newey_west_t(series[:6], lag=4) is None
    assert eval_stats.newey_west_t(series[:15], lag=4) is not None  # 3 × (lag + 1)


def test_newey_west_equals_the_naive_t_without_lags_up_to_the_variance_divisor():
    from app.services import eval_stats

    series = [0.1, -0.05, 0.2, 0.0, 0.15, 0.05, -0.1, 0.12]
    n = len(series)
    naive = evaluation._summary(series)["t"]
    # lag 0 → plain variance with divisor n instead of n − 1
    assert eval_stats.newey_west_t(series, lag=0) == pytest.approx(naive * (n / (n - 1)) ** 0.5, abs=0.02)


def test_block_bootstrap_ci_is_deterministic_and_contains_the_mean():
    from app.services import eval_stats

    series = _ar1(n=80)
    mean = sum(series) / len(series)
    first = eval_stats.block_bootstrap_ci(series, block=10)
    assert first == eval_stats.block_bootstrap_ci(series, block=10)  # fixed seed
    low, high = first
    assert low < mean < high
    assert eval_stats.block_bootstrap_ci([1.0, 2.0], block=5) is None
    assert eval_stats.block_bootstrap_ci(series[:9], block=5) is None  # fewer than two whole blocks


def _sector_world(db, dates=8):
    """Two sectors: Tech scores high and returns high, Energy scores low and returns low; INSIDE each sector the
    score is inversely related to the return. The raw IC sees the sector bet; the sector-neutral IC sees inside."""
    names = {"T1": "Technology", "T2": "Technology", "T3": "Technology",
             "E1": "Energy", "E2": "Energy", "E3": "Energy"}
    for symbol, sector in names.items():
        db.add(Ticker(symbol=symbol, is_valid=True, sector=sector))
    for d in range(dates):
        day = date(2026, 1, 1) + timedelta(days=31 * d)
        for symbol, score, ret in (("T1", 90, 10.0), ("T2", 85, 11.0), ("T3", 80, 12.0),
                                   ("E1", 30, -10.0), ("E2", 25, -9.0), ("E3", 20, -8.0)):
            db.add(_outcome(symbol, day, score, ret, extra={"returns": {}, "prior_pct": 0.0}))
    db.commit()


def test_sector_neutral_ic_separates_the_sector_bet_from_stock_picking(db_session):
    _sector_world(db_session)
    result = evaluation.evaluate_by_date(db_session, 30, min_per_date=5)
    total = result["components"]["total"]
    assert total["all"]["mean"] > 0.5  # the raw IC rewards being in the right sector
    assert total["sector_neutral"]["mean"] < 0  # inside each sector the score picks the worse stocks


def test_evaluation_reports_hac_t_bootstrap_ci_and_factor_correlations(db_session):
    _seed(db_session, days=100, step=1)  # daily captures: a 30-day horizon (lag 29) needs 90 dates for the HAC t
    result = evaluation.evaluate_by_date(db_session, 30)
    total = result["components"]["total"]
    assert "t_nw" in total["all"] and total["all"]["t_nw"] is not None
    low, high = total["all"]["ci"]
    assert low <= total["all"]["mean"] <= high
    assert result["spread_ci"] is not None and result["spread_ci"][0] <= result["spread"] <= result["spread_ci"][1]
    corr = result["factor_correlations"]
    assert corr["total"]["fundamental"] == pytest.approx(1.0)  # the seed gives both the same values
    assert corr["total"]["total"] == 1.0 and set(corr) == {label for label, _ in evaluation.COMPONENTS}


def test_trading_day_basis(db_session):
    db_session.add(Ticker(symbol="X", is_valid=True))
    row = _outcome("X", date(2026, 3, 2), 50.0, 3.0,
                   extra={"returns": {}, "trading_returns": {"20": {"ret": 4.0, "excess": 2.5}}})
    db_session.add(row)
    db_session.commit()
    assert backtest.outcome_return(row, 20, basis="trading") == 2.5
    assert backtest.outcome_return(row, 20, excess=False, basis="trading") == 4.0
    assert backtest.outcome_return(row, 60, basis="trading") is None


def test_performance_page_shows_the_wp03_statistics(db_session):
    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import app

    _seed(db_session, days=40, step=1)
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        client = TestClient(app)
        page = client.get("/performance?horizon=30").text
        assert "Newey-West" in page and "Sector-neutral IC" in page and "block bootstrap" in page
        assert "Correlation between the score components" in page
        trading = client.get("/performance?basis=trading&horizon=20")
        assert trading.status_code == 200 and "+20 sessions" in trading.text
        assert client.get("/performance?basis=nonsense&horizon=999").status_code == 200
        client.cookies.set("lang", "ro")
        assert "IC neutru pe sector" in client.get("/performance").text
    finally:
        app.dependency_overrides.clear()
