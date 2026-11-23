"""Teste pentru /analiza — fără rețea (yfinance, SEC, Google News și Gemini sunt înlocuite)."""

import json
from datetime import date, datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import Settings
from app.db.models import CompanyAnalysis
from app.db.session import get_db
from app.main import app
from app.services import gemini_client
from app.services.analysis import builder, research
from app.services.analysis.market_data import derive_future_quarters, reported_quarter
from app.services.analysis.news import parse_google_news, rank_news
from app.services.analysis.quarters import FiscalQuarter, fiscal_quarter
from app.services.analysis.sec_edgar import extract_quarterly, quarterly_flow, recent_filings
from app.web.charts import format_value, render_bar_chart

FQ = FiscalQuarter


# ── Trimestre ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("end, fy_month, label", [
    (date(2025, 10, 31), 10, "Q4 FY25"),   # AVGO (an fiscal până la începutul lui noiembrie)
    (date(2026, 8, 2), 10, "Q3 FY26"),     # data exactă SEC pentru an de 52/53 săptămâni
    (date(2026, 9, 30), 6, "Q1 FY27"),     # MSFT
    (date(2026, 6, 27), 9, "Q3 FY26"),     # AAPL
    (date(2026, 12, 31), 12, "Q4 FY26"),   # an calendaristic
])
def test_fiscal_quarter(end, fy_month, label):
    assert fiscal_quarter(end, fy_month).label == label


def test_reported_quarter_from_announcement_date():
    assert reported_quarter(date(2026, 9, 11), 10).label == "Q3 FY26"
    assert reported_quarter(date(2026, 1, 13), 12).label == "Q4 FY25"  # bănci: raportare rapidă


# ── SEC ──────────────────────────────────────────────────────────────────────

def _fact(start, end, val, filed="2026-01-01"):
    return {"start": start, "end": end, "val": val, "filed": filed}


def test_quarterly_flow_derives_from_cumulative():
    facts = [
        _fact("2025-11-03", "2026-02-01", 100),   # Q1 (3 luni)
        _fact("2025-11-03", "2026-05-03", 250),   # 6 luni → Q2 = 150
        _fact("2025-11-03", "2026-08-02", 450),   # 9 luni → Q3 = 200
        _fact("2024-11-04", "2025-11-02", 700),   # an întreg FY25
        _fact("2024-11-04", "2025-08-03", 480),   # 9 luni FY25 → Q4 FY25 = 220
        _fact("2025-11-03", "2026-05-03", 260, filed="2026-09-01"),  # retratare ulterioară câștigă
    ]
    flow = quarterly_flow(facts, 10)
    assert flow[FQ(2026, 1)] == 100
    assert flow[FQ(2026, 2)] == 160
    assert flow[FQ(2026, 3)] == 190
    assert flow[FQ(2025, 4)] == 220


def test_extract_quarterly_gross_profit_fallback():
    facts = {"facts": {"us-gaap": {
        "Revenues": {"units": {"USD": [_fact("2026-01-01", "2026-03-31", 1000)]}},
        "CostOfRevenue": {"units": {"USD": [_fact("2026-01-01", "2026-03-31", 400)]}},
    }}}
    series = extract_quarterly(facts, 12)
    assert series["revenue"][FQ(2026, 1)] == 1000
    assert series["gross_profit"][FQ(2026, 1)] == 600


def test_recent_filings_links():
    subs = {"filings": {"recent": {
        "form": ["4", "8-K", "10-Q"], "filingDate": ["2026-09-12", "2026-09-11", "2026-09-10"],
        "accessionNumber": ["0001-26-1", "0001-26-2", "0001-26-3"],
        "primaryDocument": ["x.xml", "ex99.htm", "q3.htm"], "primaryDocDescription": ["", "8-K", "10-Q"],
        "items": ["", "2.02,9.01", ""],
    }}}
    filings = recent_filings(subs, 1730168)
    assert [f["form"] for f in filings] == ["8-K", "10-Q"]
    assert filings[0]["url"] == "https://www.sec.gov/Archives/edgar/data/1730168/0001262/ex99.htm"
    assert filings[0]["items"] == "2.02,9.01"


