"""Insideri (SEC Form 4, rezervă Yahoo) și deținători instituționali — cu cifre calculate de mână."""

from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from app.services.analysis import insiders
from app.services.analysis.holders import build_holders_view, parse_breakdown, parse_holders, summarize_holders
from app.services.analysis.insiders import (
    CODES,
    build_insider_view,
    count_label,
    fetch_insider_transactions,
    filing_rows,
    find_cluster,
    form4_filings,
    insider_signals,
    is_executive,
    parse_form4,
    parse_yahoo_transactions,
)

NOW = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)


def _tx(day, code, shares, price, ad, after, direct="D", trust=None, note=None):
    price_xml = f"<value>{price}</value>" if price is not None else ""
    nature = f'<natureOfOwnership><value>See Footnote</value><footnoteId id="{trust}"/></natureOfOwnership>' if trust else ""
    coding_note = f'<footnoteId id="{note}"/>' if note else ""
    return f"""<nonDerivativeTransaction>
      <securityTitle><value>Common Stock</value></securityTitle>
      <transactionDate><value>{day}</value></transactionDate>
      <transactionCoding><transactionFormType>4</transactionFormType><transactionCode>{code}</transactionCode>
        <equitySwapInvolved>0</equitySwapInvolved>{coding_note}</transactionCoding>
      <transactionAmounts><transactionShares><value>{shares}</value></transactionShares>
        <transactionPricePerShare>{price_xml}</transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>{ad}</value></transactionAcquiredDisposedCode></transactionAmounts>
      <postTransactionAmounts><sharesOwnedFollowingTransaction><value>{after}</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
      <ownershipNature><directOrIndirectOwnership><value>{direct}</value></directOrIndirectOwnership>{nature}</ownershipNature>
    </nonDerivativeTransaction>"""


def _holding(after, direct="D", trust=None):
    nature = f'<natureOfOwnership><value>See Footnote</value><footnoteId id="{trust}"/></natureOfOwnership>' if trust else ""
    return f"""<nonDerivativeHolding><securityTitle><value>Common Stock</value></securityTitle>
      <postTransactionAmounts><sharesOwnedFollowingTransaction><value>{after}</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
      <ownershipNature><directOrIndirectOwnership><value>{direct}</value></directOrIndirectOwnership>{nature}</ownershipNature>
    </nonDerivativeHolding>"""


def _form(owner, relation, plan_box, rows, footnotes):
    notes = "".join(f'<footnote id="{fid}">{text}</footnote>' for fid, text in footnotes.items())
    return f"""<?xml version="1.0"?>
<ownershipDocument>
  <schemaVersion>X0609</schemaVersion><documentType>4</documentType>
  <reportingOwner>
    <reportingOwnerId><rptOwnerCik>0001</rptOwnerCik><rptOwnerName>{owner}</rptOwnerName></reportingOwnerId>
    <reportingOwnerRelationship>{relation}</reportingOwnerRelationship>
  </reportingOwner>
  <aff10b5One>{plan_box}</aff10b5One>
  <nonDerivativeTable>{''.join(rows)}</nonDerivativeTable>
  <footnotes>{notes}</footnotes>
</ownershipDocument>"""


DIRECTOR = "<isDirector>1</isDirector><isOfficer>0</isOfficer><isTenPercentOwner>0</isTenPercentOwner><officerTitle></officerTitle>"
CFO = "<isDirector>0</isDirector><isOfficer>1</isOfficer><isTenPercentOwner>0</isTenPercentOwner><officerTitle>Chief Financial Officer</officerTitle>"

# Ca formularul real al lui Henry Samueli din 2026-09-23: vânzări în tranșe prin plan 10b5-1, din trusturi
# diferite (toate „See Footnote", deosebite doar de nota de subsol), plus o donație și dețineri fără tranzacții.
FORM4_PLAN = _form("SAMUELI HENRY", DIRECTOR, 1, [
    _tx("2026-09-23", "S", 22624, 354.75, "D", 29961416, "I", "F19", "F1"),
    _tx("2026-09-23", "S", 10058, 356.59, "D", 29951358, "I", "F19", "F1"),
    _tx("2026-09-23", "S", 186809, 355.40, "D", 36327861, "I", "F20", "F1"),
    _tx("2026-09-23", "G", 72474, None, "D", 36255387, "I", "F20"),
    _holding(864),
    _holding(12272030, "I", "F21"),
], {
    "F1": "The transactions reported on this Form 4 were effected pursuant to a Rule 10b5-1 trading plan adopted on December 16, 2025.",
    "F19": "Directly held by H&amp;S Investments I, L.P.",
    "F20": "Directly held by D95GT LLC.",
    "F21": "Directly held by E95GT LLC.",
})

