"""The alert engine (WP-09): each detector on fixed facts, and one alert per event however often the job runs. No AI, no
network. The page is in test_alert_center.py."""

from __future__ import annotations

import inspect
import json
import re
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.core.config import Settings
from app.core.i18n import catalog, gettext
from app.db.models import (
    CompanyAnalysis,
    EarningsEvent,
    FundamentalsSnapshot,
    InvestmentThesis,
    MarketAlert,
    ScoreSnapshot,
    ThesisJournalEntry,
    Ticker,
    WatchlistItem,
)
from app.services import alert_detectors as det
from app.services import alerts, insider_scoring, sec_cache, sec_client
from app.services.alert_types import AlertDraft, SymbolContext
from app.services.latest_data import PricePoint
from app.services.verified_overlay import overlay
from app.tasks import jobs, scheduler

TODAY = date(2026, 12, 28)
NOW = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
OFFLINE = Settings(_env_file=None, SEC_CONTACT_EMAIL="")
ONLINE = Settings(_env_file=None, SEC_CONTACT_EMAIL="me@example.com")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("a request to the SEC")

    monkeypatch.setattr(sec_client, "shared_http", lambda *a: None)  # a client without a connection
    monkeypatch.setattr(sec_client.SecClient, "_get", refuse)
    monkeypatch.setattr(sec_client, "_ticker_map", None)
    insider_scoring._ticker_map.cache_clear()


def _days(count: int) -> date:
    return TODAY - timedelta(days=count)


def _keys(drafts: list[AlertDraft]) -> list[str]:
    return [draft.event_key for draft in drafts]


def _title(draft: AlertDraft) -> str:
    return gettext(draft.text, "en", **draft.params)


# ── SEC filings ──────────────────────────────────────────────────────────────

def _submissions(*rows: tuple[str, date, str]) -> dict:
    return {"filings": {"recent": {
        "form": [r[0] for r in rows], "filingDate": [r[1].isoformat() for r in rows], "items": [r[2] for r in rows],
        "accessionNumber": [f"0000000007-26-{i:06d}" for i in range(len(rows))]}}}


def test_filings_of_the_last_14_days_by_importance():
    drafts = det.sec_filings("MU", 7, _submissions(
        ("10-Q", _days(0), ""), ("8-K", _days(3), "2.02,9.01"), ("8-K", _days(14), "5.02"), ("8-K", _days(4), "1.01"),
        ("8-K", _days(5), "8.01, 9.01"), ("8-K", _days(5), ""), ("4", _days(1), ""), ("10-Q/A", _days(1), ""),
        ("10-K", _days(15), "")), TODAY)
    assert [d.severity for d in drafts] == ["high", "high", "high", "high", "info", "info"]
    assert _title(drafts[0]) == "10-Q filed on 2026-12-28: quarterly report"
    assert _title(drafts[4]) == "8-K filed on 2026-12-23: items 8.01, 9.01"
    assert drafts[0].event_key == "sec:MU:0000000007-26-000000"
    assert drafts[0].url == "https://www.sec.gov/Archives/edgar/data/7/000000000726000000/0000000007-26-000000-index.htm"


def test_a_filing_index_without_items_or_filings():
    index = _submissions(("20-F", _days(1), ""))
    del index["filings"]["recent"]["items"]
    assert len(det.sec_filings("TSM", 7, index, TODAY)) == 1
    assert det.sec_filings("TSM", 7, {}, TODAY) == []


# ── Insiders ─────────────────────────────────────────────────────────────────

def _row(kind: str, value: float, days_ago: int, who: str = "Doe Jane", **more) -> dict:
    return {"kind": kind, "value": value, "date": _days(days_ago).isoformat(), "insider": who, "executive": False,
            "planned": None, "pct_of_holding": None, "url": "https://www.sec.gov/x", **more}


def _view(rows: list[dict], cluster: dict | None = None, **recent) -> dict:
    return {"summary": {"cluster": cluster, "recent": {"buys": 0, "discretionary_sell_value": 0.0, **recent}},
            "transactions": rows}


def test_a_cluster_of_three_buyers_in_the_last_30_days():
    rows = [_row("buy", 50_000, d, who) for d, who in ((20, "A"), (12, "B"), (5, "C"))]
    cluster = {"insiders": ["A", "B", "C"], "value": 150_000.0, "end": _days(5).isoformat()}
    [draft] = det.insider_events("MU", _view(rows, cluster, buys=3), TODAY)
    assert (draft.event_key, draft.severity) == ("insider:cluster:MU:2026-12-23", "high")
    assert "3 insiders bought $150,000" in _title(draft)
    assert det.insider_events("MU", _view(rows, {**cluster, "end": _days(31).isoformat()}, buys=3), TODAY) == []


