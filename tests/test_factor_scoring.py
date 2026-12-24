"""The factors of the score v2 (WP-08): forward EPS growth, estimate revisions, quality; Yahoo's tables behind them."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest
from sqlalchemy import select

from app.db.models import FundamentalsSnapshot, Ticker
from app.services import finance_provider as fp
from app.services import fundamentals_extra as fx
from app.services.future_scoring import compute_future_score
from app.services.quality_scoring import compute_quality_score
from app.services.revision_scoring import compute_revision_score

# ── Future Score: forward growth, dispersion, thin coverage ──────────────────


def _estimates(this_year: float, next_year: float, low: float | None = None, high: float | None = None) -> dict:
    row = {"avg": next_year}
    if low is not None:
        row.update(low=low, high=high)
    return {"0y": {"avg": this_year}, "+1y": row}


@pytest.mark.parametrize("metrics, value, basis", [
    # the consensus wins over everything, even with a brilliant last quarter
    ({"estimates": _estimates(2.0, 2.4), "forward_eps": 9.0, "trailing_eps": 1.0, "earnings_growth": 3.0},
     20.0, "consensus_1y"),
    ({"forward_eps": 3.0, "trailing_eps": 2.0, "earnings_growth": -0.5}, 50.0, "forward_vs_trailing"),
    ({"forward_eps": 3.0, "extra": {"trailing_eps": 2.0}}, 50.0, "forward_vs_trailing"),
    ({"forward_eps": 3.0, "trailing_eps": None, "extra": {"trailing_eps": 2.0}}, 50.0, "forward_vs_trailing"),
    # a loss, or almost no profit, in the base year: the percentage would mean nothing
    ({"estimates": _estimates(-1.0, 1.0), "forward_eps": 1.0, "trailing_eps": 0.04, "earnings_growth": 0.1},
     10.0, "trailing_yoy"),
    # EPS in two currencies (a foreign issuer)
    ({"forward_eps": 3.0, "earnings_growth": 0.1,
      "extra": {"trailing_eps": 90.0, "currency": "USD", "financial_currency": "TWD"}}, 10.0, "trailing_yoy"),
])
def test_eps_growth_prefers_forward_figures(metrics, value, basis):
    growth = compute_future_score(metrics).explanation["earnings_growth"]
    assert growth["value_pct"] == pytest.approx(value) and growth["basis"] == basis


def test_growth_is_left_out_without_any_figure():
    score = compute_future_score({"estimates": _estimates(-1.0, 1.0), "peg": 1.0})
    assert "earnings_growth" not in score.explanation and score.weight_coverage == pytest.approx(0.10)


@pytest.mark.parametrize("low, high, penalty", [(1.8, 2.2, 0.0), (1.5, 2.5, 0.0), (1.0, 3.0, 5.0), (-4.0, 8.0, 10.0)])
def test_scattered_estimates_cost_up_to_ten_points(low, high, penalty):
    agreed = compute_future_score({"estimates": _estimates(1.6, 2.0)})
    scattered = compute_future_score({"estimates": _estimates(1.6, 2.0, low, high)})
    assert scattered.explanation["dispersion"]["penalty"] == penalty
    assert scattered.score == pytest.approx(agreed.score - penalty, abs=0.01)


def test_dispersion_is_not_measured_around_zero_and_never_goes_below_zero():
    assert "dispersion" not in compute_future_score({"estimates": _estimates(1.0, 0.05, -1.0, 1.0)}).explanation
    assert compute_future_score({"estimates": _estimates(2.0, 1.0, -3.0, 5.0)}).score == 0.0


@pytest.mark.parametrize("count, factor", [(None, 1.0), (1, 0.6), (2, 0.8), (3, 1.0), (40, 1.0)])
def test_few_analysts_lower_the_coverage_not_the_score(count, factor):
    metrics = {"current_price": 100.0, "target_mean_price": 120.0, "earnings_growth": 0.1}
    alone, counted = compute_future_score(metrics), compute_future_score({**metrics, "analyst_count": count})
    assert counted.score == alone.score
    assert counted.weight_coverage == pytest.approx(alone.weight_coverage * factor)
    assert ("thin_analyst_coverage" in counted.explanation) is (factor < 1.0)


# ── Revisions ────────────────────────────────────────────────────────────────

def _revisions(current, d30=None, d90=None, up=None, down=None, periods=("0y", "+1y")) -> dict:
    trend = {k: v for k, v in (("current", current), ("30daysAgo", d30), ("90daysAgo", d90)) if v is not None}
    counts = {k: v for k, v in (("upLast30days", up), ("downLast30days", down)) if v is not None}
    return {"revisions": {"trend": {p: trend for p in periods}, "revisions": {p: counts for p in periods}}}


def test_unchanged_estimates_are_neutral():
    score = compute_revision_score(_revisions(2.0, 2.0, 2.0))
    assert score.score == 50.0 and score.weight_coverage == pytest.approx(0.70) and score.components_used == 2


def test_raised_estimates_score_high_and_cut_ones_low():
    raised = compute_revision_score(_revisions(1.10, 1.0, 0.95, up=10, down=0))
    cut = compute_revision_score(_revisions(0.90, 1.0, 1.05, up=0, down=10))
    assert raised.weight_coverage == cut.weight_coverage == 1.0
    assert raised.score > 95 and cut.score < 5
    assert raised.explanation["change_30d"]["value_pct"] == pytest.approx(10.0)


def test_a_smaller_expected_loss_is_a_raise():
    """(current / before − 1) alone would call −1.00 → −0.95 a 5% cut."""
    smaller = compute_revision_score(_revisions(-0.95, -1.0))
    assert smaller.explanation["change_30d"]["value_pct"] == pytest.approx(5.0) and smaller.score == pytest.approx(75.0)
    assert compute_revision_score(_revisions(-1.05, -1.0)).score == pytest.approx(25.0)


def test_the_two_years_are_averaged_or_the_one_available_used():
    both = {"trend": {"0y": {"current": 1.02, "30daysAgo": 1.0}, "+1y": {"current": 1.06, "30daysAgo": 1.0}}}
    assert compute_revision_score({"revisions": both}).explanation["change_30d"]["value_pct"] == pytest.approx(4.0)
    near_zero = {"trend": {"0y": {"current": 0.04, "30daysAgo": 0.01}, "+1y": both["trend"]["+1y"]}}
    change = compute_revision_score({"revisions": near_zero}).explanation["change_30d"]
    assert change["value_pct"] == pytest.approx(6.0) and list(change["by_period"]) == ["+1y"]


def test_breadth_of_a_few_revisions_stays_near_neutral():
    one = compute_revision_score(_revisions(None, up=1, down=0, periods=("0y",)))
    many = compute_revision_score(_revisions(None, up=20, down=0, periods=("0y",)))
    assert one.score == pytest.approx(50 + 50 / 3, abs=0.01) and many.score == pytest.approx(50 + 50 * 20 / 22, abs=0.01)
    assert compute_revision_score(_revisions(None, up=4, down=4)).score == 50.0
    assert one.weight_coverage == pytest.approx(0.30)


@pytest.mark.parametrize("metrics", [{}, {"revisions": None}, {"revisions": {}},
                                     _revisions(None, up=0, down=0), _revisions(float("nan"), 1.0)])
def test_no_revision_data(metrics):
    score = compute_revision_score(metrics)
    assert (score.score, score.components_used, score.weight_coverage) == (0.0, 0, 0.0)


# ── Quality ──────────────────────────────────────────────────────────────────

STRONG = {"sector": "Technology", "fcf": 8e9, "operating_margin": 0.30, "roe": 0.30, "net_margin": 0.25,
          "debt_to_equity": 20.0,
          "extra": {"market_cap": 100e9, "total_debt": 5e9, "total_cash": 15e9, "ebitda": 20e9,
                    "operating_cashflow": 9e9, "total_revenue": 40e9, "current_ratio": 2.0}}
WEAK = {"sector": "Technology", "fcf": -3e9, "operating_margin": -0.10, "roe": -0.20, "net_margin": -0.12,
        "debt_to_equity": 300.0,
        "extra": {"market_cap": 100e9, "total_debt": 45e9, "total_cash": 5e9, "ebitda": 10e9,
                  "operating_cashflow": 1e9, "total_revenue": 40e9, "current_ratio": 0.6}}


def test_quality_separates_a_strong_business_from_a_weak_one():
    strong, weak = compute_quality_score(STRONG), compute_quality_score(WEAK)
    assert strong.score == 100.0 and strong.components_used == 4 and strong.weight_coverage == 1.0
    assert weak.score == 0.0 and weak.weight_coverage == 1.0
    assert strong.explanation["balance_sheet"]["net_debt_ebitda"] == -0.5
    assert weak.explanation["fcf_yield"]["value_pct"] == -3.0


def test_the_market_cap_argument_comes_first():
    assert compute_quality_score(STRONG, market_cap=400e9).explanation["fcf_yield"]["value_pct"] == 2.0


def test_a_bank_is_not_judged_on_cash_flow_and_debt():
    bank = {"sector": "Financial Services", "roe": 0.11, "net_margin": 0.20, "fcf": -50e9, "operating_margin": 0.4,
            "extra": {"market_cap": 500e9, "total_debt": 900e9, "total_cash": 1e9, "ebitda": 1e9}}
    score = compute_quality_score(bank)
    assert score.explanation["financial_sector"] is True and score.weight_coverage == 1.0
    assert score.score == pytest.approx(0.55 * 50 + 0.45 * 50)
    assert not {"fcf_yield", "balance_sheet", "cash_conversion"} & set(score.explanation)
    assert compute_quality_score({**bank, "net_margin": None}).weight_coverage == pytest.approx(0.55)


def test_cash_flow_and_market_cap_in_two_currencies_are_not_divided():
    """TSMC: the cash flow in TWD against a market cap in USD would give a yield about 30 times too high."""
    extra = {**STRONG["extra"], "currency": "USD", "financial_currency": "TWD"}
    score = compute_quality_score({**STRONG, "extra": extra})
    assert "fcf_yield" not in score.explanation and score.weight_coverage == pytest.approx(0.70)


@pytest.mark.parametrize("extra, leverage, key, expected", [
    ({"total_debt": 7e9, "total_cash": 0.0, "ebitda": 4e9}, None, "net_debt_ebitda", 50.0),
    ({"total_debt": 7e9, "total_cash": 0.0, "ebitda": -4e9, "current_ratio": 1.6}, 85.0, "current_ratio", 50.0),
    ({}, 125.0, "debt_to_equity_pct", 50.0),  # Yahoo gives percent: 1.25x
    ({}, -40.0, None, None),
])
def test_balance_sheet_falls_back_on_simpler_ratios(extra, leverage, key, expected):
    part = compute_quality_score({"debt_to_equity": leverage, "extra": extra}).explanation.get("balance_sheet")
    if key is None:
        assert part is None
    else:
        assert key in part and part["score"] == pytest.approx(expected)


@pytest.mark.parametrize("fcf, extra, expected", [
    (8.5, {"operating_cashflow": 10.0}, 100.0),
    (0.0, {"operating_cashflow": 10.0}, 20.0),
    (-5.0, {"operating_cashflow": 10.0}, 10.0),
    (-50.0, {"operating_cashflow": 10.0}, 0.0),
    (None, {"operating_cashflow": 20.0, "total_revenue": 100.0}, 50.0),  # cash margin = net margin
    (-5.0, {"operating_cashflow": -10.0, "total_revenue": 100.0}, 0.0),  # −5 / −10 is not a good conversion
])
def test_cash_conversion(fcf, extra, expected):
    part = compute_quality_score({"fcf": fcf, "net_margin": 0.20, "extra": extra}).explanation["cash_conversion"]
    assert part["score"] == pytest.approx(expected)


def test_negative_equity_makes_the_roe_meaningless():
    part = compute_quality_score({"operating_margin": 0.30, "roe": 2.5, "debt_to_equity": -80.0})
    assert part.explanation["profitability"] == {"operating_margin_pct": 30.0, "score": 100.0, "weight": "30%"}


def test_no_quality_data():
    score = compute_quality_score({})
    assert (score.score, score.components_used, score.weight_coverage) == (0.0, 0, 0.0)


# ── Yahoo's tables and the snapshot ──────────────────────────────────────────

class FakeTicker:
    ticker = "XYZ"
    earnings_estimate = pd.DataFrame(
        {"avg": [1.0, 4.0, 5.0], "low": [0.9, 3.5, float("nan")], "high": [1.1, 4.5, 6.0],
         "numberOfAnalysts": [10, 12, 11], "growth": [0.1, 0.2, 0.3], "currency": ["USD"] * 3},
        index=pd.Index(["0q", "0y", "+1y"], name="period"))
    eps_revisions = pd.DataFrame({"upLast30days": [3], "downLast7Days": [1], "downLast30days": [2]},
                                 index=pd.Index(["+5y"], name="period")).rename(index={"+5y": "0y"})

    @property
    def eps_trend(self):
        raise KeyError("earningsTrend")


def test_tables_are_compact_and_one_failure_does_not_lose_the_others():
    data = fx.fetch_revision_tables(FakeTicker())
    assert data["estimates"]["+1y"] == {"avg": 5.0, "high": 6.0, "numberOfAnalysts": 11.0}  # no NaN, no currency
    assert data["revisions"] == {"revisions": {"0y": {"upLast30days": 3.0, "downLast7days": 1.0,
                                                      "downLast30days": 2.0}}}
    json.dumps(data, allow_nan=False)


def test_tables_of_a_symbol_without_analysts(monkeypatch):
    class Empty:
        earnings_estimate = eps_trend = pd.DataFrame()
        eps_revisions = None

    monkeypatch.setattr(fx.yf, "Ticker", lambda symbol: Empty())
    assert fx.fetch_revision_tables("XYZ") == {"estimates": {}, "revisions": {}}


def test_snapshot_keeps_the_tables_and_the_new_fields(monkeypatch, db_session):
    db_session.add(Ticker(symbol="XYZ"))
    db_session.commit()
    monkeypatch.setattr(fp, "fetch_info", lambda s, ttl_seconds=0: {
        "trailingEps": 3.0, "marketCap": 9e9, "totalDebt": 1e9, "currentRatio": 1.5, "financialCurrency": "USD"})
    monkeypatch.setattr(fp, "fetch_revision_tables", lambda symbol: fx.fetch_revision_tables(FakeTicker()))
    fetched = fp.get_ratios_and_financials(db_session, "XYZ")
    db_session.commit()
    stored = fp.get_ratios_and_financials(db_session, "XYZ", allow_fetch=False)
    for data in (fetched, stored):
        assert data["estimates"]["0y"]["avg"] == 4.0 and data["revisions"]["revisions"]["0y"]["upLast30days"] == 3.0
        assert data["extra"] == {"trailing_eps": 3.0, "market_cap": 9e9, "total_debt": 1e9, "current_ratio": 1.5,
                                 "financial_currency": "USD"}
    assert compute_future_score(stored).explanation["earnings_growth"]["basis"] == "consensus_1y"


def test_a_refused_request_keeps_the_last_tables_for_a_week():
    empty = {"estimates": {}, "revisions": {}}
    day = date(2026, 12, 1)
    read = fx.keep_last_tables({"estimates": {"0y": {"avg": 4.0}}, "revisions": {}}, {}, day)
    assert read["tables_at"] == "2026-12-01"
    kept = fx.keep_last_tables(empty, read, day + timedelta(days=4))
    assert kept == read  # still dated by the day they were read, so they do run out
    assert fx.keep_last_tables(empty, kept, day + timedelta(days=8)) == empty
    assert fx.keep_last_tables(empty, {}, day) == empty


def test_the_snapshot_survives_a_refused_request(monkeypatch, db_session):
    db_session.add(Ticker(symbol="XYZ"))
    yesterday = datetime.now(tz=timezone.utc) - timedelta(days=2)
    db_session.add(FundamentalsSnapshot(symbol="XYZ", as_of_date=yesterday.date(), notes_json=json.dumps(
        {"fetched_at": yesterday.isoformat(), "estimates": {"0y": {"avg": 4.0}}, "revisions": {},
         "tables_at": yesterday.date().isoformat()})))
    db_session.commit()
    monkeypatch.setattr(fp, "fetch_info", lambda s, ttl_seconds=0: {"trailingEps": 3.0})
    assert fp.get_ratios_and_financials(db_session, "XYZ")["estimates"] == {"0y": {"avg": 4.0}}
    stored = fp.get_ratios_and_financials(db_session, "XYZ", allow_fetch=False)
    assert stored["estimates"] == {"0y": {"avg": 4.0}} and stored["tables_at"] == yesterday.date().isoformat()


def test_snapshots_from_before_v2_have_empty_tables(db_session):
    db_session.add(Ticker(symbol="XYZ"))
    now = datetime.now(tz=timezone.utc)
    db_session.add(FundamentalsSnapshot(symbol="XYZ", as_of_date=now.date(), earnings_growth=0.2, notes_json=json.dumps(
        {"fetched_at": now.isoformat(), "extra": {"country": "US"}})))
    db_session.commit()
    data = fp.snapshot_to_dict(db_session.execute(select(FundamentalsSnapshot)).scalars().one())
    assert data["estimates"] == data["revisions"] == {} and data["extra"] == {"country": "US"}
    assert compute_future_score(data).explanation["earnings_growth"]["basis"] == "trailing_yoy"
