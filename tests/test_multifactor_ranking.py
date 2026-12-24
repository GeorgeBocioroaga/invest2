"""The score v2 from end to end (WP-08): adaptive weights, the ranking, the outcomes, the evaluation, the pages."""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from app.core.config import BASE_DIR, Settings
from app.db.models import ScoreSnapshot, SignalOutcome, Ticker
from app.db.session import get_db
from app.main import app
from app.services import ranking
from app.services import runtime_settings as rs
from app.services.backtest import COMPONENTS, capture_signals
from app.services.evaluation import evaluate_by_date, ic_decay
from app.services.factor_score import FactorScore
from app.web.dashboard_views import weight_percents

NOW = datetime.now(tz=timezone.utc)
WEIGHTS = {"trend": 0.0, "sentiment": 0.0, "future": 0.30, "revisions": 0.25, "quality": 0.20, "momentum": 0.25,
           "insider": 0.0}
FULL = {"future": 1.0, "revisions": 1.0, "quality": 1.0}
FACTORS = {"revision_score", "quality_score", "insider_score"}


# ── Weights ──────────────────────────────────────────────────────────────────

def test_full_coverage_keeps_the_weights():
    assert ranking._effective_weights(WEIGHTS, FULL) == pytest.approx(WEIGHTS)


def test_each_pillar_gives_way_by_its_own_coverage():
    eff = ranking._effective_weights({**WEIGHTS, "insider": 0.1}, {"future": 1.0, "revisions": 0.0, "quality": 0.5})
    total = 0.30 + 0.10 + 0.25 + 0.10
    assert eff["revisions"] == 0.0 and eff["quality"] == pytest.approx(0.10 / total)
    assert eff["momentum"] == pytest.approx(0.25 / total) and eff["insider"] == pytest.approx(0.10 / total)
    assert sum(eff.values()) == pytest.approx(1.0)


def test_one_number_as_coverage_keeps_the_old_keys():
    old = {"trend": 0.2, "sentiment": 0.1, "future": 0.7}
    assert set(ranking._effective_weights(old, 1.0)) == {"trend", "sentiment", "future", "momentum"}
    eff = ranking._effective_weights(WEIGHTS, 0.0)
    assert eff["momentum"] == 1.0 and eff["revisions"] == eff["quality"] == 0.0


def test_nothing_left_gives_all_zeros():
    eff = ranking._effective_weights({"future": 1.0}, {"future": 0.0})
    assert set(eff) == set(WEIGHTS) and not any(eff.values())


def test_low_data_looks_at_the_pillars_in_use():
    coverage = {"future": 0.5, "revisions": 1.0, "quality": 0.0}
    assert ranking._data_coverage(WEIGHTS, coverage) == pytest.approx((0.30 * 0.5 + 0.25) / 0.75)
    assert ranking._data_coverage({"future": 1.0}, coverage) == 0.5
    assert ranking._data_coverage({"momentum": 1.0}, coverage) == 0.5  # none in use: the Future Score's


# ── The ranking ──────────────────────────────────────────────────────────────

FUNDAMENTALS = {
    "current_price": 100.0, "target_mean_price": 130.0, "recommendation_mean": 1.8, "peg": 1.2, "analyst_count": 20,
    "revenue_growth_yoy": 0.2, "sector": "Technology", "fcf": 5e9, "operating_margin": 0.25, "roe": 0.2,
    "extra": {"market_cap": 100e9, "total_debt": 1e9, "total_cash": 5e9, "ebitda": 8e9, "operating_cashflow": 7e9},
    "estimates": {"0y": {"avg": 4.0}, "+1y": {"avg": 5.0, "low": 4.5, "high": 5.5}},
    "revisions": {"trend": {"0y": {"current": 4.0, "30daysAgo": 3.9, "90daysAgo": 3.8}},
                  "revisions": {"0y": {"upLast30days": 8, "downLast30days": 2}}},
}


def _rank(db, monkeypatch, fundamentals, momentum_row=None, **settings):
    db.merge(Ticker(symbol="ACME", is_valid=True, market_cap=100e9))
    db.commit()
    monkeypatch.setattr(ranking, "get_ratios_and_financials", lambda db, symbol: fundamentals)
    ranking.compute_total_score(db, "ACME", Settings(_env_file=None, **settings), momentum_row=momentum_row)
    db.commit()
    snap = db.execute(select(ScoreSnapshot).order_by(ScoreSnapshot.id.desc())).scalars().first()
    return snap, json.loads(snap.explanation_json)