def test_an_executive_purchase_from_100k():
    rows = [_row("buy", 60_000, 9, executive=True), _row("buy", 40_000, 3, executive=True)]
    [draft] = det.insider_events("MU", _view(rows, buys=2), TODAY)
    assert (draft.event_key, draft.severity) == ("insider:exec:MU:2026-12-25", "high")
    assert det.insider_events("MU", _view(rows[:1], buys=1), TODAY) == []
    assert det.insider_events("MU", _view([_row("buy", 9e5, 31, executive=True)], buys=1), TODAY) == []
    assert det.insider_events("MU", _view([_row("buy", 9e5, 3)], buys=1), TODAY) == []  # a director


def test_large_sales_outside_a_plan():
    big = [_row("sell", 6e6, 40, planned=False), _row("sell", 1e6, 3, planned=False, pct_of_holding=35.0)]
    total, one = det.insider_events("MU", _view(big, discretionary_sell_value=7e6), TODAY)
    assert (total.event_key, total.severity) == (f"insider:sales:MU:{_days(3)}", "medium")
    assert (one.event_key, one.severity) == ("insider:sale:MU:2026-12-25:Doe Jane", "medium")
    assert "35% of their holding" in _title(one)
    assert total.params["latest_date"] == str(_days(3))
    small = _view([*big[:1], _row("sell", 1_000, 1, planned=False)], discretionary_sell_value=6_001_000)
    assert det.insider_events("MU", small, TODAY, covered_sales_until=str(_days(40))) == []  # not another event
    other = _row("sell", 1e6, 2, "Roe Rick", planned=False, pct_of_holding=80.0)  # another person selling is one
    assert len(det.insider_events("MU", _view([*big, other], discretionary_sell_value=8e6), TODAY)) == 3
    assert det.insider_events("MU", _view(big, discretionary_sell_value=7e6, buys=1), TODAY) == []
    planned = [{**row, "planned": True} for row in big]
    assert det.insider_events("MU", _view(planned), TODAY) == []
    old = [_row("sell", 1e6, 31, planned=False, pct_of_holding=35.0)]
    assert det.insider_events("MU", _view(old, discretionary_sell_value=1e6), TODAY) == []
    assert det.insider_events("MU", None, TODAY) == []


def test_the_total_of_the_sales_is_named_by_its_newest_filing():
    late = [_row("sell", 6e6, 5, planned=False, filed=str(_days(4))),
            _row("sell", 2e6, 9, planned=False, filed=str(_days(1))), _row("sell", 1e6, 3, planned=False, filed=None)]

    def total(rows: list[dict], covered: str | None = None) -> list[AlertDraft]:
        return det.insider_events("MU", _view(rows, discretionary_sell_value=9e6), TODAY, covered_sales_until=covered)

    [draft] = total(late)
    assert draft.event_key == f"insider:sales:MU:{_days(1)}" and draft.params["latest_date"] == str(_days(1))
    assert len(total(late, str(_days(2)))) == 1 and total(late, str(_days(1))) == []  # by the day it was filed
    assert total(late[:1] + late[2:])[0].event_key == f"insider:sales:MU:{_days(3)}"  # not filed: the day of the sale
    left = [{**late[0], "date": str(_days(91)), "filed": str(_days(0))}, late[2]]  # the window is on the day of the sale
    assert total(left)[0].params["latest_date"] == str(_days(3))


def test_the_limits_of_the_insider_alerts():
    def bought(value: float) -> list[AlertDraft]:
        return det.insider_events("MU", _view([_row("buy", value, 3, executive=True)], buys=1), TODAY)

    def sold(value: float, **row) -> list[AlertDraft]:
        rows = [_row("sell", value, 40, **{"planned": False, **row})]
        return det.insider_events("MU", _view(rows, discretionary_sell_value=value), TODAY)

    def one(pct: float) -> list[AlertDraft]:
        rows = [_row("sell", 1e6, 3, planned=False, pct_of_holding=pct)]
        return det.insider_events("MU", _view(rows, discretionary_sell_value=1e6), TODAY)

    assert bought(99_999) == [] and len(bought(100_000)) == 1
    assert sold(5_000_000) == [] and len(sold(5_000_001)) == 1
    assert one(20.0) == [] and len(one(20.1)) == 1
    unknown = [_row("sell", 6e6, 3, planned=None, pct_of_holding=35.0)]  # not known to be outside a plan
    assert det.insider_events("MU", _view(unknown, discretionary_sell_value=6e6), TODAY) == []


