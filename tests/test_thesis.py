"""The thesis desk (WP-09): saving a thesis, its rules and the decision journal, the desk table, the verified overlay
and the pages. No network."""

from __future__ import annotations

import asyncio
import contextlib
import json
import threading
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.i18n import catalog
from app.db.base import Base
from app.db.models import (
    CompanyAnalysis,
    DailyPrice,
    EarningsEvent,
    FundamentalsSnapshot,
    InvestmentThesis,
    MarketAlert,
    ScoreSnapshot,
    ThesisJournalEntry,
    Ticker,
    WatchlistItem,
)
from app.db import kv
from app.db.session import get_db, make_engine
from app.main import app
from app.services import runtime_settings as rs
from app.services import thesis as desk
from app.services.latest_data import PricePoint
from app.services.thesis_rules import METRIC_LABELS, QUARTER_METRICS, RULE_METRICS, YEAR_METRICS, validate_rule

from tests.test_analysis import _fake_payload

NOW = datetime.now(tz=timezone.utc)
TODAY = NOW.date()
MARGIN_RULE = {"metric_key": "gross_margin_ttm_pct", "operator": "<", "value": 70}
REPORT = {"verdict": {"valuation": {"rating": "cheap", "level": 0, "reason": "r"},
                      "momentum": {"rating": "positive", "level": 0, "reason": "r"},
                      "confidence": {"rating": "medium", "level": 1, "reason": "r"}}}


@pytest.fixture()
def db(db_session):
    db_session.add_all([Ticker(symbol="MU", is_valid=True, company_name="Micron", current_price=90.0),
                        Ticker(symbol="SPY", is_valid=True), Ticker(symbol="AMD", is_valid=True)])
    db_session.commit()
    return db_session


@pytest.fixture()
def client(db, monkeypatch):
    def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    warmed: list[str] = []
    monkeypatch.setattr("app.web.routes.watchlist._warm_ticker", lambda bind, symbol: warmed.append(symbol))
    test_client = TestClient(app, follow_redirects=False)
    test_client.warmed = warmed
    yield test_client
    app.dependency_overrides.clear()


def _close(db, symbol: str, value: float, days_ago: int = 0) -> None:
    db.add(DailyPrice(symbol=symbol, date=TODAY - timedelta(days=days_ago), close=value))
    db.flush()


# ── The thesis ───────────────────────────────────────────────────────────────

def test_a_thesis_is_created_then_replaced_and_keeps_its_rules(db):
    row = desk.save_thesis(db, " mu ", status="holding", conviction="4", target_entry_price="80.5",
                           target_exit_price="", thesis_summary="  HBM  ", bull_case="")
    assert (row.symbol, row.status, row.conviction, row.target_entry_price, row.target_exit_price) == (
        "MU", "holding", 4, 80.5, None)
    assert row.thesis_summary == "HBM" and row.bull_case is None
    desk.save_rules(db, "MU", [MARGIN_RULE])
    desk.save_thesis(db, "MU", status="exited")
    db.commit()
    row = db.get(InvestmentThesis, "MU")
    assert row.status == "exited" and row.conviction is None and len(desk.load_rules(row)) == 1
    assert db.scalar(select(func.count()).select_from(InvestmentThesis)) == 1


@pytest.mark.parametrize("bad", [
    {"status": "sold"}, {"conviction": "6"}, {"conviction": "2.5"}, {"conviction": 0}, {"conviction": "high"},
    {"target_entry_price": "-1"}, {"target_entry_price": "0"}, {"target_exit_price": "nan"},
    {"target_exit_price": "inf"}, {"target_exit_price": "1,5"}, {"bull_case": "x" * (desk.MAX_TEXT + 1)},
])
def test_a_wrong_thesis_is_refused_and_nothing_is_written(db, bad):
    with pytest.raises(ValueError):
        desk.save_thesis(db, "NEWCO", **bad)
    assert db.get(InvestmentThesis, "NEWCO") is None and db.get(Ticker, "NEWCO") is None


