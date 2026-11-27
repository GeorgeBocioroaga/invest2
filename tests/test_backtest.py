"""Point-in-time backtest (WP-03, defect F-05): the capture reads a bounded window of score snapshots without their
explanation JSON, the entry price is the adjusted close of the signal day from daily_prices (never the unadjusted
current price), the returns come from daily_prices (yfinance only for what is missing, then stored), and the
horizons also exist in trading days on SPY's calendar."""

from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone

import pandas as pd
import pytest
from sqlalchemy import event, select

from app.db.models import DailyPrice, ScoreSnapshot, SignalOutcome, Ticker
from app.services import backtest

TODAY = date(2026, 11, 27)


def _weekdays(start: date, end: date) -> list[date]:
    days, day = [], start
    while day <= end:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def _prices(db, symbol, start, end, base=100.0, step=1.0, skip=()):
    """One close per weekday: base, base + step, ... (`skip`: holidays with no close)."""
    for i, day in enumerate(d for d in _weekdays(start, end) if d not in skip):
        db.add(DailyPrice(symbol=symbol, date=day, close=base + step * i))


def _ts(day: date, hour: int = 20) -> datetime:
    return datetime.combine(day, time(hour), tzinfo=timezone.utc)


def _statements(db):
    seen: list[str] = []
    engine = db.get_bind()

    def listener(conn, cursor, sql, *args):
        seen.append(sql)

    event.listen(engine, "before_cursor_execute", listener)
    return seen, lambda: event.remove(engine, "before_cursor_execute", listener)


# ── Capture ──────────────────────────────────────────────────────────────────

def test_capture_reads_a_bounded_window_without_the_explanation(db_session):
    db_session.add_all([Ticker(symbol="MU", is_valid=True, current_price=999.0), Ticker(symbol="NVDA", is_valid=True)])
    for days_ago in (60, 2, 1):
        day = TODAY - timedelta(days=days_ago)
        for hour, score in ((9, 40.0), (21, 60.0)):
            db_session.add(ScoreSnapshot(symbol="MU", as_of_ts=_ts(day, hour), total_score=score,
                                         explanation_json=json.dumps({"big": "x" * 1000})))
    db_session.add(SignalOutcome(symbol="MU", as_of_date=TODAY - timedelta(days=60), as_of_ts=_ts(TODAY, 0),
                                 status="complete"))
    db_session.add(ScoreSnapshot(symbol="NVDA", as_of_ts=_ts(TODAY, 3), total_score=70.0))
    db_session.commit()

    sql, stop = _statements(db_session)
    try:
        result = backtest.capture_signals(db_session, today=TODAY)
    finally:
        stop()
    snapshot_reads = [s for s in sql if "FROM score_snapshots" in s]
    assert snapshot_reads and all("explanation_json" not in s for s in snapshot_reads)
    assert all("as_of_ts >=" in s for s in snapshot_reads)
    assert result["captured"] == 3  # MU on the last two days, NVDA today; the day 60 days ago was captured before
    rows = db_session.execute(select(SignalOutcome).where(SignalOutcome.status == "pending")
                              .order_by(SignalOutcome.symbol, SignalOutcome.as_of_date)).scalars().all()
    assert [(r.symbol, r.total_score) for r in rows] == [("MU", 60.0), ("MU", 60.0), ("NVDA", 70.0)]  # day's latest
    assert all(r.entry_price is None for r in rows)  # never Ticker.current_price (unadjusted, intraday)


def test_capture_catches_up_after_a_long_gap(db_session):
    db_session.add(Ticker(symbol="MU", is_valid=True))
    db_session.add(SignalOutcome(symbol="MU", as_of_date=TODAY - timedelta(days=20), as_of_ts=_ts(TODAY),
                                 status="complete"))
    db_session.add(ScoreSnapshot(symbol="MU", as_of_ts=_ts(TODAY - timedelta(days=12)), total_score=1.0))
    db_session.commit()
    assert backtest.capture_signals(db_session, today=TODAY)["captured"] == 1


# ── Outcomes from daily_prices ───────────────────────────────────────────────

SIGNAL_DAY = date(2026, 7, 1)  # a Wednesday