# ── Insiders: only the shares of the company itself (QA-3.47) ────────────────

def _form(code: str, value: float, cik: int | None, ticker: str | None, who: str = "Doe Jane", days_ago: int = 2,
          title: str | None = None) -> dict:
    """A parsed Form 4 with one trade at $10 a share."""
    return {"owners": [{"name": who, "officer": title is not None, "title": title}], "issuer_cik": cik,
            "issuer_symbol": ticker, "plan_box": False, "has_plan_notes": False, "holdings": [],
            "transactions": [{"date": _days(days_ago).isoformat(), "code": code, "shares": value / 10, "price": 10.0,
                              "disposed": code == "S", "after": 1e9, "ownership": "D", "nature": "", "plan_note": False}]}


def _from_disk(symbol: str, *forms: dict) -> list[str]:
    """The events found in these forms of the filing index of CIK 7, read from the disk as the daily run does."""
    cache = sec_cache.default_cache()
    numbers = [f"0000000007-26-{i:06d}" for i in range(len(forms))]
    cache.write("company_tickers", "company_tickers", {"0": {"ticker": symbol, "cik_str": 7}})
    cache.write("submissions", "CIK0000000007", {"filings": {"recent": {
        "form": ["4"] * len(forms), "accessionNumber": numbers, "primaryDocument": ["f.xml"] * len(forms),
        "filingDate": [_days(1).isoformat()] * len(forms)}}})
    for number, form in zip(numbers, forms):
        cache.write("form4", number, form)
    insider_scoring._ticker_map.cache_clear()
    return _keys(det.insider_events(symbol, insider_scoring.cached_insider_view(symbol, NOW), TODAY))


def test_the_company_selling_another_company_is_not_an_insider_sale():
    own, other = _form("S", 9e6, 7, "GOOGL"), _form("S", 9e7, 999, "OTHER", who="Alphabet Inc.")
    sales = [f"insider:sales:GOOGL:{_days(1)}"]
    assert _from_disk("GOOGL", other) == []
    assert _from_disk("GOOGL", own, other) == sales
    assert _from_disk("GOOGL", {**own, "issuer_symbol": "GOOG"}) == sales  # another class of the same company


def test_a_purchase_in_another_company_neither_alerts_nor_hides_the_sales():
    buys = [_form("P", 2e6, 999, "OTHER", who=who, title="Chief Executive Officer") for who in ("A", "B", "C")]
    assert _from_disk("MU", *buys) == []
    assert _from_disk("MU", _form("S", 9e6, 7, "MU"), *buys) == [f"insider:sales:MU:{_days(1)}"]


def _unverified(symbol: str, *forms: dict) -> list[str]:
    """Rows read without the CIK of the company: only the ticker of the form can tell."""
    rows = [row for form in forms for row in insider_scoring.filing_rows(form, {"filed": _days(1).isoformat()})]
    view = insider_scoring.build_insider_view({"transactions": rows, "filings": len(forms)}, [], NOW)
    return _keys(det.insider_events(symbol, {**view, "transactions": rows}, TODAY))


def test_without_a_cik_the_ticker_of_the_form_decides():
    sales = [f"insider:sales:MU:{_days(1)}"]
    assert _unverified("MU", _form("S", 9e7, 999, "OTHER")) == []
    assert _unverified("MU", _form("S", 9e6, 7, "MU"), _form("P", 9e6, 999, "OTHER")) == sales
    assert _unverified("MU", _form("S", 4e6, 7, "MU"), _form("S", 9e6, 999, "OTHER")) == []  # the total is made again
    assert _unverified("MU", _form("S", 9e6, None, None)) == sales  # no issuer in the form: as before
    assert _unverified("BRK-B", _form("S", 9e6, 8, "BRK.B")) == [f"insider:sales:BRK-B:{_days(1)}"]


# ── Thresholds ───────────────────────────────────────────────────────────────

VERIFIED = {"valuation_and_price": {"price_usd": 100.0}, "profitability_and_health": {"gross_margin_ttm_pct": 65.0},
            "quarterly_history": [{"quarter": "Q3 FY26", "eps_actual_usd": 1.0, "gross_margin_gaap_pct": 60.0}]}


def _ctx(**values) -> SymbolContext:
    return SymbolContext(**{"symbol": "MU", "today": TODAY, "verified": VERIFIED, "analysed_on": TODAY, **values})


def _thesis(**values) -> InvestmentThesis:
    return InvestmentThesis(**{"symbol": "MU", "status": "holding", **values})