def test_a_thesis_on_an_unknown_company_adds_its_ticker_not_validated(db):
    desk.save_thesis(db, "NEWCO")
    db.commit()
    assert db.get(Ticker, "NEWCO").is_valid is False and db.get(Ticker, "NEWCO").last_seen is None
    with pytest.raises(ValueError):
        desk.save_thesis(db, "not a symbol")


# ── The rules ────────────────────────────────────────────────────────────────

def test_rules_are_checked_normalized_and_kept_once(db):
    saved = desk.save_rules(db, "MU", [
        MARGIN_RULE, {**MARGIN_RULE, "value": "70"},
        {"metric_key": "eps_consensus_1y", "operator": ">=", "value": "5", "period": "fy2027"},
        {"metric_key": "gross_margin_quarter", "operator": ">", "value": 60, "period": "q3fy26", "indicator": "GM"},
        {"metric_key": "price_usd", "operator": ">", "value": 60, "period": "Q3 FY26"}])  # a price has no period
    assert [(r["metric_key"], r["value"], r.get("period")) for r in saved] == [
        ("gross_margin_ttm_pct", 70.0, None), ("eps_consensus_1y", 5.0, "FY27"),
        ("gross_margin_quarter", 60.0, "Q3 FY26"), ("price_usd", 60.0, None)]
    assert [r["indicator"] for r in saved] == ["Gross margin (TTM)", "EPS consensus, next year", "GM", "Share price"]
    assert desk.load_rules(db.get(InvestmentThesis, "MU")) == saved


@pytest.mark.parametrize("raw", [
    "text", {}, {**MARGIN_RULE, "metric_key": "custom_qualitative"}, {**MARGIN_RULE, "metric_key": "x"},
    {**MARGIN_RULE, "operator": "=="}, {**MARGIN_RULE, "operator": None}, {**MARGIN_RULE, "operator": []},
    {**MARGIN_RULE, "value": ""}, {**MARGIN_RULE, "value": "70%"}, {**MARGIN_RULE, "value": True},
    {**MARGIN_RULE, "value": float("inf")}, {**MARGIN_RULE, "metric_key": "eps_actual_quarter", "period": "FY27"},
])
def test_a_wrong_rule_is_refused(raw):
    with pytest.raises(ValueError):
        validate_rule(raw)


def test_a_damaged_saved_rule_does_not_stop_the_others(db):
    row = desk.save_thesis(db, "MU")
    row.custom_rules_json = json.dumps([MARGIN_RULE, {"metric_key": "gone"}, 7])
    assert [r["metric_key"] for r in desk.load_rules(row)] == ["gross_margin_ttm_pct"]
    for damaged in ("{", '{"a": 1}', "null"):
        row.custom_rules_json = damaged
        assert desk.load_rules(row) == []
    assert desk.load_rules(None) == []


def test_every_rule_metric_has_a_name_in_both_languages():
    assert set(METRIC_LABELS) == set(RULE_METRICS)
    assert [label for label in METRIC_LABELS.values() if label not in catalog("ro")] == []


# ── The decision journal ─────────────────────────────────────────────────────

def test_a_note_keeps_the_prices_of_its_day_and_measures_against_spy(db):
    _close(db, "MU", 100.0, 10)
    _close(db, "SPY", 500.0, 10)
    db.add(CompanyAnalysis(symbol="MU", status="ok", created_at=NOW, payload_json="{}"))
    db.flush()
    entry = desk.add_journal_entry(db, "MU", "buy_idea", " cheap ")
    assert (entry.body, entry.price_at_entry, entry.spy_price_at_entry) == ("cheap", 100.0, 500.0)
    assert entry.analysis_id is not None
    first = desk.journal_entries(db, "MU")[0]
    assert (first["return_pct"], first["excess_pct"]) == (0.0, 0.0)
    _close(db, "MU", 120.0)
    _close(db, "SPY", 550.0)
    later = desk.journal_entries(db, "MU")[0]
    assert later["return_pct"] == pytest.approx(20.0) and later["spy_return_pct"] == pytest.approx(10.0)
    assert later["excess_pct"] == pytest.approx(10.0)