# Bifa 10b5-1 + note de subsol: notele spun exact ce tranzacție e în plan (inclusiv o negație)
FORM4_MIXED = _form("O'Toole Amie Thuener", CFO, 1, [
    _tx("2026-03-10", "S", 1000, 300.0, "D", 9000, note="F1"),
    _tx("2026-03-12", "S", 500, 310.0, "D", 8500, note="F2"),
    _tx("2026-03-12", "F", 200, 310.0, "D", 8300),
    _tx("2026-03-15", "P", 100, 290.0, "A", 8400),
], {
    "F1": "Sold pursuant to a Rule 10b5-1 trading plan adopted on May 1, 2025.",
    "F2": "This sale was not made pursuant to a Rule 10b5-1 trading plan.",
})

FORM4_NO_PLAN = _form("Brazeal Mark David", DIRECTOR, 0, [_tx("2026-07-10", "S", 25000, 401.33, "D", 194989)], {})


def test_parse_form4_reads_owner_plan_box_and_transactions():
    doc = parse_form4(FORM4_PLAN)
    assert doc["owners"][0]["name"] == "SAMUELI HENRY" and doc["owners"][0]["director"] is True
    assert doc["plan_box"] is True and doc["has_plan_notes"] is True
    assert len(doc["transactions"]) == 4 and len(doc["holdings"]) == 2
    first = doc["transactions"][0]
    assert (first["code"], first["shares"], first["price"], first["disposed"]) == ("S", 22624.0, 354.75, True)
    assert first["plan_note"] is True and first["ownership"] == "I" and first["nature"] == "See Footnote|F19"


def test_filing_rows_groups_tranches_and_sums_trust_holdings():
    rows = filing_rows(parse_form4(FORM4_PLAN), {"filed": "2026-09-25", "url": "https://sec.example/form"})
    sale = next(r for r in rows if r["code"] == "S")
    gift = next(r for r in rows if r["code"] == "G")
    value = 22624 * 354.75 + 10058 * 356.59 + 186809 * 355.40       # 78.004.364,82
    assert sale["shares"] == 219491
    assert sale["value"] == pytest.approx(value, abs=0.01)
    assert sale["price"] == pytest.approx(value / 219491, abs=1e-3)  # prețul mediu ponderat
    assert (sale["price_low"], sale["price_high"]) == (354.75, 356.59)
    assert sale["planned"] is True and sale["kind_label"] == "Open-market sale" and sale["role"] == "Director"
    # ultima valoare pe fiecare linie: trust F19 + trust F20 (după donație) + direct + trust F21
    assert sale["holding_after"] == 29951358 + 36255387 + 864 + 12272030
    assert sale["pct_of_holding"] == pytest.approx(219491 / (78479639 + 219491) * 100, abs=0.01)  # ≈ 0,28%
    assert gift["kind"] == "gift" and gift["value"] is None and gift["planned"] is False
    assert sale["filed"] == "2026-09-25" and sale["url"] == "https://sec.example/form" and sale["source"] == "SEC"


def test_plan_footnotes_decide_per_transaction():
    rows = {(r["date"], r["code"]): r for r in filing_rows(parse_form4(FORM4_MIXED), {"filed": "2026-03-16"})}
    assert rows[("2026-03-10", "S")]["planned"] is True
    assert rows[("2026-03-12", "S")]["planned"] is False       # nota spune „not ... pursuant to a Rule 10b5-1"
    assert rows[("2026-03-15", "P")]["planned"] is False
    assert rows[("2026-03-12", "F")]["kind"] == "tax"
    buy = rows[("2026-03-15", "P")]
    assert buy["executive"] is True and buy["role"] == "Chief Financial Officer"
    assert buy["pct_of_holding"] == pytest.approx(100 / 8300 * 100, abs=0.01)  # acțiuni cumpărate / deținerea dinainte
    assert rows[("2026-03-10", "S")]["pct_of_holding"] == pytest.approx(1000 / 9400 * 100, abs=0.01)