def _outcome(db, symbol="MU", day=SIGNAL_DAY, entry=None, status="pending"):
    db.add(Ticker(symbol=symbol, is_valid=True)) if db.get(Ticker, symbol) is None else None
    row = SignalOutcome(symbol=symbol, as_of_date=day, as_of_ts=_ts(day), total_score=50.0, entry_price=entry,
                        status=status)
    db.add(row)
    return row


def _no_download(*args, **kwargs):
    raise AssertionError("yfinance was called although daily_prices has the data")


def test_update_outcomes_reads_daily_prices_only(db_session):
    _prices(db_session, "MU", date(2026, 5, 1), date(2026, 11, 20), base=100.0, step=1.0)
    _prices(db_session, "SPY", date(2026, 5, 1), date(2026, 11, 20), base=500.0, step=0.0)
    row = _outcome(db_session)
    db_session.commit()

    result = backtest.update_outcomes(db_session, today=TODAY, download=_no_download)

    assert result["completed"] == 1 and result["downloaded"] == 0
    entry = db_session.get(DailyPrice, ("MU", SIGNAL_DAY)).close
    assert row.entry_price == entry  # the adjusted close of the signal day
    target = db_session.get(DailyPrice, ("MU", SIGNAL_DAY + timedelta(days=30))).close
    assert row.return_30d_pct == pytest.approx((target - entry) / entry * 100, abs=1e-3)
    assert row.excess_30d_pct == pytest.approx(row.return_30d_pct, abs=1e-3)  # SPY flat
    extra = json.loads(row.extra_json)
    trading = extra["trading_returns"]
    assert set(trading) == {"1", "5", "10", "20", "60"}
    assert trading["5"]["ret"] == pytest.approx(5 / entry * 100, abs=1e-3)  # +1 per trading day
    assert trading["60"]["excess"] == pytest.approx(60 / entry * 100, abs=1e-3)
    assert extra["trading_done"] is True and extra["trading_entry"] == {"date": "2026-07-01", "close": entry}


def test_trading_days_follow_spys_calendar(db_session):
    holiday = date(2026, 7, 3)  # Friday: no close for anyone
    _prices(db_session, "MU", date(2026, 6, 1), date(2026, 11, 20), skip=(holiday,))
    _prices(db_session, "SPY", date(2026, 6, 1), date(2026, 11, 20), base=500.0, step=0.0, skip=(holiday,))
    row = _outcome(db_session, day=date(2026, 7, 2))  # Thursday, the day before the holiday
    db_session.commit()
    backtest.update_outcomes(db_session, today=TODAY, download=_no_download)
    trading = json.loads(row.extra_json)["trading_returns"]
    entry = row.entry_price
    # +1 trading day = Monday 6 July (the Friday holiday is not a trading day)
    monday = db_session.get(DailyPrice, ("MU", date(2026, 7, 6))).close
    assert trading["1"]["ret"] == pytest.approx((monday - entry) / entry * 100, abs=1e-3)


def test_signal_on_a_weekend_enters_at_the_next_close(db_session):
    _prices(db_session, "MU", date(2026, 6, 1), date(2026, 11, 20))
    _prices(db_session, "SPY", date(2026, 6, 1), date(2026, 11, 20), base=500.0, step=0.0)
    row = _outcome(db_session, day=date(2026, 7, 4))  # Saturday
    db_session.commit()
    backtest.update_outcomes(db_session, today=TODAY, download=_no_download)
    assert row.entry_price == db_session.get(DailyPrice, ("MU", date(2026, 7, 6))).close


def test_missing_prices_are_downloaded_once_and_stored(db_session):
    _prices(db_session, "SPY", date(2026, 5, 1), date(2026, 11, 20), base=500.0, step=0.0)
    row = _outcome(db_session, symbol="AMD")
    db_session.commit()
    asked: list[str] = []

    def download(tickers, start, end, **kwargs):
        asked.append(tickers)
        index = pd.DatetimeIndex([pd.Timestamp(d) for d in _weekdays(date(2026, 5, 1), date(2026, 11, 20))])
        columns = pd.MultiIndex.from_product([tickers.split(), ["Close"]])
        return pd.DataFrame([[50.0] * len(columns)] * len(index), index=index, columns=columns)

    result = backtest.update_outcomes(db_session, today=TODAY, download=download)
    assert asked and all("AMD" in a for a in asked) and len(asked) == 1
    assert result["downloaded"] == 1
    assert db_session.get(DailyPrice, ("AMD", SIGNAL_DAY)).close == 50.0  # stored for next time
    assert row.return_30d_pct == 0.0
    backtest.update_outcomes(db_session, today=TODAY, download=_no_download)  # nothing left to download


