"""The insider factor (WP-08): what counts as conviction, what is neutral, and no request when only the cache may be
read."""

from __future__ import annotations

import os
import time
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core.config import Settings
from app.db.models import ScoreSnapshot, Ticker, WatchlistItem
from app.services import insider_scoring as ins
from app.services import sec_cache, sec_client
from app.services.analysis import insiders
from app.services.insider_scoring import compute_insider_score

TODAY = datetime.now(tz=timezone.utc).date()


def _trade(code: str, value: float, days_ago: int = 10, who: str = "Doe Jane", title: str | None = None,
           plan: bool = False, after: float = 1e9) -> dict:
    """A parsed Form 4 (form4.parse_form4) with one transaction at $10 a share."""
    return {"owners": [{"name": who, "director": title is None, "officer": title is not None, "ten_pct": False,
                        "title": title, "other": None}],
            "plan_box": plan, "has_plan_notes": False, "holdings": [],
            "transactions": [{"date": (TODAY - timedelta(days=days_ago)).isoformat(), "code": code,
                              "shares": value / 10, "price": 10.0, "disposed": code in "SFG", "after": after,
                              "ownership": "D", "nature": "", "plan_note": False}]}


def _store(symbol: str, forms: list[dict], cik: int = 7, documents: bool = True, index: bool = True) -> None:
    cache = sec_cache.default_cache()
    cache.write("company_tickers", "company_tickers", {"0": {"ticker": symbol, "cik_str": cik}})
    numbers = [f"0000000007-26-{i:06d}" for i in range(len(forms))]
    if index:
        cache.write("submissions", f"CIK{cik:010d}", {"filings": {"recent": {
            "form": ["4"] * len(forms), "accessionNumber": numbers, "primaryDocument": ["f.xml"] * len(forms),
            "filingDate": [f["transactions"][0]["date"] for f in forms]}}})
    if documents:
        for number, form in zip(numbers, forms):
            cache.write("form4", number, form)