# ── Proiecții derivate ───────────────────────────────────────────────────────

def test_derive_future_quarters_sums_to_annual_and_grows():
    known = {FQ(2026, 1): 2.0, FQ(2026, 2): 2.4, FQ(2026, 3): 3.3, FQ(2026, 4): 3.8, FQ(2027, 1): 4.1}
    targets = [FQ(2026, 4), FQ(2027, 1), FQ(2027, 2), FQ(2027, 3)]
    derived = derive_future_quarters(known, {2027: 19.5}, targets)
    assert set(derived) == {FQ(2027, 2), FQ(2027, 3)}
    q4 = 19.5 - 4.1 - derived[FQ(2027, 2)] - derived[FQ(2027, 3)]
    assert 4.1 < derived[FQ(2027, 2)] < derived[FQ(2027, 3)] < q4


# ── Asamblare + combinare cu cercetarea web ─────────────────────────────────

def _market():
    eps_history = {
        FQ(2026, 1): {"actual": 2.05, "estimate": 2.02, "surprise_pct": 1.3},
        FQ(2026, 2): {"actual": 2.44, "estimate": 2.40, "surprise_pct": 1.7},
        FQ(2026, 3): {"actual": 3.32, "estimate": 3.24, "surprise_pct": 2.5},
    }
    return {
        "fy_end_month": 10,
        "profile": {"name": "Broadcom Inc.", "short_name": "Broadcom", "sector": "Technology"},
        "eps_history": eps_history,
        "eps_estimates": {"0q": {"avg": 3.84, "analysts": 40}, "+1q": {"avg": 4.10}, "0y": {"avg": 11.66},
                          "+1y": {"avg": 19.47}},
        "revenue_estimates": {"0q": {"avg": 34.9e9}, "+1q": {"avg": 37.0e9}, "0y": {"avg": 106e9},
                              "+1y": {"avg": 175e9}},
        "actuals": {
            "revenue": {FQ(2026, 1): 19.3e9, FQ(2026, 2): 22.2e9, FQ(2026, 3): 29.6e9},
            "gross_profit": {FQ(2026, 1): 13.2e9, FQ(2026, 2): 15.4e9, FQ(2026, 3): 20.5e9},
            "ocf": {FQ(2026, 3): 14.2e9},
        },
    }


def _points(indicators, chart):
    return {p["q"]: p for p in indicators["charts"][chart]["points"]}


def test_assemble_indicators_window_and_sources():
    ind = builder.assemble_indicators(_market(), {})
    eps = _points(ind, "eps")
    assert len(ind["quarters"]) == 12 and ind["first_future"] == "Q4 FY26"
    assert eps["Q3 FY26"]["actual"] == 3.32 and eps["Q3 FY26"]["estimate_source"] == "consens"
    assert eps["Q4 FY26"]["future"] and eps["Q4 FY26"]["estimate"] == 3.84
    assert eps["Q2 FY27"]["estimate_source"] == "derivat"
    assert _points(ind, "gross_margin")["Q3 FY26"]["actual"] == pytest.approx(20.5 / 29.6 * 100)