def test_the_stock_and_spy_are_measured_over_the_same_days(db):
    _close(db, "MU", 100.0, 10)
    for days_ago, spy in ((10, 500.0), (4, 550.0), (0, 700.0)):
        _close(db, "SPY", spy, days_ago)
    assert desk.add_journal_entry(db, "MU", "post_mortem", "x").spy_price_at_entry == 500.0  # not today's 700
    _close(db, "MU", 120.0, 4)  # the last price of a company no longer refreshed
    view = desk.journal_entries(db, "MU")[0]
    assert view["spy_return_pct"] == pytest.approx(10.0) and view["excess_pct"] == pytest.approx(10.0)


@pytest.mark.parametrize("lag, spy_price", [(0, 500.0), (5, 500.0), (6, None), (30, None)])
def test_an_old_spy_close_does_not_go_with_a_newer_price(db, lag, spy_price):
    _close(db, "MU", 100.0)
    _close(db, "SPY", 500.0, lag)
    entry = desk.add_journal_entry(db, "MU", "note", "x")
    assert (entry.price_at_entry, entry.spy_price_at_entry) == (100.0, spy_price)
    view = desk.journal_entries(db, "MU")[0]
    assert view["return_pct"] == 0.0 and view["excess_pct"] == (0.0 if spy_price else None)


def test_a_note_is_not_measured_with_an_old_spy_close_of_today(db):
    _close(db, "MU", 100.0, 40)
    _close(db, "SPY", 500.0, 40)
    desk.add_journal_entry(db, "MU", "note", "x")
    _close(db, "MU", 120.0)  # the prices of SPY stopped 40 days ago
    view = desk.journal_entries(db, "MU")[0]
    assert view["return_pct"] == pytest.approx(20.0) and view["spy_return_pct"] is None and view["excess_pct"] is None


def test_a_price_without_a_date_has_no_spy_close(db):
    _close(db, "SPY", 500.0)
    entry = desk.add_journal_entry(db, "MU", "note", "x")  # 90.0, the undated price of the ticker
    assert (entry.price_at_entry, entry.spy_price_at_entry) == (90.0, None)


def test_a_note_without_known_prices_shows_no_return(db):
    db.get(Ticker, "MU").current_price = None
    db.flush()
    entry = desk.add_journal_entry(db, "MU", "note", "x")
    assert entry.price_at_entry is None and entry.spy_price_at_entry is None
    view = desk.journal_entries(db, "MU")[0]
    assert view["return_pct"] is None and view["excess_pct"] is None
    assert desk.add_journal_entry(db, "MU", "note", "x", "12.5").price_at_entry == 12.5
    for bad in (("rumour", "x", None), ("note", "  ", None), ("note", "x", "-3")):
        with pytest.raises(ValueError):
            desk.add_journal_entry(db, "MU", *bad)


def test_a_note_is_deleted_only_through_its_own_company(db):
    entry = desk.add_journal_entry(db, "MU", "note", "x")
    assert desk.delete_journal_entry(db, "AMD", entry.id) is False
    assert desk.delete_journal_entry(db, "MU", entry.id) is True
    assert desk.delete_journal_entry(db, "MU", entry.id) is False


def test_the_newer_of_the_snapshot_and_the_close_is_the_price(db):
    from app.services.latest_data import latest_prices

    assert latest_prices(db, ["MU"])["MU"] == PricePoint(90.0, None)
    _close(db, "MU", 95.0, 3)
    assert latest_prices(db, ["MU"])["MU"].value == 95.0
    snapshot = FundamentalsSnapshot(symbol="MU", as_of_date=TODAY - timedelta(days=5), current_price=70.0)
    db.add(snapshot)
    db.flush()
    assert latest_prices(db, ["MU"])["MU"].value == 95.0
    snapshot.as_of_date = TODAY - timedelta(days=3)
    db.flush()
    assert latest_prices(db, ["MU"])["MU"] == PricePoint(70.0, TODAY - timedelta(days=3))