def test_a_snapshot_stores_every_factor_and_its_explanation(db_session, monkeypatch):
    row = {"score": 80.0, "mom_12_1": 0.4, "mom_12_1_vol": 1.3, "sector_pct": 66.7, "days": 300}
    snap, expl = _rank(db_session, monkeypatch, FUNDAMENTALS, row)
    assert snap.revision_score > 50 and snap.quality_score > 50 and snap.insider_score is None
    assert expl["data_coverage"] == {"future": 1.0, "revisions": 1.0, "quality": 1.0, "insider": 0.0, "penalized": 1.0}
    assert expl["penalties"]["low_data"] == 0.0 and expl["insider_used"] == 50.0
    expected = (0.30 * snap.fundamental_score + 0.25 * snap.revision_score + 0.20 * snap.quality_score + 0.25 * 80.0)
    assert expl["base_score"] == pytest.approx(expected, abs=0.01)
    assert expl["momentum"]["mom_12_1_vol"] == 1.3 and expl["momentum"]["sector_pct"] == 66.7
    assert expl["revisions_explanation"]["breadth_30d"]["up"] == 8
    assert expl["quality_explanation"]["fcf_yield"]["value_pct"] == 5.0
    assert expl["insider_explanation"]["status"] == "no_cached_filings"


def test_missing_factors_are_null_and_neutral_not_zero(db_session, monkeypatch):
    snap, expl = _rank(db_session, monkeypatch, {}, {"score": None, "days": 20}, SCORE_WEIGHT_INSIDER=0.25)
    assert (snap.revision_score, snap.quality_score, snap.insider_score) == (None, None, None)
    assert expl["effective_weights"]["momentum"] == expl["effective_weights"]["insider"] == 0.5
    assert expl["base_score"] == pytest.approx(50.0) and expl["penalties"]["low_data"] == 8.0


def test_a_snapshot_without_currencies_does_not_use_the_tickers_market_cap(db_session, monkeypatch):
    """A snapshot from before v2: TSMC's cash flow in TWD over its market cap in USD would score 100."""
    old = {"fcf": 8.7e11, "operating_margin": 0.4, "extra": {"country": "Taiwan"}}
    _, expl = _rank(db_session, monkeypatch, old, {"score": 50.0})
    assert "fcf_yield" not in expl["quality_explanation"]
    known = {**old, "fcf": 8e9, "extra": {"currency": "USD", "financial_currency": "USD"}}
    _, expl = _rank(db_session, monkeypatch, known, {"score": 50.0})
    assert expl["quality_explanation"]["fcf_yield"]["value_pct"] == 8.0


def test_the_insider_weight_counts_once_set(db_session, monkeypatch):
    monkeypatch.setattr(ranking, "compute_insider_score", lambda symbol, cached_only: FactorScore(90.0, {}, 1, 1.0))
    without, _ = _rank(db_session, monkeypatch, FUNDAMENTALS, {"score": 50.0})
    with_it, expl = _rank(db_session, monkeypatch, FUNDAMENTALS, {"score": 50.0}, SCORE_WEIGHT_INSIDER=1.0)
    assert without.insider_score == 90.0 and with_it.total_score > without.total_score
    assert expl["effective_weights"]["insider"] == 0.5


# ── Outcomes and evaluation ──────────────────────────────────────────────────

def test_capture_copies_the_factors(db_session):
    db_session.add(Ticker(symbol="ACME", is_valid=True))
    db_session.add(ScoreSnapshot(symbol="ACME", as_of_ts=NOW, total_score=60, revision_score=61, quality_score=62,
                                 insider_score=63))
    db_session.commit()
    capture_signals(db_session)
    row = db_session.execute(select(SignalOutcome)).scalars().one()
    assert (row.revision_score, row.quality_score, row.insider_score) == (61, 62, 63)