def test_merge_research_rules():
    ind = builder.assemble_indicators(_market(), {})
    builder.merge_research(ind, {
        "revenue_consensus": [{"quarter": "Q3 FY2026", "estimate": 29.4, "source": "cnbc.com"}],  # în miliarde
        "estimates": [
            {"quarter": "Q2 FY26", "revenue": 21.9e9, "gross_margin_pct": 69.2, "source": "reuters.com"},
            {"quarter": "Q3 FY26", "revenue": 1.0e9, "gross_margin_pct": 78.0, "source": "x"},  # implauzibile
            {"quarter": "Q2 FY27", "revenue": 41.5e9, "source": "guidance"},
        ],
        "sector_kpi": {"name": "Venituri AI", "unit": "USD",
                       "values": [{"quarter": "T3 FY26", "actual": 16.7e9, "estimate": 16.0e9, "source": "cnbc.com"}]},
    })
    rev = _points(ind, "revenue")
    assert rev["Q3 FY26"]["estimate"] == pytest.approx(29.4e9)          # scară corectată, prioritate consens țintit
    assert rev["Q3 FY26"]["surprise_pct"] == pytest.approx((29.6 - 29.4) / 29.4 * 100)
    assert rev["Q2 FY27"]["estimate_source"] == "web"                    # web înlocuiește derivarea
    assert rev["Q4 FY26"]["estimate_source"] == "consens"                # web NU înlocuiește consensul
    margin = _points(ind, "gross_margin")
    assert margin["Q2 FY26"]["surprise_pct"] == pytest.approx(22.2 and (15.4 / 22.2 * 100 - 69.2))  # în pp
    assert margin["Q3 FY26"]["estimate"] is None                         # 78% vs ~69% GAAP → altă bază, respins
    kpi = _points(ind, "sector_kpi")
    assert kpi["Q3 FY26"]["actual"] == 16.7e9 and ind["charts"]["sector_kpi"]["web_only"]
    assert all(p["actual"] is None for p in ind["charts"]["eps"]["points"] if p["future"])


@pytest.mark.parametrize("raw, label", [("Q3 FY26", "Q3 FY26"), ("T3 FY2026", "Q3 FY26"),
                                        ("FY2026 Q3", "Q3 FY26"), ("nimic", None)])
def test_canonical_label(raw, label):
    assert builder.canonical_label(raw) == label


def test_normalize_scale():
    assert builder.normalize_scale(29.4, 29.6e9) == pytest.approx(29.4e9)
    assert builder.normalize_scale(29400, 29.6e9) == pytest.approx(29.4e9)
    assert builder.normalize_scale(1.0e9, 29.6e9) is None
    assert builder.normalize_scale("x", 1.0) is None


# ── Știri ────────────────────────────────────────────────────────────────────

def test_google_news_parsing_and_ranking():
    xml = """<rss><channel>
      <item><title>Broadcom beats estimates - Reuters</title><link>https://news.google.com/a</link>
        <pubDate>Thu, 12 Nov 2026 10:00:00 GMT</pubDate><source url="https://reuters.com">Reuters</source></item>
      <item><title>Broadcom beats estimates - SomeBlog</title><link>https://news.google.com/b</link>
        <pubDate>Thu, 12 Nov 2026 11:00:00 GMT</pubDate></item>
      <item><title>Why AVGO stock moved - Random Site</title><link>https://news.google.com/c</link>
        <pubDate>Thu, 12 Nov 2026 12:00:00 GMT</pubDate></item>
    </channel></rss>"""
    items = parse_google_news(xml)
    assert items[0]["title"] == "Broadcom beats estimates" and items[0]["source"] == "Reuters"
    ranked = rank_news(items)
    assert [i["source"] for i in ranked] == ["Reuters", "Random Site"]  # duplicat eliminat, sursa majoră prima
    assert ranked[0]["tier"] == 1


def test_same_story_from_several_outlets_is_kept_once():
    from datetime import datetime, timezone

    day = datetime(2026, 11, 12, 10, tzinfo=timezone.utc)
    items = [
        {"title": "Broadcom shares rise after earnings beat", "source": "SomeBlog", "published": day},
        {"title": "Broadcom stock rises after earnings beat expectations", "source": "Reuters", "published": day},
        {"title": "Broadcom earnings preview: what to expect", "source": "CNBC", "published": day},
        {"title": "Broadcom wins OpenAI custom chip order", "source": "Bloomberg", "published": day},
    ]
    ranked = rank_news(items)
    titles = [i["title"] for i in ranked]
    # the Reuters telling wins (major source); the preview and the chip order are other stories
    assert titles.count("Broadcom shares rise after earnings beat") == 0
    assert "Broadcom stock rises after earnings beat expectations" in titles
    assert len(ranked) == 3
    assert rank_news(items, limit=2) == ranked[:2]