# ── The desk table ───────────────────────────────────────────────────────────

def _full_desk(db) -> None:
    db.add_all([
        WatchlistItem(symbol="AMD", active=True, notes="GPU"),
        FundamentalsSnapshot(symbol="MU", as_of_date=TODAY, current_price=100.0),
        ScoreSnapshot(symbol="MU", as_of_ts=NOW, total_score=71, fundamental_score=80, quality_score=60),
        EarningsEvent(symbol="MU", earnings_date=TODAY + timedelta(days=9)),
        CompanyAnalysis(symbol="MU", status="ok", created_at=NOW - timedelta(days=3),
                        payload_json=json.dumps({**_fake_payload(), "report": REPORT})),
        MarketAlert(symbol="MU", created_at=NOW, event_key="k1", category="earnings", severity="info", title="t"),
        MarketAlert(symbol="MU", created_at=NOW, event_key="k2", category="earnings", severity="info", title="t",
                    read_at=NOW)])
    desk.save_thesis(db, "MU", status="holding", conviction=5, target_entry_price=80, target_exit_price=125)
    db.commit()


def test_the_desk_shows_the_watchlist_and_the_theses(db):
    _full_desk(db)
    mu, amd = desk.desk_rows(db)
    assert (mu["symbol"], amd["symbol"]) == ("MU", "AMD")  # held first
    assert mu["entry_distance_pct"] == pytest.approx(25.0) and mu["exit_distance_pct"] == pytest.approx(-20.0)
    assert mu["total_score"] == 71 and mu["score_parts"]["quality_score"] == 60
    assert [a[:2] for a in mu["verdict"]["axes"]] == [("valuation", "cheap"), ("momentum", "positive"),
                                                      ("confidence", "medium")]
    assert mu["verdict"]["age_days"] == 3 and mu["unread_alerts"] == 1
    assert mu["next_earnings"] == TODAY + timedelta(days=9) and mu["in_watchlist"] is False
    assert amd["status"] is None and amd["price"] is None and amd["verdict"] is None and amd["notes"] == "GPU"
    assert [r["symbol"] for r in desk.desk_rows(db, status="holding")] == ["MU"]
    assert desk.desk_rows(db, status="passed") == []


def test_the_desk_makes_the_same_number_of_queries_for_more_companies(db):
    def queries() -> int:
        count = []
        listener = lambda *a: count.append(1)  # noqa: E731
        event.listen(db.get_bind(), "before_cursor_execute", listener)
        desk.desk_rows(db)
        event.remove(db.get_bind(), "before_cursor_execute", listener)
        return len(count)

    desk.save_thesis(db, "MU")
    db.commit()
    one = queries()
    for i in range(12):
        desk.save_thesis(db, f"T{chr(65 + i)}")
        db.add(CompanyAnalysis(symbol=f"T{chr(65 + i)}", status="ok", created_at=NOW,
                               payload_json=json.dumps({"payload_version": 3, "report": REPORT})))
    db.commit()
    assert queries() == one


# ── The pages ────────────────────────────────────────────────────────────────

def test_the_pages_show_the_thesis(client, db):
    _full_desk(db)
    desk.save_rules(db, "MU", [{"metric_key": "price_usd", "operator": ">", "value": 60}])
    desk.add_journal_entry(db, "MU", "note", "<b>bold</b>")
    db.commit()
    table = client.get("/watchlist").text
    assert "Portfolio &amp; Thesis Desk" in table and "+25.0%" in table and "Micron" in table and "GPU" in table
    assert "AMD" not in client.get("/watchlist?status=holding").text.split("<tbody>")[1]
    assert client.get("/watchlist?status=nonsense").status_code == 200
    page = client.get("/watchlist/mu").text
    assert "may need a company analysis" not in page and "met now" in page and "&lt;b&gt;bold" in page and "<b>bold" not in page
    assert client.get("/watchlist/ZZZZ").status_code == 200  # nothing written yet: an empty form
    assert client.get("/watchlist/not-a-symbol!").status_code == 404
    client.cookies.set("lang", "ro")
    romanian = client.get("/watchlist/MU").text
    assert "Jurnal de decizii" in romanian and "îndeplinită acum" in romanian