@pytest.fixture(autouse=True)
def _no_http(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("a request to the SEC")

    monkeypatch.setattr(sec_client, "shared_http", refuse)
    monkeypatch.setattr(sec_client.SecClient, "_get", refuse)
    monkeypatch.setattr(sec_client, "_ticker_map", None)
    insiders._doc_cache.clear()
    ins._ticker_map.cache_clear()


def _score(*forms: dict):
    _store("ACME", list(forms))
    return compute_insider_score("ACME")


def test_nothing_on_disk_is_neutral_without_coverage():
    result = compute_insider_score("ACME")
    assert (result.score, result.weight_coverage) == (50.0, 0.0)
    assert result.explanation["status"] == "no_cached_filings"


def test_a_covered_company_without_trades_is_neutral_with_coverage():
    result = _score()
    assert (result.score, result.weight_coverage, result.explanation["signals"]) == (50.0, 1.0, {})


@pytest.mark.parametrize("forms, score, signals", [
    # three small buyers in a month
    ([_trade("P", 2e4, d, who) for d, who in ((5, "A"), (15, "B"), (25, "C"))], 85.0, {"cluster_buy"}),
    # five buyers, over $1M
    ([_trade("P", 3e5, d, who) for d, who in ((5, "A"), (6, "B"), (7, "C"), (8, "D"), (9, "E"))], 95.0,
     {"cluster_buy"}),
    # the CFO among them: the points add up, capped at 100
    ([_trade("P", 2e6, 5, "A", "Chief Financial Officer"), _trade("P", 2e4, 6, "B"), _trade("P", 2e4, 7, "C")],
     100.0, {"cluster_buy", "executive_buy"}),
    ([_trade("P", 2e5, title="Chief Executive Officer")], 70.0, {"executive_buy"}),
    ([_trade("P", 1.5e6, title="President and COO")], 80.0, {"executive_buy"}),
    ([_trade("P", 5e4, title="Chief Executive Officer")], 60.0, {"net_buying"}),  # a token purchase
    ([_trade("P", 5e4, title="Vice President")], 60.0, {"net_buying"}),
    ([_trade("P", 5e4), _trade("S", 9e4, who="B")], 50.0, set()),  # sold more than bought
    ([_trade("P", 5e6, 100, title="Chief Executive Officer")], 50.0, set()),  # older than 90 days
])
def test_purchases(forms, score, signals):
    result = _score(*forms)
    assert result.score == score and set(result.explanation["signals"]) == signals


@pytest.mark.parametrize("forms, score", [
    ([_trade("S", 6e6)], 35.0),
    ([_trade("S", 4e6)], 50.0),
    ([_trade("S", 3e7)], 30.0),
    ([_trade("S", 1e5, after=1e4)], 35.0),  # half of the holding
    ([_trade("S", 6e6, after=1e5)], 25.0),  # both
    ([_trade("S", 6e6, plan=True)], 50.0),  # scheduled months ago
    ([_trade("S", 6e6, plan=True, after=1e5)], 50.0),
    ([_trade("F", 9e7)], 50.0), ([_trade("A", 9e7)], 50.0), ([_trade("M", 9e7)], 50.0), ([_trade("G", 9e7)], 50.0),
    ([_trade("S", 6e6), _trade("P", 1e4, who="B")], 50.0),  # someone also bought
    ([_trade("S", 6e6, 100)], 50.0),
])
def test_sales(forms, score):
    assert _score(*forms).score == score


def test_a_drastic_sale_is_found_behind_newer_planned_ones_and_for_any_owner():
    planned = [_trade("S", 1e5, 5 + i, f"P{i}", plan=True, after=1e4) for i in range(6)]
    assert _score(*planned).score == 50.0
    assert _score(*planned, _trade("S", 1e5, 60, "Z", after=1e4)).score == 35.0
    fund = _trade("S", 1e5, after=1e4)
    fund["owners"][0].update(director=False, ten_pct=True)
    assert _score(fund).score == 35.0


def test_a_purchase_is_not_lost_behind_many_newer_rows():
    planned = [_trade("S", 1e3, 5, f"P{i}", plan=True) for i in range(20)]  # a form lists up to one row per day
    for form in planned:
        form["transactions"] = [_trade("S", 1e3, days)["transactions"][0] for days in range(5, 15)]
    assert 20 * 10 > insiders.ROW_LIMIT
    result = _score(*planned, _trade("P", 2e6, 60, "Boss", "Chief Executive Officer"))
    assert "executive_buy" in result.explanation["signals"] and result.score == 80.0


def test_a_view_from_yahoo_does_not_punish_sales_it_cannot_tell_from_planned_ones():
    row = {**insiders.filing_rows(_trade("S", 9e6, after=1e5), {})[0], "planned": None, "source": "Yahoo"}
    view = insiders.build_insider_view(None, [row])
    assert view["summary"]["recent"]["sells"] == 1
    assert compute_insider_score("ACME", insider_view=view).score == 50.0


def test_an_old_cluster_does_not_count():
    forms = [_trade("P", 2e4, d, who) for d, who in ((205, "A"), (210, "B"), (215, "C"))]
    rows = [row for form in forms for row in insiders.filing_rows(form, {})]
    view = insiders.build_insider_view({"transactions": rows}, [])
    assert view["summary"]["cluster"] is not None
    assert compute_insider_score("ACME", insider_view=view).score == 50.0


def test_an_index_without_its_forms_is_not_read_as_no_trades():
    _store("ACME", [_trade("P", 2e6)], documents=False)
    assert compute_insider_score("ACME").weight_coverage == 0.0


def test_missing_forms_lower_the_coverage():
    forms = [_trade("S", 6e6), _trade("S", 6e6, who="B")]
    _store("ACME", forms)
    os.unlink(sec_cache.default_cache().path("form4", "0000000007-26-000001"))
    assert compute_insider_score("ACME").weight_coverage == 0.5


# ── Forms the company files as the owner of another company (QA-3.47) ─────────

def _issued(form: dict, cik: int | None, ticker: str | None = None) -> dict:
    return {**form, "issuer_cik": cik, "issuer_symbol": ticker}


def test_trades_in_the_shares_of_another_company_do_not_count():
    sale = _trade("S", 6e6)
    assert _score(_issued(sale, 999, "OTHER")).score == 50.0
    assert _score(_issued(_trade("P", 2e6, title="Chief Executive Officer"), 999, "OTHER")).score == 50.0
    assert _score(_issued(sale, 7, "ACME")).score == _score(_issued(sale, 7, "ACME-B")).score == 35.0
    assert _score(sale).score == _score(_issued(sale, None)).score == 35.0  # an issuer that is not known: as before


def test_a_purchase_in_another_company_does_not_hide_the_sales():
    assert _score(_trade("S", 6e6), _trade("P", 1e6, who="ACME Corp")).score == 50.0  # its own shares: it does
    assert _score(_issued(_trade("S", 6e6), 7), _issued(_trade("P", 1e6, who="ACME Corp"), 999)).score == 35.0


def test_the_analysis_ignores_the_shares_of_another_company(monkeypatch):
    forms = [_issued(_trade("S", 6e6), 7), _issued(_trade("S", 9e6, who="ACME Corp"), 999)]
    sec = FakeSec({"ACME": forms})
    monkeypatch.setattr(sec, "submissions", lambda cik, max_age_hours=None: FakeSec.submissions(sec, 1))
    monkeypatch.setattr(sec, "cik_for", lambda symbol: 7)
    monkeypatch.setattr(insiders, "SecClient", sec)
    monkeypatch.setattr(insiders, "parse_form4", lambda text: forms["000001" in text])
    got = insiders.fetch_insider_transactions("ACME", "me@example.com")
    assert [row["insider"] for row in got["transactions"]] == ["Doe Jane"] and got["failed"] == 0


def test_an_index_older_than_the_window_is_not_used():
    _store("ACME", [])
    path = sec_cache.default_cache().path("submissions", "CIK0000000007")
    old = time.time() - 91 * 24 * 3600
    os.utime(path, (old, old))
    assert compute_insider_score("ACME").weight_coverage == 0.0


@pytest.mark.parametrize("kind, key", [("submissions", "CIK0000000007"), ("form4", "0000000007-26-000000"),
                                       ("company_tickers", "company_tickers")])
@pytest.mark.parametrize("text", ["{half a fi", "[1, 2]", '{"0": 3}'])
def test_a_damaged_file_does_not_stop_the_ranking(kind, key, text):
    _store("ACME", [_trade("P", 2e6)])
    sec_cache.default_cache().path(kind, key).write_text(text, encoding="utf-8")
    assert compute_insider_score("ACME").score == 50.0


# ── The daily refresh ────────────────────────────────────────────────────────

class FakeSec:
    """Stands in for SecClient: answers from a dict, counts the requests."""

    def __init__(self, forms: dict[str, list[dict]], down: bool = False):
        self.forms, self.down, self.asked = forms, down, []
        self.ciks = {symbol: i for i, symbol in enumerate(forms, 1)}

    def __call__(self, contact_email):
        return self

    def cik_for(self, symbol):
        self.asked.append(symbol)
        if self.down:
            raise RuntimeError("503")
        return self.ciks.get(symbol)

    def submissions(self, cik):
        symbol = next(s for s, c in self.ciks.items() if c == cik)
        _store(symbol, self.forms[symbol], cik=cik, documents=False)
        return sec_cache.default_cache().read("submissions", f"CIK{cik:010d}")

    def get_text(self, url):
        return url


def test_warm_then_read_only_from_disk(monkeypatch):
    form = _trade("P", 2e6, title="Chief Executive Officer")
    monkeypatch.setattr(ins, "SecClient", FakeSec({"ACME": [form]}))
    monkeypatch.setattr(insiders, "parse_form4", lambda text: form)
    result = ins.warm_insider_cache(["ACME", "ETF", "ACME"], "me@example.com")
    assert result == {"symbols": 2, "refreshed": 1, "not_listed": 1, "failed": 0}

    def refuse(*a, **k):
        raise AssertionError("a request to the SEC")

    monkeypatch.setattr(ins, "SecClient", refuse)
    assert compute_insider_score("ACME").score == 80.0


def test_cached_only_false_refreshes_first(monkeypatch):
    form = _trade("P", 2e6, title="Chief Executive Officer")
    monkeypatch.setattr(ins, "SecClient", FakeSec({"ACME": [form]}))
    monkeypatch.setattr(insiders, "parse_form4", lambda text: form)
    assert compute_insider_score("ACME", "me@example.com", cached_only=False).score == 80.0


def test_warm_gives_up_when_the_sec_is_down(monkeypatch):
    sec = FakeSec({}, down=True)
    monkeypatch.setattr(ins, "SecClient", sec)
    result = ins.warm_insider_cache([f"S{i}" for i in range(30)], "me@example.com")
    assert result["failed"] == 3 == len(sec.asked) and result["stopped_early"] is True


def test_warm_needs_a_contact_email():
    assert "skipped" in ins.warm_insider_cache(["ACME"], "")


def test_the_daily_job_refreshes_the_watchlist_and_the_top(db_session, monkeypatch):
    from app.tasks import jobs

    now = datetime.now(tz=timezone.utc)
    for symbol, score, valid in (("AAA", 90, True), ("BBB", 80, True), ("CCC", 70, True), ("BAD", 99, False)):
        db_session.add(Ticker(symbol=symbol, is_valid=valid))
        db_session.add(ScoreSnapshot(symbol=symbol, as_of_ts=now - timedelta(days=1), total_score=score))
    db_session.add(ScoreSnapshot(symbol="CCC", as_of_ts=now, total_score=95))  # its latest score puts it first
    db_session.add(Ticker(symbol="WWW", is_valid=True))
    db_session.add(WatchlistItem(symbol="WWW", active=True))
    db_session.commit()
    seen = {}
    monkeypatch.setattr(jobs, "warm_insider_cache", lambda symbols, email: seen.update(s=symbols, e=email) or {"ok": 1})
    settings = Settings(_env_file=None, SEC_CONTACT_EMAIL="me@example.com", INSIDER_REFRESH_TOP=2)
    assert jobs._refresh_insiders(db_session, settings) == {"ok": 1}
    assert seen == {"s": ["WWW", "CCC", "AAA"], "e": "me@example.com"}
    monkeypatch.setattr(jobs, "warm_insider_cache", lambda *a: 1 / 0)
    assert "error" in jobs._refresh_insiders(db_session, settings)  # the rest of the job is kept


def test_the_fundamentals_job_fills_the_insider_cache(db_session, monkeypatch):
    from app.tasks import jobs

    monkeypatch.setattr(jobs, "revalidate_tickers", lambda db, only_suspicious: 0)
    monkeypatch.setattr(jobs, "candidate_symbols", lambda *a: [])
    monkeypatch.setattr(jobs, "refresh_prices", lambda db, symbols: {})
    monkeypatch.setattr(jobs, "warm_insider_cache", lambda symbols, email: {"refreshed": 7})
    assert jobs._fundamentals(db_session, Settings(_env_file=None))["insiders"] == {"refreshed": 7}


def test_index_dates_are_iso():
    assert date.fromisoformat(_trade("P", 1)["transactions"][0]["date"]) < TODAY