def test_evaluation_covers_the_new_factors_and_skips_the_dates_without_them(db_session):
    for k in range(8):
        db_session.add(Ticker(symbol=f"S{k}", is_valid=True))
    for days_ago, has_factors in ((120, False), (80, True), (40, True)):
        day = NOW - timedelta(days=days_ago)
        for k in range(8):
            factors = {"revision_score": k, "quality_score": 7 - k, "insider_score": 50.0} if has_factors else {}
            db_session.add(SignalOutcome(symbol=f"S{k}", as_of_date=day.date(), as_of_ts=day, total_score=k,
                                         fundamental_score=k, momentum_score=k, return_30d_pct=k, excess_30d_pct=k,
                                         entry_price=10, status="complete", **factors))
    db_session.commit()
    result = evaluate_by_date(db_session, 30)
    ics = {name: (c["all"]["n"], c["all"]["mean"]) for name, c in result["components"].items()}
    assert set(ics) == {name for name, _ in COMPONENTS} and len(ics) == 8
    assert ics["total"] == ics["fundamental"] == (3, 1.0)
    assert ics["revisions"] == (2, 1.0) and ics["quality"] == (2, -1.0)
    assert ics["insider"] == (0, None)  # the same value everywhere ranks nothing
    assert result["factor_correlations"]["revisions"]["quality"] == -1.0
    assert ic_decay(db_session, (30,))[0]["quality"] == -1.0


# ── Settings and pages ───────────────────────────────────────────────────────