def test_the_analysis_page_links_the_thesis_only_when_followed(client, db):
    assert "thesis-bar" not in client.get("/analiza/MU").text
    _full_desk(db)
    page = client.get("/analiza/MU").text
    assert "thesis-bar" in page and "5/5" in page and "$125.00" in page and 'href="/watchlist/MU"' in page
    assert "without a written thesis" in client.get("/analiza/AMD").text


def test_the_journal_stays_reachable_without_a_thesis_or_the_watchlist(client, db):
    _full_desk(db)
    for symbol in ("MU", "AMD"):
        client.post(f"/watchlist/{symbol}/journal", data={"body": "why I bought"})
    assert "Saved notes" not in client.get("/analiza/MU").text + client.get("/analiza/AMD").text
    client.post("/watchlist/MU/thesis", data={"action": "delete"})
    client.post("/watchlist", data={"symbol": "AMD", "action": "remove"})
    assert [row["symbol"] for row in desk.desk_rows(db)] == ["AMD", "MU"]
    assert desk.desk_rows(db, status="holding") == []
    table = client.get("/watchlist").text
    for symbol in ("MU", "AMD"):
        page = client.get(f"/analiza/{symbol}").text
        assert f'href="/watchlist/{symbol}"' in table and f'href="/watchlist/{symbol}"' in page
        assert "Saved notes in your decision journal" in page and "On your watchlist" not in page
    client.cookies.set("lang", "ro")
    assert "Note salvate în jurnalul de decizii" in client.get("/analiza/MU").text
    client.cookies.clear()
    for entry in db.execute(select(ThesisJournalEntry)).scalars().all():
        client.post(f"/watchlist/{entry.symbol}/journal/{entry.id}/delete")
    assert desk.desk_rows(db) == [] and "thesis-bar" not in client.get("/analiza/MU").text


def test_get_pages_write_nothing(client, db):
    _full_desk(db)
    written = []

    def watch(conn, cursor, statement, *rest):
        if statement.lstrip().split(" ")[0].upper() in ("INSERT", "UPDATE", "DELETE", "REPLACE"):
            written.append(statement)

    event.listen(db.get_bind(), "before_cursor_execute", watch)
    for path in ("/watchlist", "/watchlist/MU", "/watchlist/ZZZZ", "/analiza/MU", "/alerts", "/alerts?symbol=MU",
                 "/api/status/summary"):
        assert client.get(path).status_code == 200, path
    event.remove(db.get_bind(), "before_cursor_execute", watch)
    assert written == [] and client.warmed == [] and not db.new and not db.dirty


def test_the_forms_save_and_go_back_to_their_section(client, db):
    saved = client.post("/watchlist/mu/thesis", data={"status": "researching", "conviction": "3", "bull_case": "up"})
    assert (saved.status_code, saved.headers["location"]) == (303, "/watchlist/MU#thesis")
    assert db.get(InvestmentThesis, "MU").bull_case == "up" and client.warmed == []  # known company: nothing to fetch
    client.post("/watchlist/MU/rules", data={"metric_key": "price_usd", "operator": "<", "value": "50"})
    client.post("/watchlist/MU/rules", data={"metric_key": "pe_forward", "operator": "<", "value": "9"})
    rules = desk.load_rules(db.get(InvestmentThesis, "MU"))
    assert len(rules) == 2
    client.post("/watchlist/MU/rules", data={"action": "delete", "rule": desk.rule_id(rules[0])})
    assert [r["metric_key"] for r in desk.load_rules(db.get(InvestmentThesis, "MU"))] == ["pe_forward"]
    client.post("/watchlist/MU/journal", data={"entry_type": "review", "body": "still true"})
    entry = db.scalar(select(ThesisJournalEntry))
    assert (entry.entry_type, entry.price_at_entry) == ("review", 90.0)
    assert client.post(f"/watchlist/AMD/journal/{entry.id}/delete").status_code == 404
    assert client.post("/watchlist/MU/thesis", data={"action": "delete"}).headers["location"] == "/watchlist"
    assert db.get(InvestmentThesis, "MU") is None and db.scalar(select(func.count(ThesisJournalEntry.id))) == 1
    assert client.post(f"/watchlist/MU/journal/{entry.id}/delete").status_code == 303