# ── Gemini ───────────────────────────────────────────────────────────────────

def test_grounded_call_parses_json_and_sources(monkeypatch):
    body = {"candidates": [{
        "content": {"parts": [{"text": 'Iată:\n```json\n{"risks": [{"title": "A",\n"detail": "linie\nnouă"},]}\n```'}]},
        "groundingMetadata": {"groundingChunks": [{"web": {"uri": "https://x/1", "title": "reuters.com"}}],
                              "webSearchQueries": ["avgo earnings"]},
    }]}
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(json)
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(gemini_client.httpx, "post", fake_post)
    result = research.grounded_call("prompt", "key", "gemini-2.5-flash")
    assert result["data"]["risks"][0]["detail"] == "linie\nnouă"
    assert result["sources"] == [{"title": "reuters.com", "uri": "https://x/1", "credibility": "press"}]
    assert calls[0]["tools"] == [{"google_search": {}}]
    assert calls[0]["generationConfig"]["thinkingConfig"]["thinkingBudget"] > 0


def _gemini_replies(monkeypatch, *texts, finish="STOP"):
    """Răspunsuri Gemini simulate, în ordine; întoarce lista cererilor trimise."""
    requests = []

    def fake_post(url, headers=None, json=None, timeout=None):
        requests.append(json)
        text = texts[min(len(requests), len(texts)) - 1]
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": finish}]},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(gemini_client.httpx, "post", fake_post)
    return requests


def test_grounded_call_repairs_invalid_json_locally(monkeypatch):
    broken = '```json\n{"strengths": [{"title": "Rating "Strong Buy" de la analiști", "detail": "x"}]}\n```'
    requests = _gemini_replies(monkeypatch, broken)
    result = research.grounded_call("p", "k", "gemini-2.5-flash")
    assert result["data"]["strengths"][0]["title"] == 'Rating "Strong Buy" de la analiști'
    assert len(requests) == 1  # reparat cu librăria json-repair, fără încă o cerere Gemini


def test_grounded_call_asks_gemini_only_when_local_repair_fails(monkeypatch):
    requests = _gemini_replies(monkeypatch, "{]", '{"estimates": []}')
    assert research.grounded_call("p", "k", "gemini-2.5-flash")["data"] == {"estimates": []}
    assert len(requests) == 2
    assert "tools" not in requests[1]  # repararea nu mai caută pe web
    assert requests[1]["generationConfig"]["responseMimeType"] == "application/json"


def test_grounded_call_rejects_truncated_or_missing_json(monkeypatch):
    truncated = _gemini_replies(monkeypatch, '{"estimates": [{"quarter": "Q3 FY26", "revenue": 2940', finish="MAX_TOKENS")
    with pytest.raises(RuntimeError, match="cut off"):  # nu „reparăm" cifre tăiate la jumătate
        research.grounded_call("p", "k", "gemini-2.5-flash")
    prose = _gemini_replies(monkeypatch, "Nu am găsit date publicate.")
    with pytest.raises(RuntimeError, match="without JSON"):
        research.grounded_call("p", "k", "gemini-2.5-flash")
    assert len(truncated) == len(prose) == 1  # niciun apel de reparare în plus


def test_grounded_call_reports_truncation(monkeypatch):
    body = {"candidates": [{"content": {"parts": []}, "finishReason": "MAX_TOKENS"}]}
    monkeypatch.setattr(gemini_client.httpx, "post",
                        lambda *a, **k: httpx.Response(200, json=body, request=httpx.Request("POST", "u")))
    with pytest.raises(RuntimeError, match="MAX_TOKENS"):
        research.grounded_call("p", "k", "gemini-2.5-flash")


# ── Grafice ──────────────────────────────────────────────────────────────────