def _watch(metric: str, operator: str, value: float, period: str | None = None) -> dict:
    return {"indicator": metric, "threshold": f"{operator} {value}", "predicate": {
        "metric_key": metric, "operator": operator, "value": value, "period": period}}


def test_a_threshold_of_the_report_is_announced_once_per_report():
    report = {"watch": [_watch("gross_margin_ttm_pct", "<", 70), _watch("gross_margin_ttm_pct", "<", 50),
                        _watch("gross_margin_quarter", "<", 70, "Q3 FY26"), "damaged"]}
    first, second = det.watch_rules(_ctx(report=report, report_id=4))
    assert (first.category, first.severity) == ("watch_rule", "high") and first.event_key.endswith(":a4")
    assert second.event_key.endswith(":Q3FY26")
    assert _title(first) == "Report threshold reached: gross_margin_ttm_pct < 70.0% (now 65.0%)"
    again = det.watch_rules(_ctx(report=report, report_id=5))
    assert again[0].event_key != first.event_key and again[1].event_key == second.event_key


def test_the_rules_of_an_open_thesis():
    rules = json.dumps([{"metric_key": "price_usd", "operator": "<=", "value": 100}])
    [draft] = det.watch_rules(_ctx(thesis=_thesis(custom_rules_json=rules)))
    assert draft.event_key.endswith(":2026-12") and _title(draft).startswith("Your rule is met: Share price")
    assert det.watch_rules(_ctx(thesis=_thesis(custom_rules_json=rules, status="passed"))) == []


def test_an_old_number_meets_no_rule():
    def met(metric: str, **values) -> bool:
        rules = json.dumps([{"metric_key": metric, "operator": "<=", "value": 100}])
        verified = overlay(VERIFIED, values.get("snapshot"), values.get("price"), values.get("analysed_on", TODAY))
        return bool(det.watch_rules(_ctx(thesis=_thesis(custom_rules_json=rules), verified=verified, **values)))

    old = PricePoint(100.0, _days(15))
    assert met("price_usd", analysed_on=None, price=PricePoint(100.0, _days(14)))
    assert not met("price_usd", analysed_on=_days(15), price=old) and not met("price_usd", analysed_on=None)
    assert not met("price_usd", analysed_on=None, price=PricePoint(100.0, None))  # a price without a date
    assert met("gross_margin_ttm_pct", analysed_on=_days(100))  # a margin holds until the next report
    assert not met("gross_margin_ttm_pct", analysed_on=_days(101))
    empty = FundamentalsSnapshot(symbol="MU", as_of_date=TODAY)  # a snapshot that brought no margin refreshes none
    assert not met("gross_margin_ttm_pct", analysed_on=None, snapshot=empty)
    brought = FundamentalsSnapshot(symbol="MU", as_of_date=TODAY, gross_margin=0.65)
    assert met("gross_margin_ttm_pct", analysed_on=None, snapshot=brought)


# ── Earnings, targets, revisions, hype ───────────────────────────────────────

def test_earnings_ahead_and_reported():
    def found(days: int, reported: float | None = None, estimate: float | None = 2.0) -> list[AlertDraft]:
        event = EarningsEvent(symbol="MU", earnings_date=TODAY + timedelta(days=days), eps_reported=reported,
                              eps_estimate=estimate)
        return det.earnings_events(_ctx(earnings=(event,)))

    assert _keys(found(0)) == ["earnings:upcoming:MU:2026-12-28"] and found(5)[0].severity == "info"
    assert found(6) == [] and found(-1) == []
    assert _keys(found(-7, 2.5)) == ["earnings:reported:MU:2026-12-21"] and found(-8, 2.5) == []
    assert "+25.0%" in _title(found(0, 2.5)[0]) and found(0, 2.5)[0].severity == "high"
    assert "+50.0%" in _title(found(0, -1.0, -2.0)[0])  # a smaller loss is a beat
    assert _title(found(0, 1.0, None)[0]).endswith("EPS 1.00") and _title(found(0, 1.0, 0.0)[0]).endswith("EPS 1.00")


def test_price_targets_of_an_open_thesis():
    def found(price: float, as_of: date | None = TODAY, **values) -> list[str]:
        thesis = _thesis(target_entry_price=80.0, target_exit_price=120.0, **values)
        return _keys(det.valuation_events(_ctx(thesis=thesis, price=PricePoint(price, as_of))))

    assert found(80.0) == ["val:entry:MU:80.00:2026_12"] and found(120.0) == ["val:exit:MU:120.00:2026_12"]
    assert found(100.0) == [] and found(70.0, _days(15)) == [] and found(70.0, status="exited") == []
    assert found(70.0, None) == []
    assert det.valuation_events(_ctx(thesis=_thesis(target_entry_price=80.0))) == []