def test_a_refused_form_keeps_what_was_typed_and_writes_nothing(client, db):
    answer = client.post("/watchlist/NEWCO/thesis", data={"conviction": "9", "bull_case": "a long text"})
    assert answer.status_code == 400 and "a long text" in answer.text and "from 1 to 5" in answer.text
    assert db.get(Ticker, "NEWCO") is None and client.warmed == []
    rule = client.post("/watchlist/MU/rules", data={"metric_key": "price_usd", "operator": "<", "value": "5%"})
    note = client.post("/watchlist/MU/journal", data={"body": "my words", "price_at_entry": "-1"})
    assert rule.status_code == 400 and note.status_code == 400 and "my words" in note.text
    assert db.get(InvestmentThesis, "MU") is None


def test_a_new_company_is_fetched_after_the_answer(client, db):
    assert client.post("/watchlist/NEWCO/journal", data={"body": "x"}).status_code == 303
    assert client.warmed == ["NEWCO"]


def test_the_old_watchlist_form_still_works(client, db):
    for action, notes, active in (("add", "one", True), ("update", "two", True), ("remove", "", False)):
        answer = client.post("/watchlist", data={"action": action, "symbol": "mu", "notes": notes})
        assert (answer.status_code, answer.headers["location"]) == (303, "/watchlist")
        db.expire_all()
        assert db.get(WatchlistItem, "MU").active is active
    assert db.get(WatchlistItem, "MU").notes == "two"


# ── The weights of the score (Task 3.1) ──────────────────────────────────────

def test_weights_saved_before_the_new_factors_leave_them_at_zero(db):
    settings = Settings(_env_file=None)
    assert rs.load_scoring_config(db, settings).weights["revisions"] == settings.SCORE_WEIGHT_REVISIONS > 0
    # a profile saved before the v2 factors: only the four keys of v1, as the old /settings wrote them
    for key, value in ((rs.KEY_WEIGHT_TREND, 0.2), (rs.KEY_WEIGHT_SENTIMENT, 0.1), (rs.KEY_WEIGHT_FUTURE, 0.7),
                       (rs.KEY_WEIGHT_MOMENTUM, 0.0)):
        kv.set_raw(db, key, str(value))
    db.commit()
    weights = rs.load_scoring_config(db, settings).weights
    assert (weights["revisions"], weights["quality"], weights["insider"]) == (0.0, 0.0, 0.0)
    assert (weights["trend"], weights["sentiment"], weights["future"]) == (0.2, 0.1, 0.7)


def test_the_reset_button_saves_the_recommended_weights(client, db):
    rs.save_scoring_weights(db, 0.2, 0.1, 0.7)
    db.commit()
    assert "/settings/weights/reset" in client.get("/settings").text
    assert client.post("/settings/weights/reset").status_code < 400
    weights = rs.load_scoring_config(db, Settings(_env_file=None)).weights
    assert weights == {"trend": 0.0, "sentiment": 0.0, "future": 0.30, "momentum": 0.25, "revisions": 0.25,
                       "quality": 0.20, "insider": 0.0}


# ── Small fixes of the Cycle 3 audit (WP-09.1) ───────────────────────────────

def test_a_price_typed_by_hand_is_not_compared_with_spy(db):
    _close(db, "MU", 100.0)
    _close(db, "SPY", 500.0)
    typed = desk.add_journal_entry(db, "MU", "note", "bought long ago", "50")
    assert typed.spy_price_at_entry is None
    [view] = desk.journal_entries(db, "MU")
    assert view["return_pct"] == pytest.approx(100.0) and view["excess_pct"] is None