def test_bar_chart_svg_colors_and_labels():
    chart = {"title": "EPS", "unit": "usd_share", "points": [
        {"q": "Q2 FY26", "future": False, "actual": 2.44, "estimate": 2.40, "estimate_source": "consens", "surprise_pct": 1.7},
        {"q": "Q3 FY26", "future": False, "actual": 3.0, "estimate": 3.24, "estimate_source": "consens", "surprise_pct": -7.4},
        {"q": "Q4 FY26", "future": True, "actual": None, "estimate": 3.84, "estimate_source": "consens", "surprise_pct": None},
    ]}
    svg = str(render_bar_chart(chart))
    assert svg.startswith("<svg") and "Q4 FY26" in svg
    assert 'fill="#16a34a">+1.7%' in svg and 'fill="#dc2626">-7.4%' in svg and 'fill="#64748b">Est.' in svg
    assert "No data" in str(render_bar_chart({"title": "x", "unit": "usd", "points": [
        {"q": "Q1", "future": False, "actual": None, "estimate": None}]}))


def test_format_value():
    assert format_value(29.59e9, "usd") == "$29.6B"
    assert format_value(-5.2e6, "usd") == "-$5.2M"
    assert format_value(3.316, "usd_share") == "$3.32"
    assert format_value(69.13, "pct") == "69.1%"


# ── Rute ─────────────────────────────────────────────────────────────────────

@pytest.fixture()
def client(db_session):
    def _override():
        yield db_session

    app.dependency_overrides[get_db] = _override
    yield TestClient(app)
    app.dependency_overrides.clear()


def _fake_payload(symbol="AVGO"):
    ind = builder.assemble_indicators(_market(), {})
    builder.merge_research(ind, {})
    return {
        "symbol": symbol, "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "profile": {"name": "Broadcom Inc.", "sector": "Technology", "price": 165.0, "market_cap": 7.7e11},
        "fy_end_month": 10, "indicators": ind,
        "risks": [{"title": "Concentrarea clienților", "detail": "Top 5 = 55%", "watch": "ponderea top 5"}],
        "strengths": [{"title": "Depășește constant consensul", "detail": "8/8 trimestre", "evidence": "EPS +2.5% Q3 FY26"}],
        "profile_points": [], "news_summary": [], "news": [], "filings": [], "sec_error": None,
        "research_sources": [], "research_queries": [], "research_error": None,
    }


def test_analysis_pages_and_generation(client, db_session, monkeypatch):
    calls = []
    monkeypatch.setattr(builder, "generate_analysis", lambda symbol, settings, **_: calls.append(symbol) or _fake_payload(symbol))
    client.cookies.set("lang", "ro")  # textele de mai jos sunt cele românești (catalogul de traduceri)

    assert client.get("/analiza").status_code == 200
    assert client.get("/analiza?symbol=avgo", follow_redirects=False).headers["location"] == "/analiza/AVGO"
    empty = client.get("/analiza/AVGO")
    assert empty.status_code == 200 and "Generează analiza" in empty.text

    first = client.post("/api/analiza/AVGO").json()  # a background run (inline in tests); no report → partial
    assert first["status"] == "done_partial" and first["analysis_id"]
    assert client.post("/api/analiza/AVGO").json()["status"] == "ok"   # din cache, fără a doua generare
    assert calls == ["AVGO"]
    client.post("/api/analiza/AVGO?force=true")
    assert calls == ["AVGO", "AVGO"]
    assert db_session.scalar(select(func.count()).select_from(CompanyAnalysis)) == 2

    page = client.get("/analiza/AVGO").text
    assert "Zone Vulnerabile și Indicatori de Risc în Viitor" in page
    assert "Concentrarea clienților" in page and "<svg" in page and "EPS ajustat" in page
    assert "Puncte Forte și Avantaje Competitive" in page and "Depășește constant consensul" in page
    assert "Dovadă: EPS +2.5% Q3 FY26" in page


def test_generation_error_is_reported(client, monkeypatch):
    def boom(symbol, settings, **_):
        raise RuntimeError("Simbolul ZZZZ nu a fost găsit pe Yahoo Finance.")

    monkeypatch.setattr(builder, "generate_analysis", boom)
    response = client.post("/api/analiza/ZZZZ")
    assert response.status_code == 422 and "nu a fost găsit" in response.json()["error"]