def test_eps_revisions_of_five_percent():
    def found(change: float, days_ago: int = 0) -> list[AlertDraft]:
        trend = {"current": 10 * (1 + change / 100), "30daysAgo": 10.0}
        snapshot = FundamentalsSnapshot(symbol="MU", as_of_date=_days(days_ago), notes_json=json.dumps(
            {"revisions": {"trend": {"0y": trend, "+1y": trend}}}))
        return det.revision_events(_ctx(snapshot=snapshot))

    assert _keys(found(6)) == ["rev30d:MU:up:2026-12"] and _keys(found(-6)) == ["rev30d:MU:down:2026-12"]
    assert found(6)[0].severity == "medium" and "6.0%" in _title(found(-6)[0])
    assert found(4) == [] and found(6, 15) == [] and det.revision_events(_ctx()) == []


@pytest.mark.parametrize("read_on, saved_on, today, keys", [
    ("2027-01-01", "2027-01-08", "2027-01-22", []),  # tables of 21 days ago in a newer snapshot
    ("2027-01-08", "2027-01-15", "2027-01-22", ["rev30d:MU:up:2027-01"]),
    ("2027-01-28", "2027-02-02", "2027-02-02", ["rev30d:MU:up:2027-01"]),  # still the January tables
    (None, "2027-02-02", "2027-02-02", ["rev30d:MU:up:2027-02"])])
def test_eps_revisions_have_the_day_their_tables_were_read(read_on, saved_on, today, keys):
    trend = {"current": 12.0, "30daysAgo": 10.0}
    tables = {"revisions": {"trend": {"0y": trend, "+1y": trend}}, **({"tables_at": read_on} if read_on else {})}
    snapshot = FundamentalsSnapshot(symbol="MU", as_of_date=date.fromisoformat(saved_on), notes_json=json.dumps(tables))
    assert _keys(det.revision_events(_ctx(snapshot=snapshot, today=date.fromisoformat(today)))) == keys


def test_hype_only_with_the_flag_of_a_recent_score():
    def found(explanation: str, days_ago: int = 0) -> list[str]:
        score = ScoreSnapshot(symbol="MU", as_of_ts=NOW - timedelta(days=days_ago), explanation_json=explanation)
        return _keys(det.hype_events(_ctx(score=score)))

    flagged = json.dumps({"hype_risk": {"flag": True, "mentions_24h": 900}})
    assert found(flagged) == ["hype:MU:2026-12-28"] and found(flagged, 15) == []
    for other in ('{"hype_risk": {"flag": false}}', "{}", "[]", "null", "{", '{"hype_risk": {"flag": null}}'):
        assert found(other) == []


def test_every_alert_text_has_a_romanian_translation_with_the_same_fields():
    source = inspect.getsource(det)
    drafted = re.findall(r'"((?:[^"\\]|\\.)*%\(\w+\)s(?:[^"\\]|\\.)*)"', source)
    assert len(drafted) >= 20
    ro = catalog("ro")
    for text in drafted:
        assert text in ro, text
        assert sorted(re.findall(r"%\(\w+\)s", text)) == sorted(re.findall(r"%\(\w+\)s", ro[text])), text


# ── The run ──────────────────────────────────────────────────────────────────

@pytest.fixture()
def db(db_session):
    db_session.add_all([Ticker(symbol=s, is_valid=True) for s in ("MU", "AMD", "OLD", "PASS")])
    db_session.flush()
    db_session.add_all([
        WatchlistItem(symbol="AMD", active=True),
        InvestmentThesis(symbol="MU", status="holding", target_entry_price=80.0, updated_at=NOW),
        InvestmentThesis(symbol="PASS", status="passed", updated_at=NOW),
        FundamentalsSnapshot(symbol="MU", as_of_date=TODAY, current_price=75.0),
        CompanyAnalysis(symbol="NVDA", status="ok", created_at=NOW - timedelta(days=89), payload_json="{}"),
        CompanyAnalysis(symbol="OLD", status="ok", created_at=NOW - timedelta(days=91), payload_json="{}")])
    db_session.commit()
    return db_session


def _cache_index(symbol: str, submissions: dict, cik: int = 7) -> None:
    cache = sec_cache.default_cache()
    cache.write("company_tickers", "company_tickers", {"0": {"ticker": symbol, "cik_str": cik}})
    cache.write("submissions", f"CIK{cik:010d}", submissions)
    insider_scoring._ticker_map.cache_clear()


