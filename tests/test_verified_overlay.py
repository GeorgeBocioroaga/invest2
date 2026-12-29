"""The verified data of the last analysis with the newer daily numbers over it (WP-09). Pure functions, no database."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from app.db.models import FundamentalsSnapshot
from app.services.latest_data import PricePoint
from app.services.verified_overlay import overlay

TODAY = datetime.now(tz=timezone.utc).date()
VERIFIED = {"valuation_and_price": {"price_usd": 50.0, "pe_forward": 20.0},
            "profitability_and_health": {"gross_margin_ttm_pct": 74.0},
            "consensus_estimates": {"eps_usd": {"FY27": {"mean": 4.0, "year_ago": 3.0}, "FY28": {"mean": 5.0}}},
            "eps_estimate_revisions": {"FY27": {"current": 4.0, "days_ago_30": 4.0}}}


def _snapshot(as_of: date, year_ago: float = 3.0, currency: str = "USD") -> FundamentalsSnapshot:
    return FundamentalsSnapshot(symbol="MU", as_of_date=as_of, forward_pe=15.0, gross_margin=0.61, notes_json=json.dumps({
        "extra": {"currency": "USD", "financial_currency": currency},
        "estimates": {"0y": {"yearAgoEps": year_ago}},
        "revisions": {"trend": {"0y": {"current": 4.4, "30daysAgo": 4.0}, "+1y": {"current": 6.0, "30daysAgo": 5.0}}}}))


def test_overlay_writes_only_what_is_newer_and_changes_no_input():
    before = json.dumps(VERIFIED)
    new = overlay(VERIFIED, _snapshot(TODAY), PricePoint(55.0, TODAY), TODAY - timedelta(days=5))
    assert new["valuation_and_price"] == {"price_usd": 55.0, "pe_forward": 15.0}
    assert new["profitability_and_health"]["gross_margin_ttm_pct"] == 61.0
    assert new["eps_estimate_revisions"]["FY27"]["current"] == 4.4
    assert json.dumps(VERIFIED) == before
    old_day = TODAY - timedelta(days=9)
    old = overlay(VERIFIED, _snapshot(old_day), PricePoint(55.0, old_day), TODAY - timedelta(days=5))
    assert old["valuation_and_price"] == VERIFIED["valuation_and_price"]
    assert old["eps_estimate_revisions"] == VERIFIED["eps_estimate_revisions"]


def test_overlay_never_mixes_fiscal_years_or_currencies():
    for snapshot in (_snapshot(TODAY, year_ago=4.0), _snapshot(TODAY, currency="TWD")):
        rows = overlay(VERIFIED, snapshot, None, TODAY - timedelta(days=5))["eps_estimate_revisions"]
        assert rows == VERIFIED["eps_estimate_revisions"]


def test_overlay_without_an_analysis_uses_the_daily_numbers():
    alone = overlay(None, _snapshot(TODAY), PricePoint(55.0, TODAY))
    assert alone["valuation_and_price"]["price_usd"] == 55.0 and len(alone["eps_estimate_revisions"]) == 2
    assert overlay(None, None, None)["valuation_and_price"] == {}
    assert "price_usd" not in overlay(None, None, PricePoint(55.0, None))["valuation_and_price"]  # no date, no price


def test_overlay_dates_each_number_it_holds():
    analysed = TODAY - timedelta(days=200)
    new = overlay(VERIFIED, _snapshot(TODAY), PricePoint(55.0, None), analysed)
    assert isinstance(new, dict) and new["valuation_and_price"]["price_usd"] == 50.0
    assert new.metric_dates["price_usd"] == analysed
    assert new.metric_dates["pe_forward"] == new.metric_dates["gross_margin_ttm_pct"] == TODAY
    assert "current_ratio" not in new.metric_dates and new.period_dates == {"FY27": TODAY}
    kept = overlay(VERIFIED, _snapshot(TODAY, currency="TWD"), None, analysed)
    assert kept.period_dates == {"FY27": analysed}
    assert overlay(VERIFIED, None, None).metric_dates == {}  # no analysis day: nothing is dated
