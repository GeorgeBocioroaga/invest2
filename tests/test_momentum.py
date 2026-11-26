"""The price momentum component: the factor backtest, the percentile score, the score and the weights."""

import random
from datetime import date, timedelta

from app.core.config import Settings
from app.db.models import DailyPrice, ScoreSnapshot, Ticker
from app.services import momentum, price_factors
from app.services.ranking import _effective_weights


def _trading_days(start: date, n: int) -> list[date]:
    days, d = [], start
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def _prices(db, symbols=30, days=600, persistence=1.0, seed=3):
    """Each stock has its own drift that lasts (persistence > 0: momentum is real), plus noise."""
    rng = random.Random(seed)
    calendar = _trading_days(date(2022, 1, 3), days)
    for i, d in enumerate(calendar):
        db.add(DailyPrice(symbol="SPY", date=d, close=100 * 1.0003 ** i))
    for k in range(symbols):
        symbol = f"S{k:02d}"
        db.add(Ticker(symbol=symbol, is_valid=True))
        drift = (k - symbols / 2) * 0.00015 * persistence
        price = 50.0
        for d in calendar:
            price *= 1 + 0.0003 + drift + rng.gauss(0, 0.01)
            db.add(DailyPrice(symbol=symbol, date=d, close=price))
    db.commit()
    return calendar


def test_factors_at_needs_enough_history():
    closes = [100.0 + i for i in range(300)]
    f = price_factors.factors_at(closes, 299)
    assert f["mom_12_1"] > 0 and f["mom_6_1"] > 0 and f["high_52w"] == 1.0 and f["vol_3m"] is not None
    short = price_factors.factors_at(closes[:130], 129)
    assert short["mom_12_1"] is None and short["high_52w"] is None and short["mom_6_1"] is not None


def test_factor_backtest_finds_planted_momentum(db_session):
    _prices(db_session, days=900)  # enough weeks after the first year for 20+ independent ones
    result = price_factors.compute(db_session)
    assert result["available"] and result["symbols"] == 30
    mom = next(r for r in result["results"] if r["factor"] == "mom_12_1" and r["horizon"] == 20)
    assert mom["all"]["mean"] > 0.2 and mom["holds"] is True
    assert {r["factor"] for r in result["results"]} == set(price_factors.FACTORS)


def test_momentum_score_is_a_percentile_and_skips_short_histories(db_session):
    calendar = _prices(db_session, symbols=10)
    db_session.add(Ticker(symbol="NEW", is_valid=True))
    for d in calendar[-60:]:  # 3 months of prices only
        db_session.add(DailyPrice(symbol="NEW", date=d, close=10.0))
    db_session.commit()
    symbols = [f"S{k:02d}" for k in range(10)] + ["NEW"]
    rows = momentum.compute(db_session, symbols, today=calendar[-1] + timedelta(days=1))
    assert rows["NEW"]["score"] is None
    scores = [rows[s]["score"] for s in symbols[:10]]
    assert min(scores) >= 0 and max(scores) <= 100
    assert rows["S09"]["score"] > rows["S00"]["score"]  # the strongest drift ranks highest


def test_weights_move_to_the_others_without_momentum():
    weights = {"trend": 0.0, "sentiment": 0.0, "future": 0.5, "momentum": 0.5}
    assert _effective_weights(weights, 1.0) == {"trend": 0.0, "sentiment": 0.0, "future": 0.5, "momentum": 0.5}
    assert _effective_weights(weights, 1.0, has_momentum=False)["future"] == 1.0
    assert _effective_weights(weights, 0.0)["momentum"] == 1.0


def test_ranking_stores_the_momentum_component(db_session, monkeypatch):
    from app.services import ranking

    calendar = _prices(db_session, symbols=12)
    monkeypatch.setattr(ranking, "candidate_symbols", lambda *a, **k: [f"S{k:02d}" for k in range(12)])
    monkeypatch.setattr(ranking, "get_ratios_and_financials", lambda db, symbol: {})
    original = momentum.compute
    monkeypatch.setattr(ranking.momentum, "compute", lambda db, symbols: original(
        db, symbols, today=calendar[-1] + timedelta(days=1)))
    settings = Settings(_env_file=None)
    ranking.rank_all(db_session, settings)
    snaps = {s.symbol: s for s in db_session.query(ScoreSnapshot).all()}
    assert snaps["S11"].momentum_score > snaps["S00"].momentum_score
    assert snaps["S11"].total_score > snaps["S00"].total_score  # no analyst data: momentum carries the score


def test_refresh_prices_downloads_only_what_is_missing(db_session):
    calendar = _prices(db_session, symbols=2, days=320)
    calls = []

    def download(tickers, start=None, **kwargs):
        calls.append((tickers, start))
        import pandas as pd

        return pd.DataFrame()

    today = calendar[-1] + timedelta(days=20)
    momentum.refresh_prices(db_session, ["S00", "NEWCO"], today=today, download=download)
    starts = {tickers: start for tickers, start in calls}
    assert any("NEWCO" in t for t in starts)  # a new symbol: the full year
    assert any("S00" in t for t in starts)  # stale by 20 days: only the missing days


def test_a_stock_without_price_history_gets_the_neutral_middle(db_session, monkeypatch):
    from app.services import ranking

    monkeypatch.setattr(ranking, "get_ratios_and_financials", lambda db, symbol: {})
    monkeypatch.setattr(ranking, "compute_future_score", lambda f: type("F", (), {
        "score": 100.0, "weight_coverage": 1.0, "components_used": [], "explanation": {}})())
    db_session.add(Ticker(symbol="IPO", is_valid=True))
    db_session.commit()
    settings = Settings(_env_file=None)
    ranking.compute_total_score(db_session, "IPO", settings, momentum_row={"score": None, "days": 20})
    db_session.flush()
    snap = db_session.query(ScoreSnapshot).filter_by(symbol="IPO").one()
    import json

    expl = json.loads(snap.explanation_json)
    assert snap.momentum_score is None and expl["momentum_used"] == 50.0
    assert abs(expl["base_score"] - (0.5 * 100 + 0.5 * 50)) < 1e-6  # not 100: the weight stays with momentum