def _count(db) -> int:
    return db.scalar(select(func.count()).select_from(MarketAlert))


def test_followed_companies(db):
    assert alerts.tracked_symbols(db, NOW) == ["AMD", "MU", "NVDA"]


def test_the_same_events_give_no_second_alert(db):
    _cache_index("MU", _submissions(("10-Q", _days(1), "")))
    first = alerts.run_alerts(db, OFFLINE, now=NOW)
    assert first == {"symbols": 3, "events": 2, "created": 2, "by_category": {"sec_filing": 1, "valuation": 1},
                     "failed_checks": 0}
    second = alerts.run_alerts(db, OFFLINE, now=NOW + timedelta(hours=1))
    assert (second["events"], second["created"], _count(db)) == (2, 0, 2)
    for row in db.execute(select(MarketAlert)).scalars():
        alerts.dismiss(db, row.id)
    db.commit()
    assert alerts.run_alerts(db, OFFLINE, now=NOW)["created"] == 0  # a dismissed alert does not come back


def test_one_run_finds_every_kind_of_event(db, monkeypatch):
    """From the stored rows to the saved alerts: the wiring of each detector."""
    trend = {"current": 11.0, "30daysAgo": 10.0}
    db.scalar(select(FundamentalsSnapshot)).notes_json = json.dumps({"revisions": {"trend": {"0y": trend, "+1y": trend}}})
    db.get(InvestmentThesis, "MU").custom_rules_json = json.dumps([{"metric_key": "price_usd", "operator": "<", "value": 90}])
    report = {"watch": [_watch("gross_margin_ttm_pct", "<", 70)]}
    db.add_all([
        CompanyAnalysis(symbol="MU", status="ok", created_at=NOW - timedelta(days=5), payload_json=json.dumps(
            {"payload_version": 3, "symbol": "MU", "verified_data": VERIFIED, "report": report})),
        EarningsEvent(symbol="MU", earnings_date=TODAY + timedelta(days=5)),
        EarningsEvent(symbol="MU", earnings_date=TODAY - timedelta(days=7), eps_reported=2.0, eps_estimate=1.0),
        EarningsEvent(symbol="MU", earnings_date=TODAY + timedelta(days=6)),
        ScoreSnapshot(symbol="MU", as_of_ts=NOW, total_score=50, explanation_json='{"hype_risk": {"flag": true}}')])
    db.commit()
    _cache_index("MU", _submissions(("8-K", _days(1), "2.02")))
    buy = _view([_row("buy", 2e5, 3, executive=True)], buys=1)
    monkeypatch.setattr(insider_scoring, "cached_insider_view", lambda symbol, now=None: buy if symbol == "MU" else None)
    result = alerts.run_alerts(db, OFFLINE, now=NOW)
    assert result["by_category"] == {"sec_filing": 1, "insider": 1, "watch_rule": 2, "earnings": 2, "valuation": 1,
                                     "revision": 1, "hype": 1}
    assert result["failed_checks"] == 0 and alerts.run_alerts(db, OFFLINE, now=NOW)["created"] == 0


def test_the_daily_jobs_bring_data_for_every_followed_company(db, monkeypatch):
    seen: dict[str, list[str]] = {"fundamentals": [], "earnings": []}
    db.add(ThesisJournalEntry(symbol="PASS", created_at=NOW, entry_type="post_mortem", body="x"))
    db.commit()
    monkeypatch.setattr(alerts, "_now", lambda: NOW)
    monkeypatch.setattr(jobs, "verify_ticker", lambda db, symbol: (symbol != "AMD", {}))
    monkeypatch.setattr(jobs, "revalidate_tickers", lambda db, only_suspicious: {})
    monkeypatch.setattr(jobs, "candidate_symbols", lambda *a: ["OLD"])
    monkeypatch.setattr(jobs, "get_ratios_and_financials", lambda db, s: seen["fundamentals"].append(s) or {})
    monkeypatch.setattr(jobs, "refresh_prices", lambda db, symbols: {})
    monkeypatch.setattr(jobs, "warm_insider_cache", lambda symbols, email: {"symbols": symbols})
    monkeypatch.setattr(jobs, "refresh_earnings", lambda db, s: seen["earnings"].append(s) or 0)
    result = jobs._fundamentals(db, OFFLINE)
    jobs._earnings(db, OFFLINE)
    assert seen["fundamentals"] == ["MU", "NVDA", "OLD", "PASS"]  # PASS for its journal; AMD is not a known ticker
    assert seen["earnings"] == ["AMD", "MU", "NVDA"] and result["insiders"]["symbols"][:3] == ["AMD", "MU", "NVDA"]