def test_form_without_plan_box_or_notes_is_discretionary():
    (row,) = filing_rows(parse_form4(FORM4_NO_PLAN), {"filed": "2026-07-14"})
    assert row["planned"] is False and row["value"] == pytest.approx(25000 * 401.33)
    assert row["pct_of_holding"] == pytest.approx(25000 / 219989 * 100, abs=0.01)


# ── Whose shares they are: the issuer of the form (QA-3.47) ──────────────────

def _issued_by(cik: str, ticker: str) -> dict:
    issuer = f"<issuer><issuerCik>{cik}</issuerCik><issuerTradingSymbol>{ticker}</issuerTradingSymbol></issuer>"
    return parse_form4(FORM4_NO_PLAN.replace("<reportingOwner>", issuer + "<reportingOwner>", 1))


def test_parse_form4_reads_the_issuer():
    doc = _issued_by("0001730168", " avgo ")
    assert (doc["issuer_cik"], doc["issuer_symbol"]) == (1730168, "AVGO")
    for cik, ticker in (("", ""), ("n/a", " ")):
        doc = _issued_by(cik, ticker)
        assert (doc["issuer_cik"], doc["issuer_symbol"]) == (None, None)


def test_a_form_about_the_shares_of_another_company_has_no_rows():
    filing = {"filed": "2026-07-14", "cik": 1730168}
    assert filing_rows(_issued_by("0000000999", "OTHER"), filing) == []
    assert filing_rows(_issued_by("0000000999", "AVGO"), filing) == []  # the CIK decides, not the ticker
    [own] = filing_rows(_issued_by("0001730168", "AVGO.B"), filing)  # another class of its shares
    assert own["cik_verified"] is True and "issuer_symbol" not in own


def test_rows_not_checked_by_cik_say_which_ticker_the_form_names():
    [row] = filing_rows(_issued_by("0000000999", "OTHER"), {"filed": "2026-07-14"})
    assert row["issuer_symbol"] == "OTHER" and "cik_verified" not in row
    for filing in ({"filed": "2026-07-14"}, {"filed": "2026-07-14", "cik": 7}):  # a form without an issuer: as before
        [row] = filing_rows(parse_form4(FORM4_NO_PLAN), filing)
        assert row["issuer_symbol"] is None and row["shares"] == 25000


def test_form4_filings_window_limit_and_urls():
    submissions = {"filings": {"recent": {
        "form": ["4", "8-K", "4/A", "4", "4"],
        "filingDate": ["2026-11-01", "2026-10-30", "2026-10-15", "2026-06-01", "2025-10-01"],
        "accessionNumber": ["0001-26-000005", "0001-26-000004", "0001-26-000003", "0001-26-000002", "0001-25-000001"],
        "primaryDocument": ["xslF345X06/form4_a.xml", "k.htm", "xslF345X06/b.xml", "xslF345X06/form4_c.xml", "d.xml"],
    }}}
    filings, total = form4_filings(submissions, 1730168, date(2025, 11, 14), limit=1)
    assert total == 2 and len(filings) == 1                       # fără 8-K, fără 4/A, fără cel din 2025
    assert filings[0]["xml_url"] == "https://www.sec.gov/Archives/edgar/data/1730168/000126000005/form4_a.xml"
    assert filings[0]["url"].endswith("/000126000005/xslF345X06/form4_a.xml")


def test_fetch_insider_transactions_with_fake_sec(monkeypatch):
    class FakeClient:
        def __init__(self, email):
            pass

        def cik_for(self, symbol):
            return 1730168

        def submissions(self, cik, max_age_hours=None):
            return {"filings": {"recent": {
                "form": ["4", "4"], "filingDate": ["2026-09-25", "2026-03-16"],
                "accessionNumber": ["TEST-PLAN-0001", "TEST-MIXED-0001"],
                "primaryDocument": ["xslF345X06/plan.xml", "xslF345X06/mixed.xml"],
            }}}

        def get_text(self, url):
            return FORM4_PLAN if url.endswith("plan.xml") else FORM4_MIXED

    monkeypatch.setattr(insiders, "SecClient", FakeClient)
    result = fetch_insider_transactions("AVGO", "contact@example.com", now=NOW)
    assert (result["filings"], result["filings_in_window"], result["failed"]) == (2, 2, 0)
    dates = [r["date"] for r in result["transactions"]]
    assert dates == sorted(dates, reverse=True) and dates[0] == "2026-09-23" and len(dates) == 6
    assert fetch_insider_transactions("AVGO", "")["error"].startswith("SEC_CONTACT_EMAIL")