def test_line_ends_of_a_browser_count_as_one_character(db):
    typed = "a\r\n" * 6800  # 13 600 characters in the textarea, 20 400 as a browser sends them
    assert desk.save_thesis(db, "MU", bull_case=typed).bull_case == ("a\n" * 6800).strip()
    assert desk.add_journal_entry(db, "MU", "note", typed).body.count("\n") == 6799
    with pytest.raises(ValueError):
        desk.save_thesis(db, "MU", bull_case="a\r\n" * 10_001)


def test_the_period_field_knows_which_metrics_have_periods(client):
    page = client.get("/watchlist/MU").text
    assert json.dumps([*QUARTER_METRICS, *YEAR_METRICS]) in page and "period.disabled" in page
    assert 'name="period"' in page and 'name="period" disabled' not in page  # without JavaScript it stays usable


def test_an_old_number_is_shown_as_stale_not_as_met(client, db):
    db.add(CompanyAnalysis(symbol="MU", status="ok", created_at=NOW - timedelta(days=200), payload_json=json.dumps(
        {"payload_version": 3, "verified_data": {"profitability_and_health": {"gross_margin_ttm_pct": 60.0}}})))
    desk.save_thesis(db, "MU", status="holding")
    desk.save_rules(db, "MU", [{"metric_key": "gross_margin_ttm_pct", "operator": "<", "value": 65}])
    db.commit()
    page = client.get("/watchlist/MU").text
    assert "stale data" in page and "met now" not in page and "now 60.0%" not in page and "60.0%" in page
    client.cookies.set("lang", "ro")
    assert "date vechi" in client.get("/watchlist/MU").text


def test_an_id_too_large_for_the_database_is_refused(client):
    assert client.post(f"/watchlist/MU/journal/{10 ** 30}/delete").status_code == 422
    assert client.post("/watchlist/MU/journal/0/delete").status_code == 422


# ── Two requests at the same time (QA-3.30) ──────────────────────────────────

