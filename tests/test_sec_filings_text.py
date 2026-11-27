"""Foreign issuers and the text of the periodic reports (WP-07): ifrs-full XBRL with its own currency, the 6-K
earnings release as [S1], and the 10-Q / 10-K / 20-F text (MD&A, backlog, server life) as [S2]. No network: a fake
SEC client serves the fixtures in tests/fixtures/sec/."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from app.services.analysis import builder, earnings_release, sec_edgar
from app.services.analysis.capex_depreciation import capex_depreciation, with_disclosed_life
from app.services.analysis.indicators import assemble_indicators, sec_series_for
from app.services.analysis.quarters import FiscalQuarter as FQ
from app.services.analysis.report import release_block, report_sources
from app.services.analysis.sec_filings_text import (
    extract_filing_text,
    fetch_latest_mda_and_notes,
    latest_periodic_filing,
)
from app.services.sec_cache import SecDiskCache

FIXTURES = Path(__file__).parent / "fixtures" / "sec"
CIK = 789019
ARCHIVE = f"https://www.sec.gov/Archives/edgar/data/{CIK}"
TENK_URL = f"{ARCHIVE}/000095017026000090/cloud-20260630.htm"
SUBMISSIONS = {"filings": {"recent": {
    "form": ["8-K", "10-K", "10-Q"], "filingDate": ["2026-08-01", "2026-07-30", "2026-04-25"],
    "accessionNumber": ["0000950170-26-000100", "0000950170-26-000090", "0000950170-26-000050"],
    "primaryDocument": ["ex.htm", "cloud-20260630.htm", "cloud-20260331.htm"],
    "reportDate": ["", "2026-06-30", "2026-03-31"], "primaryDocDescription": ["8-K", "10-K", "10-Q"]}}}


class FakeSec:
    """The parts of SecClient the extractors use: get_text (served from a dict, every URL recorded) and the cache."""

    def __init__(self, pages: dict[str, str], root: Path) -> None:
        self.pages, self.asked = pages, []
        self.cache = SecDiskCache(root)

    def get_text(self, url: str) -> str:
        self.asked.append(url)
        if url not in self.pages:
            raise AssertionError(f"unexpected request: {url}")
        return self.pages[url]


def _index(*documents: tuple[str, str, str]) -> str:
    """An EDGAR filing index page: (description, file, type) per document."""
    rows = "".join(f"<tr><td>{i}</td><td>{d}</td><td><a href=\"{f}\">{f}</a></td><td>{t}</td><td>9</td></tr>"
                   for i, (d, f, t) in enumerate(documents, start=1))
    head = "<tr><th>Seq</th><th>Description</th><th>Document</th><th>Type</th></tr>"
    return f'<table class="tableFile">{head}{rows}</table>'


# ── (a) the 6-K earnings release of a foreign issuer becomes [S1] ──────────────

SIX_K = {"filings": {"recent": {
    "form": ["6-K", "6-K", "20-F", "6-K", "6-K"],
    "filingDate": ["2026-11-10", "2026-10-15", "2026-02-11", "2026-07-16", "2026-03-01"],
    "accessionNumber": ["0001-26-000005", "0001-26-000004", "0001-26-000003", "0001-26-000002", "0001-26-000001"],
    "primaryDocument": ["oct.htm", "q3.htm", "annual.htm", "q2.htm", "old.htm"],
    "primaryDocDescription": ["6-K", "6-K", "20-F", "6-K", "6-K"], "items": ["", "", "", "", ""]}}}
TODAY = date(2026, 11, 20)


def _index_url(accession: str) -> str:
    return f"{ARCHIVE}/{accession.replace('-', '')}/{accession}-index.htm"


def test_without_an_8k_the_recent_6ks_are_the_candidates_keywords_first():
    filing = earnings_release.latest_earnings_filing(SIX_K, CIK, today=TODAY)
    assert filing["form"] == "6-K" and filing["accession"] == "0001-26-000005"
    assert [c["filed"] for c in filing["candidates"]] == ["2026-11-10", "2026-10-15", "2026-07-16"]  # ≤ 150 days
    described = {"filings": {"recent": {**SIX_K["filings"]["recent"], "primaryDocDescription": [
        "6-K", "Press release: third quarter 2026 results", "20-F", "6-K", "6-K"]}}}
    assert earnings_release.latest_earnings_filing(described, CIK, today=TODAY)["filed"] == "2026-10-15"
    recent = SIX_K["filings"]["recent"]
    with_8k = {"filings": {"recent": {
        "form": ["8-K", *recent["form"]], "filingDate": ["2026-11-01", *recent["filingDate"]],
        "accessionNumber": ["0002-26-000009", *recent["accessionNumber"]], "items": ["2.02", *recent["items"]],
        "primaryDocument": ["8k.htm", *recent["primaryDocument"]],
        "primaryDocDescription": ["8-K", *recent["primaryDocDescription"]]}}}
    assert earnings_release.latest_earnings_filing(with_8k, CIK, today=TODAY)["form"] == "8-K"


def test_the_6k_exhibit_gives_the_release_and_a_monthly_revenue_report_is_skipped(monkeypatch, tmp_path):
    monthly = "<p>Foundry Co. reports October 2026 revenue of NT$367.5 billion, up 11% from September.</p>"
    pages = {
        _index_url("0001-26-000005"): _index(("6-K", "oct.htm", "6-K"),
                                             ("OCTOBER 2026 REVENUE REPORT", "ex991.htm", "EX-99.1")),
        f"{ARCHIVE}/000126000005/ex991.htm": monthly,
        _index_url("0001-26-000004"): _index(("6-K", "q3.htm", "6-K"), ("PRESS RELEASE", "ex991.htm", "EX-99.1")),
        f"{ARCHIVE}/000126000004/ex991.htm": (FIXTURES / "semicap_6k_ex991.htm").read_text(encoding="utf-8"),
    }
    client = FakeSec(pages, tmp_path)
    monkeypatch.setattr(earnings_release, "SecClient", lambda email: client)
    filing = earnings_release.latest_earnings_filing(SIX_K, CIK, today=TODAY)
    release = earnings_release.fetch_earnings_release(filing, "contact@example.com")
    assert release["form"] == "6-K" and release["filed"] == "2026-10-15"
    assert release["title"] == "Lithoworks reports €7.5 billion total net sales and €2.1 billion net income in Q3 2026"
    assert "between €9.2 billion and €9.8 billion" in release["text"]
    assert "Rule 13a-16" not in release["text"] and "Form 20-F" not in release["text"]  # the 6-K cover page
    assert "forward-looking" not in release["text"]
    block = release_block(release)
    assert block.startswith("[S1] The company's EARNINGS RELEASE (SEC 6-K, 2026-10-15)")
    assert report_sources([], release, None)[0]["title"].startswith("[S1] Earnings release (SEC 6-K, 2026-10-15)")


def test_a_release_in_the_main_document_is_found_among_routine_6ks(monkeypatch, tmp_path):
    """TSMC: every 6-K is described "6-K", routine ones (dividends, month-end) come first by date, the financial
    statements have an exhibit but are not a release, and the release itself is the main document."""
    recent = {"form": ["6-K"] * 4, "filingDate": ["2026-11-25", "2026-11-13", "2026-11-10", "2026-10-15"],
              "accessionNumber": ["0003-26-000004", "0003-26-000003", "0003-26-000002", "0003-26-000001"],
              "primaryDocument": ["fdy-dividendadjustment.htm", "fdy-fs6k.htm", "fdy-revenue20261110.htm",
                                  "fdy-20261015x6k.htm"], "primaryDocDescription": ["6-K"] * 4, "items": [""] * 4}
    filing = earnings_release.latest_earnings_filing({"filings": {"recent": recent}}, CIK, today=TODAY)
    assert [c["filed"] for c in filing["candidates"]] == ["2026-11-13", "2026-10-15"]  # routine names skipped
    statements = ("<p>Consolidated Financial Statements for the Three Months Ended September 30, 2026</p>"
                  + "<p>We have reviewed the accompanying consolidated balance sheets of the company.</p>" * 9)  # ≥ 80 words
    release = "<p>Foundry Co. Reports Third Quarter EPS of NT$17.44</p>" + (
        "<p>Foundry Co. today announced consolidated revenue of NT$989.92 billion, net income of NT$452.30 "
        "billion and diluted earnings per share of NT$17.44 for the third quarter ended September 30, 2026, "
        "with a gross margin of 59.5%.</p>") * 3
    pages = {_index_url("0003-26-000003"): _index(("6-K", "fdy-fs6k.htm", "6-K"), ("EX-99.1", "q3fs.htm", "EX-99.1")),
             f"{ARCHIVE}/000326000003/q3fs.htm": statements,
             _index_url("0003-26-000001"): _index(("6-K", "fdy-20261015x6k.htm", "6-K")),
             f"{ARCHIVE}/000326000001/fdy-20261015x6k.htm": release}
    monkeypatch.setattr(earnings_release, "SecClient", lambda email: FakeSec(pages, tmp_path))
    found = earnings_release.fetch_earnings_release(filing, "contact@example.com")
    assert found["filed"] == "2026-10-15" and found["title"] == "Foundry Co. Reports Third Quarter EPS of NT$17.44"
    assert not earnings_release.looks_like_results("Board approves quarterly dividend for the third quarter", "")


# ── (b) ifrs-full XBRL: quarterly series in the currency of the filing ─────────

def _fact(start, end, val, filed="2026-10-16"):
    return {"start": start, "end": end, "val": val, "filed": filed}


IFRS_FACTS = {"facts": {"ifrs-full": {
    "Revenue": {"units": {
        "EUR": [_fact("2026-01-01", "2026-03-31", 7.7e9), _fact("2026-04-01", "2026-06-30", 7.7e9),
                _fact("2026-07-01", "2026-09-30", 7.5e9), _fact("2025-01-01", "2025-09-30", 20.5e9),
                _fact("2025-01-01", "2025-12-31", 28.3e9, "2026-02-11")],
        "USD": [_fact("2026-07-01", "2026-09-30", 8.7e9)]}},  # a convenience translation, never merged
    "CashFlowsFromUsedInOperatingActivities": {"units": {"EUR": [
        _fact("2026-01-01", "2026-03-31", 0.6e9), _fact("2026-01-01", "2026-06-30", 1.4e9)]}},
    "DilutedEarningsLossPerShare": {"units": {"EUR/shares": [_fact("2026-07-01", "2026-09-30", 5.48)]}},
    "GrossProfit": {"units": {"EUR": [_fact("2026-07-01", "2026-09-30", 3.87e9)]}},
}}}


def test_ifrs_full_facts_give_the_quarterly_series_in_their_own_currency():
    assert sec_edgar.reporting_basis(IFRS_FACTS) == ("ifrs-full", "EUR")
    series = sec_edgar.extract_quarterly(IFRS_FACTS, 12, "ifrs-full", "EUR")
    assert series["revenue"][FQ(2026, 3)] == 7.5e9  # the EUR fact, not the USD translation
    assert series["revenue"][FQ(2025, 4)] == pytest.approx(7.8e9)  # 12M − 9M
    assert series["ocf"][FQ(2026, 2)] == pytest.approx(0.8e9)  # 6M − 3M
    assert series["eps_diluted"][FQ(2026, 3)] == 5.48 and series["gross_profit"][FQ(2026, 3)] == 3.87e9


def test_fetch_sec_data_tags_the_taxonomy_and_the_currency(monkeypatch, tmp_path):
    class Client(FakeSec):
        def cik_for(self, symbol):
            return CIK

        def submissions(self, cik, max_age_hours=None):
            return {"filings": {"recent": {}}}

        def company_facts(self, cik, not_before=None):
            return IFRS_FACTS

    monkeypatch.setattr(sec_edgar, "SecClient", lambda email: Client({}, tmp_path))
    sec = sec_edgar.fetch_sec_data("LITH", "contact@example.com", 12)
    assert (sec["taxonomy"], sec["currency"]) == ("ifrs-full", "EUR") and sec["series"]["revenue"]
    assert sec["filing_text"] is None  # no periodic report in the index: nothing more is asked


# ── (c) the 10-K text: MD&A drivers, backlog and the server life ───────────────

def test_the_10k_gives_the_drivers_the_backlog_and_the_server_life(tmp_path):
    client = FakeSec({TENK_URL: (FIXTURES / "cloud_10k.htm").read_text(encoding="utf-8")}, tmp_path)
    assert latest_periodic_filing(SUBMISSIONS, CIK)["url"] == TENK_URL
    result = fetch_latest_mda_and_notes(SUBMISSIONS, CIK, client)
    assert (result["form"], result["period"], result["filed"]) == ("10-K", "2026-06-30", "2026-07-30")
    text = result["text"]
    assert text.startswith("10-K for the period ended 2026-06-30, filed 2026-07-30")
    assert "Revenue increased 15% or $36.6 billion" in text  # inline XBRL tags do not split the sentence
    assert "Intelligent Cloud revenue increased $21.4 billion or 20%" in text
    assert "capital expenditures to increase" in text and "$94.6 billion" in text
    assert "weather" not in text  # no figure
    assert "hypothetical market risk" not in text  # outside the MD&A (Item 7A)
    assert "$368 billion" in text and "remaining performance obligations" in text
    life = result["useful_life"]
    servers = [e for e in life["entries"] if e["category"] == "servers"]
    assert [(e["low"], e["high"]) for e in servers] == [(5.0, 6.0)] and "5 to 6 years" in servers[0]["text"]
    assert life["server_life_years"] == 6.0
    centres = [e for e in life["entries"] if e["category"] == "data_centers"]
    assert [(e["low"], e["high"]) for e in centres] == [(25.0, 25.0)]  # the table row; not "the next two years"
    assert result["words"] == len(text.split()) <= 900
    assert (tmp_path / "filings_text" / "0000950170-26-000090.json").exists()
    again = FakeSec({}, tmp_path)  # a filed report never changes: read from disk, no request
    assert fetch_latest_mda_and_notes(SUBMISSIONS, CIK, again) == result and again.asked == []


def test_a_10q_without_the_note_takes_the_server_life_of_the_latest_10k(tmp_path):
    tenq_url = f"{ARCHIVE}/000095017026000120/cloud-20260930.htm"
    submissions = {"filings": {"recent": {
        "form": ["10-Q", "10-K"], "filingDate": ["2026-10-28", "2026-07-30"],
        "accessionNumber": ["0000950170-26-000120", "0000950170-26-000090"],
        "primaryDocument": ["cloud-20260930.htm", "cloud-20260630.htm"], "reportDate": ["2026-09-30", "2026-06-30"]}}}
    tenq = """<p>Item 2. Management's Discussion and Analysis of Financial Condition and Results of Operations</p>
    <p>Microsoft Cloud revenue increased 30% to $63.9 billion, driven by Azure.</p><p>Item 3. Market risk</p>"""
    client = FakeSec({tenq_url: tenq, TENK_URL: (FIXTURES / "cloud_10k.htm").read_text(encoding="utf-8")}, tmp_path)
    result = fetch_latest_mda_and_notes(submissions, CIK, client)
    assert result["form"] == "10-Q" and "Microsoft Cloud revenue increased 30% to $63.9 billion" in result["text"]
    life = result["useful_life"]
    assert (life["server_life_years"], life["form"], life["filed"]) == (6.0, "10-K", "2026-07-30")
    assert "[from the 10-K filed 2026-07-30]" in result["text"]
    assert builder._disclosed_life(result)["form"] == "10-K"


def test_a_changed_life_and_lives_in_words_and_the_20f_review():
    html = """<html><body><p>Item 2. Management's Discussion and Analysis of Financial Condition and Results of
    Operations</p><p>Revenue grew 355% to $146 million, driven by demand for AI infrastructure.</p>
    <p>Item 3. Quantitative and Qualitative Disclosures About Market Risk</p>
    <p>In January 2026 we reviewed the useful lives of our servers and network equipment and changed the estimated
    useful life from four years to five years, which reduced depreciation by $12 million in the quarter.</p>
    <p>Computer equipment is depreciated over two to six years.</p></body></html>"""
    filing = {"form": "10-Q", "filed": "2026-11-05", "period": "2026-09-30", "accession": "x", "url": "u"}
    result = extract_filing_text(html, filing)
    servers = {(e["low"], e["high"], e.get("changed_from")) for e in result["useful_life"]["entries"]}
    assert servers == {(5.0, 5.0, 4.0), (2.0, 6.0, None)}
    assert result["useful_life"]["server_life_years"] == 5.0  # the declared change is the newest policy
    assert "Revenue grew 355% to $146 million" in result["text"]
    twenty_f = """<p>Item 5. Operating and Financial Review and Prospects</p>
    <p>Net revenue increased 31.6% to NT$3,809 billion, driven by strong demand for 3-nanometer technologies.</p>
    <p>Item 6. Directors, Senior Management and Employees</p>"""
    assert "NT$3,809 billion" in extract_filing_text(twenty_f, {**filing, "form": "20-F"})["text"]


def test_the_disclosed_life_completes_the_scenario_and_the_table_wins_when_it_has_the_company():
    from tests.test_capex_depreciation import _statements

    unknown = capex_depreciation(*_statements(), symbol="XYZ")
    disclosure = {"server_life_years": 5.0, "form": "10-K", "filed": "2026-07-30",
                  "entries": [{"category": "servers", "low": 5.0, "high": 5.0, "text": "servers, 5 years"}]}
    known = with_disclosed_life(unknown, disclosure)
    assert known["scenario"]["company_life_years"] == 5.0 and known["scenario"]["company_life_known"]
    assert known["scenario"]["life_source"] == "10-K 2026-07-30"
    expected = capex_depreciation(*_statements(), symbol="AMZN")["scenario"]  # AMZN: 5 years in the table
    assert known["scenario"]["realistic"] == expected["realistic"]
    assert known["scenario"]["upper_bound"] == expected["upper_bound"]
    assert unknown["scenario"]["company_life_years"] == 6.0  # the input is not changed
    msft = with_disclosed_life(capex_depreciation(*_statements(), symbol="MSFT"), disclosure, "MSFT")
    assert msft["scenario"]["company_life_years"] == 6.0 and "life_disclosure_differs" in msft["flags"]
    assert msft["disclosed_life"]["years"] == 5.0
    assert with_disclosed_life({"available": False}, disclosure) == {"available": False}
    assert with_disclosed_life(unknown, None) is unknown


# ── (d) a EUR or TWD series is never mixed with dollar figures ─────────────────

def test_a_dollar_filer_reads_only_its_dollar_facts():
    facts = {"facts": {"us-gaap": {"Revenues": {"units": {
        "USD": [_fact("2026-07-01", "2026-09-30", 10e9)], "EUR": [_fact("2026-07-01", "2026-09-30", 9e9)]}}}}}
    assert sec_edgar.reporting_basis(facts) == ("us-gaap", "USD")
    assert sec_edgar.extract_quarterly(facts, 12)["revenue"] == {FQ(2026, 3): 10e9}


def test_sec_series_in_another_currency_are_not_merged_into_the_yfinance_figures():
    from tests.test_analysis import _market

    q3 = FQ(2026, 3)
    eur = {"series": {"revenue": {q3: 99e9}}, "currency": "EUR", "taxonomy": "ifrs-full"}
    market = _market()
    market["profile"] = {**market["profile"], "currency": "USD"}
    assert sec_series_for(market, eur) == {}
    ind = assemble_indicators(market, eur)
    revenue = {p["q"]: p for p in ind["charts"]["revenue"]["points"]}
    assert revenue["Q3 FY26"]["actual"] == 29.6e9 and ind["currency"] == "USD" and ind["sec_currency_skipped"] == "EUR"
    same = assemble_indicators({**market, "profile": {**market["profile"], "currency": "EUR"}}, eur)
    assert {p["q"]: p for p in same["charts"]["revenue"]["points"]}["Q3 FY26"]["actual"] == 99e9
    assert same["currency"] == "EUR" and same["charts"]["revenue"]["currency"] == "EUR"
    legacy = assemble_indicators(market, {"series": {"revenue": {q3: 31e9}}})  # no tag: a us-gaap dollar series
    assert {p["q"]: p for p in legacy["charts"]["revenue"]["points"]}["Q3 FY26"]["actual"] == 31e9


# ── [S2] in the report, the web research and the figure check ─────────────────

FILING = {"form": "10-K", "filed": "2026-07-30", "period": "2026-06-30", "accession": "0000950170-26-000090",
          "url": TENK_URL, "words": 40, "text": "10-K for the period ended 2026-06-30, filed 2026-07-30\n"
          "Remaining performance obligations / backlog:\n- RPO was $368 billion as of June 30, 2026.",
          "useful_life": {"server_life_years": 6.0, "entries": []}}


def test_the_filing_text_is_s2_in_the_prompt_and_the_sources():
    block = release_block(None, FILING)
    assert "[S2] The company's latest 10-K (SEC, period 2026-06-30, filed 2026-07-30)" in block
    assert "$368 billion" in block and "earnings release is not available" in block
    sources = report_sources([], None, None, FILING)
    assert sources == [{"title": "[S2] 10-K (SEC, period 2026-06-30, filed 2026-07-30): management's discussion "
                                 "and notes", "uri": TENK_URL}]


def test_generate_analysis_passes_s2_to_the_writer_and_counts_its_figures(monkeypatch):
    from app.core.config import Settings
    from app.services.analysis import report_writer
    from tests.test_report import REPORT_JSON, _patch_network

    _patch_network(monkeypatch)
    monkeypatch.setattr(builder, "fetch_sec_data", lambda *a: {"filing_text": FILING})
    seen = {}

    def fake_report(symbol, profile, verified, key, model, playbook=None, release=None, lang="en", filing=None):
        seen["filing"] = filing
        return {"data": REPORT_JSON, "sources": []}

    monkeypatch.setattr(report_writer, "run_report", fake_report)
    payload = builder.generate_analysis("AVGO", Settings(_env_file=None, GEMINI_API_KEY="k"))
    assert seen["filing"] is FILING
    assert 368e9 in payload["source_numbers"]  # "$368 billion": blue in the figure check
    assert payload["sec_filing"] == {"form": "10-K", "filed": "2026-07-30", "period": "2026-06-30",
                                     "url": TENK_URL, "words": 40}


def test_the_page_labels_the_currency_and_shows_the_disclosed_life(db_session):
    import json
    from datetime import datetime, timezone

    from fastapi.testclient import TestClient

    from app.db.models import CompanyAnalysis
    from app.db.session import get_db
    from app.main import app
    from app.web.charts import format_value
    from tests.test_analysis import _fake_payload, _market
    from tests.test_capex_depreciation import _statements

    assert format_value(7.5e9, "usd", "EUR") == "€7.5B" and format_value(5.48, "usd_share", "TWD") == "NT$5.48"
    assert format_value(7.5e9, "usd") == "$7.5B" and format_value(2e9, "usd", "SEK") == "SEK 2.0B"
    market = _market()
    market["profile"] = {**market["profile"], "currency": "EUR"}
    payload = {**_fake_payload(), "payload_version": 3,
               "indicators": assemble_indicators(market, {"series": {"revenue": {FQ(2026, 3): 1e12}},
                                                          "currency": "TWD"})}
    disclosure = {"server_life_years": 5.0, "form": "10-K", "filed": "2026-07-30", "entries": []}
    payload["verified_data"] = {"capex_depreciation": with_disclosed_life(
        capex_depreciation(*_statements(), symbol="XYZ"), disclosure)}
    db_session.add(CompanyAnalysis(symbol="AVGO", created_at=datetime.now(tz=timezone.utc), status="ok",
                                   payload_json=json.dumps(payload, default=str)))
    db_session.commit()
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        page = TestClient(app).get("/analiza/AVGO").text
    finally:
        app.dependency_overrides.clear()
    assert "The SEC figures of this company are in TWD and the charts in EUR" in page
    assert "€29.6B" in page and "$29.6B" not in page  # the revenue bars: euros, never dollars
    assert "Server life in the newest filing (10-K 2026-07-30, property and equipment note): 5 years." in page


def test_the_newest_declared_change_wins_over_an_older_one_written_later():
    from app.services.analysis.sec_filings_text import useful_lives

    note = ["Effective January 1, 2025 we changed our estimate of the useful lives of a subset of our servers and "
            "networking equipment from six years to five years.",
            "(1)Effective January 1, 2024, we changed our estimate of the useful lives for our servers from five to six "
            "years, and effective January 1, 2025, we changed it for a subset of our servers and networking equipment "
            "from six to five years."]
    lives = useful_lives(note)
    assert lives["server_life_years"] == 5.0
    assert {(e["changed_from"], e["effective_year"]) for e in lives["entries"]} == {(6.0, 2025), (5.0, 2024)}


def test_a_paragraph_laid_out_line_by_line_stays_one_sentence():
    from app.services.analysis.sec_filings_text import document_lines

    html = ("<div>Our net revenue in 2025 increased by 31.6% from 2024, mainly due to a</div>"
            "<div>favorable product mix.</div><div>Liquidity and Capital Resources</div><div>Cash rose.</div>")
    assert document_lines(html) == ["Our net revenue in 2025 increased by 31.6% from 2024, mainly due to a favorable "
                                    "product mix.", "Liquidity and Capital Resources", "Cash rose."]