def _row(day, kind, insider, value, planned=False, pct=None, role="Officer", director=False, executive=False):
    code = {"buy": "P", "sell": "S", "award": "A"}[kind]
    return {"date": day, "filed": day, "insider": insider, "role": role, "officer": not director, "director": director,
            "ten_pct": False, "executive": executive, "code": code, "kind": kind, "kind_label": CODES[code][1],
            "disposed": kind == "sell", "shares": 100.0, "value": value, "price": value / 100, "price_low": None,
            "price_high": None, "planned": planned if kind in ("buy", "sell") else False, "ownership": "D",
            "holding_after": 1000.0, "pct_of_holding": pct, "url": None, "source": "SEC"}


ROWS = [
    _row("2026-11-01", "sell", "Director X", 2_000_000, planned=False, pct=25.0, role="Director", director=True),
    _row("2026-10-20", "buy", "A", 100_000),
    _row("2026-10-10", "buy", "B", 200_000, role="Chief Executive Officer", executive=True),
    _row("2026-10-01", "buy", "C", 50_000),
    _row("2026-09-01", "sell", "D", 1_000_000, planned=True, pct=2.0),
    _row("2026-03-01", "sell", "E", 3_000_000, planned=True),
    _row("2026-02-01", "award", "F", 0.0),
    _row("2025-06-01", "buy", "G", 999),  # mai veche de 12 luni
]


def test_insider_view_windows_cluster_and_signals(romanian):
    view = build_insider_view({"transactions": ROWS, "filings": 7, "filings_in_window": 7}, [], now=NOW)
    assert view["source"] == "SEC Form 4" and view["total_transactions"] == 7
    recent, year = view["summary"]["recent"], view["summary"]["year"]  # 90 de zile = de la 2026-08-16
    assert (recent["buys"], recent["buyers"], recent["buy_value"]) == (3, 3, 350_000)
    assert (recent["sells"], recent["sell_value"], recent["planned_sell_pct"]) == (2, 3_000_000, 33.3)
    assert (recent["discretionary_sellers"], recent["discretionary_sell_value"]) == (1, 2_000_000)
    assert recent["net_value"] == -2_650_000
    assert (year["sells"], year["sell_value"], year["planned_sell_pct"]) == (3, 6_000_000, 66.7)
    cluster = view["summary"]["cluster"]
    assert (cluster["start"], cluster["end"], cluster["insiders"]) == ("2026-10-01", "2026-10-20", ["A", "B", "C"])
    assert view["summary"]["last_buy"]["insider"] == "A"
    assert [s["insider"] for s in view["summary"]["big_sales"]] == ["Director X"]

    texts = [s["text"] for s in insider_signals(view["summary"])]
    assert texts[0].startswith("Cumpărare în grup: 3 insideri au cumpărat pe piață între 2026-10-01 și 2026-10-20 ($350.0K)")
    assert "B (Chief Executive Officer) a cumpărat pe piață pe 2026-10-10: $200.0K." in texts
    assert "Vânzări pe piață în ultimele 12 luni: $6.0M (3 insideri), din care 67% prin planuri 10b5-1 programate dinainte." in texts
    assert any(t.startswith("Vânzări fără plan 10b5-1") and t.endswith("$2.0M, 1 insider.") for t in texts)
    assert "Director X (Director) a vândut ≈25% din deținere pe 2026-11-01." in texts


def test_cluster_needs_three_distinct_insiders_within_30_days():
    rows = [_row("2026-10-01", "buy", "A", 1.0), _row("2026-10-05", "buy", "A", 1.0), _row("2026-11-05", "buy", "B", 1.0)]
    assert find_cluster(rows, "2025-11-14") is None