def test_the_unique_key_decides_even_within_one_run(db):
    draft = AlertDraft("MU", "k", "earnings", "info", "Earnings expected on %(date)s", {"date": "2026-12-30"})
    assert alerts.store_alerts(db, [draft, draft], NOW) == [draft] and alerts.store_alerts(db, [draft], NOW) == []
    assert _count(db) == 1


def test_a_detector_that_fails_does_not_stop_the_others(db, monkeypatch):
    monkeypatch.setitem(det.FROM_CONTEXT, "earnings", lambda ctx: 1 / 0)
    result = alerts.run_alerts(db, OFFLINE, now=NOW)
    assert result["failed_checks"] == 3 and result["by_category"] == {"valuation": 1}


def test_the_sec_is_asked_only_with_an_email_and_given_up_after_three_failures(db, monkeypatch):
    asked = []

    def fail(self, symbol):
        asked.append(symbol)
        raise RuntimeError("503")

    monkeypatch.setattr(sec_client.SecClient, "cik_for", fail)
    db.add_all([Ticker(symbol=s, is_valid=True) for s in ("AA", "AB")])
    db.flush()
    db.add_all([WatchlistItem(symbol=s, active=True) for s in ("AA", "AB")])
    db.commit()
    alerts.run_alerts(db, OFFLINE, now=NOW)
    alerts.run_alerts(db, ONLINE, cached_only=True, now=NOW)
    assert asked == []
    _cache_index("MU", _submissions(("10-Q", _days(1), "")))
    assert alerts.run_alerts(db, ONLINE, now=NOW)["by_category"] == {"sec_filing": 1}  # MU: from the disk
    assert asked == ["AA", "AB", "AMD"]


def test_no_transaction_is_open_while_the_sec_answers(db, monkeypatch):
    open_transactions = []
    monkeypatch.setattr(sec_client.SecClient, "cik_for",
                        lambda self, symbol: open_transactions.append(db.in_transaction()) or None)
    alerts.run_alerts(db, ONLINE, now=NOW)
    assert open_transactions == [False] * 3


def test_the_job_is_registered():
    assert "alerts" in jobs.JOBS and "alerts" in scheduler.STARTUP_ORDER
    assert scheduler.STARTUP_ORDER.index("alerts") > scheduler.STARTUP_ORDER.index("earnings")
    assert scheduler.job_intervals(OFFLINE)["alerts"] == timedelta(minutes=60)


def test_the_live_overlay_reads_the_newest_price(db):
    assert alerts.live_verified_overlay(db, "MU")["valuation_and_price"]["price_usd"] == 75.0


# ── The total of the insider sales, over several runs (QA-3.2) ───────────────

def _sales_view(rows: list[dict], day: date) -> dict:
    """What is known on that day: sales filed by then, traded in its last 90 days."""
    inside = [r for r in rows if str(r.get("filed") or r["date"]) <= str(day)
              and date.fromisoformat(r["date"]) >= day - timedelta(days=90)]
    return _view(inside, discretionary_sell_value=sum(r["value"] for r in inside))


def _sales_runs(db, monkeypatch, rows: list[dict], days_later: int) -> int:
    now = NOW + timedelta(days=days_later)
    view = _sales_view(rows, now.date())
    monkeypatch.setattr(insider_scoring, "cached_insider_view", lambda symbol, now=None: view if symbol == "MU" else None)
    return alerts.run_alerts(db, OFFLINE, now=now)["by_category"].get("insider", 0)


WAVE = [_row("sell", 4.0e6, 80, planned=False), _row("sell", 3.0e6, 20, planned=False),
        _row("sell", 2.5e6, 10, planned=False)]


def test_a_sale_that_leaves_the_90_days_announces_nothing(db, monkeypatch):
    assert _sales_runs(db, monkeypatch, WAVE, 0) == 1
    assert _sales_runs(db, monkeypatch, WAVE, 11) == 0  # the 4.0 M left the window; no new filing
    small = [*WAVE, _row("sell", 1_000, -12, planned=False)]
    assert _sales_runs(db, monkeypatch, small, 13) == 0
    wave = [*WAVE, _row("sell", 500_000, -14, planned=False)]
    assert _sales_runs(db, monkeypatch, wave, 15) == 1
    assert _sales_runs(db, monkeypatch, wave, 16) == 0


