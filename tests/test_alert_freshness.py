"""A threshold is judged on the day its own number is from (WP-09.1, QA-3.1): a fresh snapshot or price makes fresh only
what it really brought. S0–S5 are the cases of the Cycle 3 QA report. No database, no network."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from app.db.models import FundamentalsSnapshot, InvestmentThesis
from app.services import alert_detectors as det
from app.services.alert_types import SymbolContext
from app.services.latest_data import PricePoint
from app.services.verified_overlay import overlay
from app.web.thesis_views import _rules_view

TODAY = date(2026, 12, 28)
OLD = TODAY - timedelta(days=200)

MARGIN = {"profitability_and_health": {"gross_margin_ttm_pct": 60.0}}
ESTIMATES = {"consensus_estimates": {"eps_usd": {"FY26": {"mean": 10.0, "year_ago": 8.0}}},
             "eps_estimate_revisions": {"FY26": {"current": 10.0, "days_ago_30": 11.0}}}
MARGIN_RULE = ("gross_margin_ttm_pct", "<", 65)
REVISION_RULE = ("eps_rev_30d_pct", "<", -5)
MARGIN_TEXT = ("Gross margin", "below 65%")
REVISION_TEXT = ("EPS FY26 revisions", "negative revisions")


def _snapshot(as_of: date = TODAY, *, gross_margin: float | None = None, trend: bool = False, currency: str = "USD",
              year_ago: float = 8.0, tables_at: date | None = None) -> FundamentalsSnapshot:
    notes = {"extra": {"currency": "USD", "financial_currency": currency}, "estimates": {"0y": {"yearAgoEps": year_ago}}}
    if tables_at:
        notes["tables_at"] = tables_at.isoformat()
    if trend:
        notes["revisions"] = {"trend": {"0y": {"current": 9.0, "30daysAgo": 11.0}}}
    return FundamentalsSnapshot(symbol="MU", as_of_date=as_of, gross_margin=gross_margin, notes_json=json.dumps(notes))


def _context(verified: dict, snapshot=None, price=None, analysed_on: date | None = OLD, **more) -> SymbolContext:
    return SymbolContext(symbol="MU", today=TODAY, snapshot=snapshot, price=price, analysed_on=analysed_on,
                         verified=overlay(verified, snapshot, price, analysed_on), **more)


def _own(rule: tuple, verified: dict, **data) -> SymbolContext:
    metric, operator, value = rule[:3]
    saved = {"metric_key": metric, "operator": operator, "value": value, **({"period": rule[3]} if rule[3:] else {})}
    return _context(verified, thesis=InvestmentThesis(symbol="MU", status="holding",
                                                      custom_rules_json=json.dumps([saved])), **data)


def _reported(item: dict, verified: dict, **data) -> list:
    return det.watch_rules(_context(verified, report={"watch": [item]}, report_id=1, **data))


def _predicate(rule: tuple) -> dict:
    return {"indicator": rule[0], "threshold": f"{rule[1]} {rule[2]}",
            "predicate": {"metric_key": rule[0], "operator": rule[1], "value": rule[2]}}


def _text(item: tuple) -> dict:
    return {"indicator": item[0], "threshold": item[1]}


STALE = {
    "S0 nothing newer": (MARGIN_RULE, MARGIN_TEXT, MARGIN, {}),
    "S1 snapshot without a margin": (MARGIN_RULE, MARGIN_TEXT, MARGIN, {"snapshot": _snapshot()}),
    "S2 the fiscal year changed": (REVISION_RULE, REVISION_TEXT, ESTIMATES,
                                   {"snapshot": _snapshot(trend=True, year_ago=10.0)}),
    "S3 another currency": (REVISION_RULE, REVISION_TEXT, ESTIMATES,
                            {"snapshot": _snapshot(trend=True, currency="TWD")}),
    "S4 no estimate trend": (REVISION_RULE, REVISION_TEXT, ESTIMATES, {"snapshot": _snapshot()}),
}


@pytest.mark.parametrize("case", STALE)
def test_an_old_number_raises_nothing_however_fresh_the_snapshot(case):
    rule, text, verified, data = STALE[case]
    assert det.watch_rules(_own(rule, verified, **data)) == []
    assert _reported(_predicate(rule), verified, **data) == []
    assert _reported(_text(text), verified, **data) == []
    [shown] = _rules_view(_own(rule, verified, **data))
    assert (shown["status"], shown["status_label"]) == ("stale", "stale data")


def test_a_price_without_a_date_is_not_a_price_to_check():  # S5
    rule, data = ("price_usd", "<", 60), {"price": PricePoint(55.0, None), "analysed_on": TODAY}
    assert det.watch_rules(_own(rule, {}, **data)) == [] and _reported(_predicate(rule), {}, **data) == []
    [shown] = _rules_view(_own(rule, {}, **data))
    assert shown["status"] == "unknown" and shown["value"] is None


FRESH = {
    "margin from the snapshot": (MARGIN_RULE, MARGIN_TEXT, MARGIN, {"snapshot": _snapshot(gross_margin=0.60)}),
    "revisions from the snapshot": (REVISION_RULE, REVISION_TEXT, ESTIMATES, {"snapshot": _snapshot(trend=True)}),
    "margin from the analysis": (MARGIN_RULE, MARGIN_TEXT, MARGIN, {"analysed_on": TODAY - timedelta(days=100)}),
}


@pytest.mark.parametrize("case", FRESH)
def test_a_number_that_was_brought_still_raises_the_alert(case):
    rule, text, verified, data = FRESH[case]
    assert len(det.watch_rules(_own(rule, verified, **data))) == 1
    assert len(_reported(_predicate(rule), verified, **data)) == 1
    assert len(_reported(_text(text), verified, **data)) == 1
    assert _rules_view(_own(rule, verified, **data))[0]["status"] == "met"


def test_a_dated_price_and_the_limit_of_14_days():
    rule = ("price_usd", "<", 60)

    def found(days: int) -> int:
        day = TODAY - timedelta(days=days)
        return len(det.watch_rules(_own(rule, {}, price=PricePoint(55.0, day), analysed_on=None)))

    assert found(14) == 1 and found(15) == 0
    refreshed = {"snapshot": _snapshot(TODAY - timedelta(days=14), trend=True)}
    assert len(det.watch_rules(_own(REVISION_RULE, ESTIMATES, **refreshed))) == 1
    refreshed = {"snapshot": _snapshot(TODAY - timedelta(days=15), trend=True)}
    assert det.watch_rules(_own(REVISION_RULE, ESTIMATES, **refreshed)) == []


def test_estimate_tables_carried_over_keep_the_day_they_were_read():
    def carried(days: int) -> list:  # today's request brought no tables: the snapshot repeats those read `days` ago
        snapshot = _snapshot(trend=True, tables_at=TODAY - timedelta(days=days))
        return det.watch_rules(_own(REVISION_RULE, ESTIMATES, snapshot=snapshot))

    assert len(carried(14)) == 1 and carried(15) == []
    flat = {**ESTIMATES, "eps_estimate_revisions": {"FY26": {"current": 10.0, "days_ago_30": 10.0}}}
    older = _snapshot(trend=True, tables_at=TODAY - timedelta(days=6))  # read before the analysis of yesterday
    ctx = _own(REVISION_RULE, flat, snapshot=older, analysed_on=TODAY - timedelta(days=1))
    assert det.watch_rules(ctx) == [] and ctx.verified["eps_estimate_revisions"] == flat["eps_estimate_revisions"]


def test_a_multiple_the_snapshot_did_not_bring_is_as_old_as_the_analysis():
    verified = {"valuation_and_price": {"pe_forward": 20.0}}
    data = {"snapshot": _snapshot(), "analysed_on": TODAY - timedelta(days=15)}
    assert det.watch_rules(_own(("pe_forward", "<", 30), verified, **data)) == []


def test_a_number_only_the_analysis_has_is_dated_by_it():
    debt = {"profitability_and_health": {"cash_usd": 1e9, "total_debt_usd": 2e9}}
    item = {"indicator": "Net debt", "threshold": "above 0.5 bn", "predicate": {"metric_key": "custom_qualitative"}}
    assert len(_reported(item, debt, analysed_on=TODAY)) == 1 and _reported(item, debt, analysed_on=OLD) == []
    quarters = {"quarterly_history": [{"quarter": "Q2 FY26", "gross_margin_gaap_pct": 60.0}, {"quarter": "Q3 FY26"}]}
    named = ("gross_margin_quarter", "<", 65, "Q2 FY26")  # the latest quarter has no margin, the named one does
    assert len(det.watch_rules(_own(named, quarters, analysed_on=TODAY))) == 1


def test_a_context_built_without_the_overlay_never_borrows_the_snapshot_date():
    ctx = SymbolContext(symbol="MU", today=TODAY, verified=MARGIN, analysed_on=OLD, snapshot=_snapshot())
    assert not ctx.is_current("gross_margin_ttm_pct")
    assert not SymbolContext(symbol="MU", today=TODAY, verified={}, analysed_on=TODAY).is_current("price_usd")


def test_a_fiscal_year_the_snapshot_did_not_bring_stays_old():  # QA-3.23a
    verified = {"consensus_estimates": {"eps_usd": {"FY27": {"mean": 10.0, "year_ago": 8.0}, "FY28": {"mean": 12.0}}},
                "eps_estimate_revisions": {"FY27": {"current": 10.0, "days_ago_30": 11.0},
                                           "FY28": {"current": 12.0, "days_ago_30": 14.0}}}
    data = {"snapshot": _snapshot(trend=True)}  # this year (0y) only, no +1y
    for year, alerts, status in (("FY27", 1, "met"), ("FY28", 0, "stale")):
        ctx = _own((*REVISION_RULE, year), verified, **data)
        assert len(det.watch_rules(ctx)) == alerts and _rules_view(ctx)[0]["status"] == status
        assert len(_reported(_text((f"EPS {year} revisions", "negative revisions")), verified, **data)) == alerts


def test_a_condition_not_met_on_an_old_number_is_stale_too():  # QA-3.23b
    rule = ("gross_margin_ttm_pct", "<", 50)
    [old] = _rules_view(_own(rule, MARGIN))
    assert (old["status"], old["status_label"]) == ("stale", "stale data")
    assert _rules_view(_own(rule, MARGIN, analysed_on=TODAY))[0]["status"] == "not_met"


@pytest.mark.parametrize("days, current", [(14, True), (15, False), (100, False)])
def test_the_sales_of_90_days_are_current_for_14_days(days, current):  # QA-3.18
    sold = {"insiders": {"last_90_days": {"discretionary_sell_value_usd": 8e6}}}
    rule = ("insider_discretionary_sell_90d_usd", ">", 5e6)
    ctx = _own(rule, sold, analysed_on=TODAY - timedelta(days=days))
    assert ctx.is_current(rule[0]) is current and len(det.watch_rules(ctx)) == int(current)
    assert _rules_view(ctx)[0]["status"] == ("met" if current else "stale")