def test_yahoo_fallback_when_sec_unavailable():
    frame = pd.DataFrame({
        "Shares": [654241, 1000, 50000, 500],
        "Value": [250005852, 373570, 0, 0],
        "URL": ["", "", "", ""],
        "Text": ["Sale at price 377.61 - 388.17 per share.", "Purchase at price 373.57 per share.",
                 "Stock Award(Grant) at price 0.00 per share.", "Stock Gift at price 0.00 per share."],
        "Insider": ["SAMUELI HENRY", "YOU HARRY L", "O TOOLE AMIE THUENER", "DELLY GAYLA J"],
        "Position": ["Director", "Director", "Chief Financial Officer", "Director"],
        "Transaction": ["", "", "", ""],
        "Start Date": pd.to_datetime(["2026-06-24", "2026-06-11", "2026-06-15", "2026-07-10"]),
        "Ownership": ["I", "D", "D", "D"],
    })
    rows = parse_yahoo_transactions(frame)
    by_insider = {r["insider"]: r for r in rows}
    sale = by_insider["SAMUELI HENRY"]
    assert sale["kind"] == "sell" and (sale["price_low"], sale["price_high"]) == (377.61, 388.17)
    assert sale["planned"] is None and sale["source"] == "Yahoo"
    assert by_insider["YOU HARRY L"]["kind"] == "buy" and by_insider["O TOOLE AMIE THUENER"]["kind"] == "award"
    assert by_insider["O TOOLE AMIE THUENER"]["executive"] is True and by_insider["DELLY GAYLA J"]["kind"] == "gift"

    view = build_insider_view({"error": "SEC indisponibil: timeout"}, rows, now=NOW)
    assert view["source"] == "Yahoo Finance" and view["fallback_reason"] == "SEC indisponibil: timeout"
    assert view["summary"]["year"]["planned_sell_pct"] is None and view["summary"]["plan_known"] is False


def test_helpers(romanian):
    assert [count_label(n, "insider", "insideri") for n in (0, 1, 5, 19, 20, 39, 101, 120)] == [
        "0 insideri", "1 insider", "5 insideri", "19 insideri", "20 de insideri", "39 de insideri",
        "101 insideri", "120 de insideri"]
    assert is_executive("Chief Executive Officer") and is_executive("President and CEO")
    assert not is_executive("Vice President, Finance") and not is_executive("Director")


# ── Deținători instituționali ────────────────────────────────────────────────

MAJOR = pd.DataFrame({"Value": [0.0212, 0.7946, 0.81182, 6301.0]},
                     index=pd.Index(["insidersPercentHeld", "institutionsPercentHeld", "institutionsFloatPercentHeld",
                                     "institutionsCount"], name="Breakdown"))
INSTITUTIONS = pd.DataFrame({
    "Date Reported": pd.to_datetime(["2026-06-30", "2026-09-30", "2026-09-30"]),
    "Holder": ["Blackrock Inc.", "FMR, LLC", "Vanguard Capital Management LLC"],
    "pctHeld": [0.0834, 0.0267, 0.0648],
    "Shares": [398213826, 127431404, 309168582],
    "Value": [138184183649, 44219972746, 107284592659],
    "pctChange": [0.0318, -0.1173, 0.0037],
})


def test_holders_breakdown_rows_and_summary():
    assert parse_breakdown(MAJOR) == {"insiders_pct": 2.12, "institutions_pct": 79.46,
                                      "institutions_float_pct": 81.18, "institutions_count": 6301}
    rows = parse_holders(INSTITUTIONS)
    blackrock = rows[0]
    assert blackrock["date_reported"] == "2026-06-30" and blackrock["pct_held"] == 8.34 and blackrock["pct_change"] == 3.18
    assert blackrock["shares_change"] == round(398213826 - 398213826 / 1.0318)   # ≈ +12,27 mil. acțiuni
    assert [r["trend"] for r in rows] == ["up", "down", "flat"]                     # ±1% = stabil
    summary = summarize_holders(rows)
    previous = sum(r["shares"] - r["shares_change"] for r in rows)
    net = sum(r["shares_change"] for r in rows)
    assert (summary["increased"], summary["decreased"], summary["stable"]) == (1, 1, 1)
    assert summary["top_pct"] == pytest.approx(8.34 + 2.67 + 6.48)
    assert summary["net_change_pct"] == pytest.approx(net / previous * 100, abs=0.01)
    assert summary["report_dates"] == ["2026-06-30", "2026-09-30"]
    assert build_holders_view(None, None, None) == {}


def sample_sec_result() -> dict:
    """Tranzacții recente (relativ la azi) pentru testele de integrare ale builder-ului."""
    today = date.today()
    return {"transactions": [
        _row((today - timedelta(days=10)).isoformat(), "sell", "Brazeal Mark David", 10_033_225, planned=False,
             pct=11.36, role="Chief Legal Officer"),
        _row((today - timedelta(days=40)).isoformat(), "buy", "You Harry L.", 373_570, role="Director", director=True),
    ], "filings": 2, "filings_in_window": 2, "failed": 0, "coverage_from": None}