def test_an_alert_saved_without_its_latest_sale_counts_from_its_key(db, monkeypatch):
    db.add(MarketAlert(symbol="MU", created_at=NOW, event_key=f"insider:sales:MU:{_days(10)}", category="insider",
                       severity="medium", title="t"))
    db.commit()
    assert _sales_runs(db, monkeypatch, WAVE, 0) == 0
    small = [*WAVE, _row("sell", 1_000, -12, planned=False)]  # another newest day: the unique key alone cannot stop it
    assert _sales_runs(db, monkeypatch, small, 13) == 0


@pytest.mark.parametrize("value, announced", [(100_000, 1), (99_999, 0)])
def test_new_sales_are_news_from_100k(db, monkeypatch, value, announced):  # QA-3.29
    assert _sales_runs(db, monkeypatch, WAVE, 0) == 1
    assert _sales_runs(db, monkeypatch, [*WAVE, _row("sell", value, -12, planned=False)], 13) == announced


def test_an_alert_about_one_person_does_not_cover_the_total(db, monkeypatch):  # QA-3.29
    db.add(MarketAlert(symbol="MU", created_at=NOW, event_key=f"insider:sale:MU:{_days(1)}:Doe Jane", category="insider",
                       severity="medium", title="t", detail_json=json.dumps(
                           {"text": "t", "params": {"insider": "Doe Jane", "date": str(_days(1)), "pct": "35"}})))
    db.commit()
    assert alerts.covered_sales(db, ["MU"]) == {}
    assert _sales_runs(db, monkeypatch, WAVE, 0) == 1
    assert alerts.covered_sales(db, ["MU"]) == {"MU": str(_days(10))}


def _sale(value: float, traded: int, filed: int | None = None) -> dict:
    """A sale outside a plan; the days are counted from TODAY, negative before it."""
    return _row("sell", value, -traded, planned=False, filed=str(_days(-(traded if filed is None else filed))))


SALES_OVER_TIME = {  # the sales, the last day of the daily runs, the days with an alert
    "3.15a three new sales under an older, larger one": (
        [_sale(6e6, -10), _sale(5e6, 10), _sale(5e6, 11), _sale(5e6, 12)], 85, [0, 10, 11, 12]),
    "3.15b one new sale under an older, larger one": ([_sale(6e6, -10), _sale(4e6, 10)], 110, [0, 10]),
    "3.16a an earlier sale filed a day later": ([_sale(6e6, -1, 0), _sale(20e6, -3, 1)], 5, [0, 1]),
    "3.16b a small sale, then an earlier one filed late": (
        [_sale(6e6, -5), _sale(1_000, 0), _sale(50e6, -2, 2)], 5, [0, 2]),
    "a sale filed late leaves the window": ([_sale(4e6, -85, 0), _sale(3e6, -20), _sale(2.5e6, -10)], 12, [0]),
    "a small sale after the total was announced": ([_sale(6e6, -5), _sale(1_000, 3)], 5, [0]),
}


@pytest.mark.parametrize("case", SALES_OVER_TIME)
def test_only_newly_filed_sales_are_announced(db, monkeypatch, case):  # QA-3.15, QA-3.16
    rows, last, expected = SALES_OVER_TIME[case]
    assert [day for day in range(last + 1) if _sales_runs(db, monkeypatch, rows, day)] == expected


@pytest.mark.parametrize("ages", [(3, 40), (40, 3)])
def test_the_newest_sale_counts_whatever_the_order_of_the_alerts(db, ages):  # QA-3.23c
    for age in ages:
        db.add(MarketAlert(symbol="MU", created_at=NOW, event_key=f"insider:sales:MU:{_days(age)}", category="insider",
                           severity="medium", title="t",
                           detail_json=json.dumps({"text": "t", "params": {"latest_date": str(_days(age))}})))
        db.commit()
    assert alerts.covered_sales(db, ["MU", "AMD"]) == {"MU": str(_days(3))}


def test_a_dismissed_alert_still_covers_its_sales(db, monkeypatch):  # QA-3.23d
    assert _sales_runs(db, monkeypatch, WAVE, 0) == 1
    [alert_id] = db.scalars(select(MarketAlert.id).where(MarketAlert.category == "insider"))
    assert alerts.dismiss(db, alert_id).dismissed_at is not None
    assert alerts.covered_sales(db, ["MU"]) == {"MU": str(_days(10))}
    assert _sales_runs(db, monkeypatch, WAVE, 11) == 0  # the oldest sale left the window
    small = [*WAVE, _row("sell", 1_000, -12, planned=False)]  # another newest day, so another key, but no news
    assert _sales_runs(db, monkeypatch, small, 13) == 0