def test_a_legacy_entry_price_is_kept_but_trading_returns_use_daily_prices(db_session):
    _prices(db_session, "MU", date(2026, 5, 1), date(2026, 11, 20), base=100.0)
    _prices(db_session, "SPY", date(2026, 5, 1), date(2026, 11, 20), base=500.0, step=0.0)
    row = _outcome(db_session, entry=999.0, status="complete")
    row.return_30d_pct = 1.0
    db_session.commit()
    backtest.update_outcomes(db_session, today=TODAY, download=_no_download)
    assert row.entry_price == 999.0 and row.return_30d_pct == 1.0  # history is not rewritten
    extra = json.loads(row.extra_json)
    assert extra["trading_entry"]["close"] == db_session.get(DailyPrice, ("MU", SIGNAL_DAY)).close
    assert backtest.outcome_return(row, 20, basis="trading") == extra["trading_returns"]["20"]["excess"]


def test_fill_trading_does_not_leak_future_prices_on_historical_replay(db_session):
    """Q-01: calling update_outcomes(today=past_date) when daily_prices already has later closes must not look ahead."""
    _prices(db_session, "MU", date(2026, 6, 1), date(2026, 11, 20), base=100.0, step=1.0)
    _prices(db_session, "SPY", date(2026, 6, 1), date(2026, 11, 20), base=500.0, step=0.0)
    row = _outcome(db_session, day=date(2026, 7, 1))
    db_session.commit()

    backtest.update_outcomes(db_session, today=date(2026, 7, 2), download=_no_download)
    extra = json.loads(row.extra_json)
    assert set(extra["trading_returns"]) == {"1"}
    assert extra.get("trading_done") is not True


def test_import_prices_rescales_history_after_split(db_session):
    """Q-02: an incremental refresh whose overlap jumps >0.5% (2:1 split) reloads the symbol's full stored history."""
    from app.services import reddit_history

    for day, close in ((date(2026, 6, 1), 200.0), (date(2026, 6, 10), 210.0), (date(2026, 6, 15), 220.0)):
        db_session.add(DailyPrice(symbol="NVDA", date=day, close=close))
    db_session.commit()

    calls: list[tuple[str, str, str]] = []

    def fake_download(tickers, start, end, **kwargs):
        calls.append((tickers, start, end))
        names = tickers.split()
        if start <= "2026-06-01":
            dates = [date(2026, 6, 1), date(2026, 6, 10), date(2026, 6, 15), date(2026, 6, 18)]
            vals = {"NVDA": [100.0, 105.0, 110.0, 112.0], "SPY": [500.0, 501.0, 502.0, 503.0]}
        else:
            dates = [date(2026, 6, 15), date(2026, 6, 18)]
            vals = {"NVDA": [110.0, 112.0], "SPY": [502.0, 503.0]}
        index = pd.DatetimeIndex([pd.Timestamp(d) for d in dates])
        columns = pd.MultiIndex.from_product([names, ["Close"]])
        data = [[vals[n][i] for n in names] for i in range(len(dates))]
        return pd.DataFrame(data, index=index, columns=columns)

    result = reddit_history.import_prices(db_session, ["NVDA"], date(2026, 6, 12), date(2026, 6, 18),
                                          download=fake_download)
    assert result["rescaled"] == 1
    assert len(calls) == 2 and calls[1][0] == "NVDA" and calls[1][1] == "2026-06-01"
    assert db_session.get(DailyPrice, ("NVDA", date(2026, 6, 1))).close == 100.0
    assert db_session.get(DailyPrice, ("NVDA", date(2026, 6, 18))).close == 112.0