def test_weights_are_checked_before_any_is_saved(db_session):
    for bad in (-0.1, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            rs.save_scoring_weights(db_session, 0.9, 0.1, 0.0, insider=bad)
    config = rs.load_scoring_config(db_session, Settings(_env_file=None))
    assert config.weights == WEIGHTS
    rs.save_scoring_weights(db_session, 0.0, 0.0, 0.5, 0.2, 0.1, 0.1, 0.1)
    db_session.flush()
    assert rs.load_scoring_config(db_session, Settings(_env_file=None)).weights == {
        "trend": 0.0, "sentiment": 0.0, "future": 0.5, "momentum": 0.2, "revisions": 0.1, "quality": 0.1, "insider": 0.1}


def test_weight_percents_add_up_whatever_was_saved():
    assert weight_percents({"future": 0.5, "momentum": 0.5, "revisions": 0.25, "quality": 0.20, "insider": 0.0}) == {
        "future": 34, "momentum": 34, "revisions": 17, "quality": 14, "insider": 0}
    assert weight_percents({"future": 0.0}) == {"future": 0} and weight_percents({}) == {}


@pytest.fixture()
def client(db_session, monkeypatch):
    for key in ("FUNDAMENTAL", "REVISIONS", "QUALITY", "MOMENTUM", "INSIDER", "SENTIMENT", "TREND"):
        monkeypatch.setenv(f"SCORE_WEIGHT_{key}", str(getattr(Settings(_env_file=None), f"SCORE_WEIGHT_{key}")))
    db_session.add_all([
        Ticker(symbol="ACME", is_valid=True, company_name="Acme"), Ticker(symbol="OLD", is_valid=True),
        ScoreSnapshot(symbol="ACME", as_of_ts=NOW, total_score=77, fundamental_score=71, revision_score=62,
                      quality_score=83, insider_score=54, momentum_score=45, reddit_trend_score=1,
                      reddit_sentiment_score=50, explanation_json=json.dumps(
                          {"weights": WEIGHTS, "momentum": {"mom_12_1": 0.3, "high_52w": 0.9, "sector_pct": 88.4}})),
        ScoreSnapshot(symbol="OLD", as_of_ts=NOW, total_score=40, fundamental_score=40, momentum_score=40,
                      explanation_json=json.dumps({"weights": {"future": 0.5, "momentum": 0.5},
                                                   "momentum": {"mom_12_1": 0.1, "high_52w": 0.8}})),
    ])
    db_session.commit()
    app.dependency_overrides[get_db] = lambda: db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def test_dashboard_lists_the_weights_in_use(client):
    assert "weights: fundamental 30%, revisions 25%, quality 20%, momentum 25%" in _text(client.get("/").text)
    client.cookies.set("lang", "ro")
    assert "ponderi: fundamental 30%, revizii 25%, calitate 20%, momentum 25%" in _text(client.get("/").text)


def test_detail_shows_every_factor(client):
    text = _text(client.get("/api/dashboard/detail/ACME?min_mentions=0").text)
    for part in ("Fundamental (30%) 71", "Revisions (25%) 62", "Quality (20%) 83", "Momentum (25%) 45",
                 "Percentile within the sector 88", "Insiders (0%) 54", "Sentiment (0%) 50"):
        assert part in text
    old = _text(client.get("/api/dashboard/detail/OLD?min_mentions=0").text)  # scored before the v2 factors
    assert "Revisions —" in old and "Insiders —" in old and "Percentile within the sector" not in old


def test_csv_has_the_factors(client):
    rows = list(csv.DictReader(io.StringIO(client.get("/export.csv?min_mentions=0").text)))
    acme, old = (next(r for r in rows if r["symbol"] == s) for s in ("ACME", "OLD"))
    assert (acme["revision_score"], acme["quality_score"], acme["insider_score"]) == ("62.0", "83.0", "54.0")
    assert old["revision_score"] == old["quality_score"] == old["insider_score"] == ""


@pytest.mark.parametrize("lang, labels", [("en", ("Revisions", "Quality", "Insiders")),
                                          ("ro", ("Revizii", "Calitate", "Insideri"))])
def test_performance_shows_the_eight_series(client, db_session, lang, labels):
    day = NOW - timedelta(days=60)
    for symbol, value in (("ACME", 5.0), ("OLD", -5.0)):
        db_session.add(SignalOutcome(symbol=symbol, as_of_date=day.date(), as_of_ts=day, total_score=50 + value,
                                     return_30d_pct=value, excess_30d_pct=value, entry_price=10, status="complete"))
    db_session.commit()
    client.cookies.set("lang", lang)
    response = client.get("/performance")
    assert response.status_code == 200
    for label in labels:
        assert response.text.count(f"<th>{label}</th>") == 3  # correlations between components, decay, pooled
        assert f"<strong>{label}</strong>" in response.text


def test_settings_offer_and_save_the_seven_weights(client, db_session):
    page = client.get("/settings").text
    for name in ("fundamental", "revisions", "quality", "momentum", "insider", "sentiment", "trend"):
        assert f"&#34;{name}&#34;" in page
    form = {"subreddits_json": "[]", "min_market_cap": "2000000000", "ingest_sorts": "hot"}
    seven = {"fundamental": 0.2, "revisions": 0.2, "quality": 0.2, "momentum": 0.2, "insider": 0.1, "sentiment": 0.05,
             "trend": 0.05}
    client.post("/settings", data={**form, "weights_json": json.dumps(seven)})
    weights = rs.load_scoring_config(db_session, Settings(_env_file=None)).weights
    assert weights == {**{k: v for k, v in seven.items() if k != "fundamental"}, "future": 0.2}
    # the three or four weights of before: the others get 0
    client.post("/settings", data={**form, "weights_json": json.dumps({"fundamental": 0.6, "momentum": 0.4})})
    weights = rs.load_scoring_config(db_session, Settings(_env_file=None)).weights
    assert {k: v for k, v in weights.items() if v} == {"future": 0.6, "momentum": 0.4}
    refused = client.post("/settings", data={**form, "weights_json": '{"insider": -1, "momentum": 2}'})
    assert "Weights cannot be negative" in refused.text


def test_pages_write_nothing_and_ask_no_one(client, db_session, monkeypatch):
    from app.services import finance_provider, sec_client

    def refuse(*a, **k):
        raise AssertionError("a request to an outside service")

    monkeypatch.setattr(finance_provider.yf, "Ticker", refuse)
    monkeypatch.setattr(finance_provider.yf, "download", refuse)
    monkeypatch.setattr(sec_client.SecClient, "_get", refuse)
    writes = []
    event.listen(db_session.get_bind(), "before_cursor_execute", lambda c, cur, sql, *a: writes.append(sql)
                 if sql.lstrip().split(" ")[0].upper() in ("INSERT", "UPDATE", "DELETE") else None)
    for path in ("/?min_mentions=0", "/?min_mentions=0&s=ACME", "/api/dashboard/detail/ACME?min_mentions=0",
                 "/settings", "/performance", "/export.csv?min_mentions=0"):
        assert client.get(path).status_code == 200
    assert writes == []


# ── Q-10 ─────────────────────────────────────────────────────────────────────

def test_every_module_stays_under_400_lines():
    long = {str(p.relative_to(BASE_DIR)): n for p in Path(BASE_DIR, "app").rglob("*.py")
            if (n := len(p.read_text(encoding="utf-8").splitlines())) >= 400}
    assert long == {}