@pytest.fixture()
def file_db(tmp_path, monkeypatch):
    """A database file with a session per request, as in the app: the in-memory one of the other tests is shared. The
    first write of a request waits until the other request has read too, so without a lock both write from the same
    state; with one the other cannot read yet, and the wait ends by itself."""
    engine = make_engine(f"sqlite:///{tmp_path / 'desk.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Ticker(symbol="MU", is_valid=True))
        desk.save_thesis(session, "MU")
        session.commit()
    both_have_read = engine.both_have_read = threading.Barrier(2)

    @event.listens_for(engine, "before_cursor_execute")
    def _wait_for_the_other(conn, cursor, statement, *rest):
        if statement.startswith(("INSERT", "UPDATE", "DELETE")):
            with contextlib.suppress(threading.BrokenBarrierError):
                both_have_read.wait(timeout=0.5)

    def _override():
        with Session(engine, autoflush=False, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_db] = _override
    monkeypatch.setattr("app.web.routes.watchlist._warm_ticker", lambda bind, symbol: None)
    yield engine
    app.dependency_overrides.clear()
    engine.dispose()


def _together(path: str, forms: list[dict]) -> list[int]:
    return _at_once(*((path, form) for form in forms))


def _at_once(*requests: tuple[str, dict]) -> list[int]:
    async def send() -> list[int]:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
            answers = await asyncio.gather(*(http.post(path, data=form) for path, form in requests))
        return sorted(answer.status_code for answer in answers)

    return asyncio.run(send())


def test_two_rules_sent_at_once_are_both_kept(file_db):
    forms = [{"metric_key": "price_usd", "operator": "<", "value": "1"},
             {"metric_key": "price_usd", "operator": ">", "value": "2"}]
    assert _together("/watchlist/MU/rules", forms) == [303, 303]
    with Session(file_db) as db:
        assert len(desk.load_rules(db.get(InvestmentThesis, "MU"))) == 2


@pytest.mark.parametrize("path, form, model, rows", [
    ("/watchlist/NEW/thesis", {"status": "watching"}, InvestmentThesis, 1),
    ("/watchlist/NEW/journal", {"body": "x"}, ThesisJournalEntry, 2)])
def test_a_new_company_saved_twice_at_once_gives_no_error(file_db, path, form, model, rows):
    assert _together(path, [form, form]) == [303, 303]
    with Session(file_db) as db:
        assert db.get(Ticker, "NEW") is not None
        assert db.scalar(select(func.count()).select_from(model).where(model.symbol == "NEW")) == rows


@pytest.mark.filterwarnings("error")  # SQLAlchemy warns when a row to delete is already gone
def test_the_same_thing_deleted_twice_at_once(file_db):
    assert _together("/watchlist/MU/thesis", [{"action": "delete"}] * 2) == [303, 303]
    with Session(file_db) as db:
        assert db.get(InvestmentThesis, "MU") is None


@pytest.mark.filterwarnings("error")
def test_the_same_note_deleted_twice_at_once(file_db):
    with Session(file_db) as db:
        entry_id = desk.add_journal_entry(db, "MU", "note", "x").id
        db.commit()
    file_db.both_have_read.reset()
    assert _together(f"/watchlist/MU/journal/{entry_id}/delete", [{}, {}]) == [303, 404]


def test_a_refused_form_releases_the_database(file_db):
    assert _together("/watchlist/NEW/thesis", [{"conviction": "9"}, {"status": "watching"}]) == [303, 400]
    with Session(file_db) as db:
        assert db.get(InvestmentThesis, "NEW").conviction is None


@pytest.mark.parametrize("first", ["/watchlist", "/watchlist/toggle"])
@pytest.mark.parametrize("second, model", [
    (("/watchlist/NEW/thesis", {"status": "watching"}), InvestmentThesis),
    (("/watchlist/NEW/journal", {"body": "x"}), ThesisJournalEntry), (("/watchlist", {"symbol": "NEW"}), WatchlistItem)])
def test_a_new_company_followed_while_something_else_saves_it(file_db, first, second, model):
    assert set(_at_once((first, {"symbol": "NEW"}), second)) <= {200, 303}
    with Session(file_db) as db:
        assert db.get(WatchlistItem, "NEW") is not None
        assert db.scalar(select(func.count()).select_from(model).where(model.symbol == "NEW")) == 1


def test_the_star_pressed_twice_at_once_ends_where_it_started(file_db):
    assert _together("/watchlist/toggle", [{"symbol": "NEW"}] * 2) == [200, 200]
    with Session(file_db) as db:
        assert db.get(WatchlistItem, "NEW").active is False
        db.get(WatchlistItem, "NEW").active = True
        db.commit()
    file_db.both_have_read.reset()
    assert _together("/watchlist/toggle", [{"symbol": "NEW"}] * 2) == [200, 200]
    with Session(file_db) as db:
        assert db.get(WatchlistItem, "NEW").active is True


def test_the_old_watchlist_forms_answer_and_save_as_before(client, db):
    def sent(path: str, **form) -> tuple:
        answer = client.post(path, data=form)
        row = db.get(WatchlistItem, "MU")
        warmed = list(client.warmed)
        client.warmed.clear()
        return answer.status_code, answer.headers.get("location"), row.active, row.notes, warmed

    page = "/watchlist"
    assert sent(page, symbol=" mu ", notes="a") == (303, page, True, "a", ["MU"])
    assert sent(page, symbol="MU", notes="") == (303, page, True, "a", ["MU"])  # an empty note keeps the old one
    assert sent(page, symbol="MU", action="remove") == (303, page, False, "a", [])
    assert sent("/watchlist/toggle", symbol="mu") == (200, None, True, "a", ["MU"])
    assert sent("/watchlist/toggle", symbol="MU") == (200, None, False, "a", [])
