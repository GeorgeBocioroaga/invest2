"""Evaluation of the score per capture date (SCR-05/06): per-date IC, independent periods, the prior-return control,
quartiles averaged over dates, the extra horizons and the additive column sync."""

import json
from datetime import date, datetime, timedelta, timezone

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
