"""Profiluri de sector, comunicatul SEC, căutarea pe internet a modelului local și alegerile din pagină."""

import json
from datetime import date

import pytest

from app.core.config import Settings
from app.services import local_llm, web_search
from app.services.analysis import builder, web_research
from app.services.analysis import report_writer
from app.services.analysis.earnings_release import excerpt_release, exhibit_url, latest_earnings_filing
from app.services.analysis.report import (
    _schema_for_news,
    local_sources_section,
    normalize_report,
    report_sources,
)
from app.services.analysis.sectors import (
    DEFAULT_PLAYBOOK,
    detect_playbook,
    get_playbook,
    resolve_playbook,
    sector_section,
    seed_queries,
)
from app.services.analysis.verify import NumberChecker, annotate, numbers_in_texts

AI_SUMMARY = "The company designs GPUs and accelerated computing platforms for data center and AI workloads."


# ── Profiluri de sector ──────────────────────────────────────────────────────

def test_detect_playbook_by_ticker_industry_and_sector():
    assert detect_playbook("NVDA", {}).key == "ai_chips"
    assert detect_playbook("MSFT", {"sector": "Technology"}).key == "ai_hyperscalers"
    semis = {"sector": "Technology", "industry": "Semiconductors"}
    assert detect_playbook("XYZ", {**semis, "summary": AI_SUMMARY}).key == "ai_chips"
    assert detect_playbook("XYZ", {**semis, "summary": "Analog chips for cars and factories."}).key == "tech"
    assert detect_playbook("XYZ", {"industry": "Semiconductor Equipment & Materials"}).key == "ai_semicap"
    assert detect_playbook("JPM2", {"sector": "Financial Services", "industry": "Banks - Diversified"}).key == "financials"
    assert detect_playbook("XYZ", {}) is DEFAULT_PLAYBOOK


def test_resolve_playbook_override():
    assert resolve_playbook("NVDA", {}, "ai_infra")[0].key == "ai_infra"
    assert resolve_playbook("NVDA", {}, "ai_infra")[1] is False
    playbook, auto = resolve_playbook("NVDA", {}, "auto")
    assert playbook.key == "ai_chips" and auto is True
    assert resolve_playbook("NVDA", {}, "inexistent")[0].key == "ai_chips"


def test_sector_section_lists_every_theme_and_queries_are_filled():
    playbook = get_playbook("ai_chips")
    text = sector_section(playbook)
    assert all(f"- {theme}:" in text for theme in playbook.themes)
    assert "SECTOR PROFILE: AI — chips" in text
    queries = seed_queries(get_playbook("ai_semicap"), "ASML", "ASML", 2026)
    assert queries[0] == "ASML outlook wafer fab equipment 2026"


# ── Comunicatul de rezultate (SEC 8-K) ───────────────────────────────────────

SUBMISSIONS = {"filings": {"recent": {
    "form": ["4", "8-K", "8-K", "10-Q"],
    "filingDate": ["2026-11-10", "2026-10-01", "2026-09-02", "2026-09-05"],
    "accessionNumber": ["0001-26-000001", "0001730168-26-000080", "0001730168-26-000076", "0001-26-000002"],
    "items": ["", "5.02", "2.02,9.01", ""],
}}}


def test_latest_earnings_filing_picks_item_202():
    filing = latest_earnings_filing(SUBMISSIONS, 1730168, today=date(2026, 11, 15))
    assert filing["filed"] == "2026-09-02"
    assert filing["index_url"].endswith("/1730168/000173016826000076/0001730168-26-000076-index.htm")
    assert latest_earnings_filing(SUBMISSIONS, 1730168, today=date(2027, 6, 1)) is None  # prea vechi


def test_exhibit_url_prefers_ex_99_1():
    index = """<table class="tableFile"><tr><th>Seq</th></tr>
      <tr><td>1</td><td>8-K</td><td><a href="/Archives/edgar/data/1/2/avgo-8k.htm">avgo-8k.htm</a></td><td>8-K</td></tr>
      <tr><td>3</td><td>Slides</td><td><a href="/Archives/edgar/data/1/2/ex992.htm">ex992.htm</a></td><td>EX-99.2</td></tr>
      <tr><td>2</td><td>Press</td><td><a href="/ix?doc=/Archives/edgar/data/1/2/ex991.htm">ex991.htm</a></td><td>EX-99.1</td></tr>
    </table>"""
    url = exhibit_url(index, "https://www.sec.gov/Archives/edgar/data/1/2/x-index.htm")
    assert url == "https://www.sec.gov/Archives/edgar/data/1/2/ex991.htm"


def test_excerpt_release_keeps_narrative_and_stops_at_conference_call():
    body = " ".join(["Demand for our custom AI accelerators continues to be very strong this quarter."] * 25)
    html = f"""<html><body><p>Broadcom Inc. Announces Third Quarter Fiscal Year 2026 Financial Results</p>
      <p>Revenue of $29.6 billion</p><table><tr><td>Net revenue</td><td>29,600</td></tr></table>
      <p>{body}</p><p>Fourth quarter revenue guidance of approximately $34.8 billion.</p>
      <p>Broadcom Inc. will host a conference call to review its financial results today.</p>
      <p>Forward-looking statements and other boilerplate text that should not be included here.</p></body></html>"""
    title, text = excerpt_release(html)
    assert title.startswith("Broadcom Inc. Announces Third Quarter")
    assert "Revenue of $29.6 billion" in text and "$34.8 billion" in text
    assert "29,600" not in text and "conference call" not in text and "boilerplate" not in text


# ── Căutare și citire ────────────────────────────────────────────────────────

def test_rank_results_drops_ads_and_prefers_sector_sources():
    rows = [
        {"url": "https://www.bing.com/aclick?ld=x", "domain": "bing.com"},
        {"url": "https://blog.example.com/nvda", "domain": "blog.example.com"},
        {"url": "https://www.nextplatform.com/a", "domain": "nextplatform.com"},
        {"url": "https://www.nextplatform.com/a#top", "domain": "nextplatform.com"},
    ]
    ranked = web_search.rank_results(rows, ("nextplatform.com",))
    assert [r["domain"] for r in ranked] == ["nextplatform.com", "blog.example.com"]


@pytest.mark.parametrize("url", ["http://localhost:1234/v1/models", "http://127.0.0.1/", "file:///C:/x.txt",
                                 "http://10.0.0.5/admin"])
def test_read_page_refuses_local_addresses(url):
    with pytest.raises(web_search.PageError):
        web_search.read_page(url)


# ── Cercetarea modelului local ───────────────────────────────────────────────

RELEASE = {"filed": "2026-09-02", "url": "https://www.sec.gov/ex991.htm", "title": "Broadcom Q3 FY26 results",
           "text": "Q3 AI semiconductor revenue of $16.7 billion grew 221% year-over-year. Fourth quarter revenue "
                   "guidance of approximately $34.8 billion.", "words": 25}


def _fake_engines(calls):
    def search(query, limit, preferred):
        calls.append(("web", query))
        n = len(calls)
        return [{"title": f"Rezultat {n}", "url": f"https://www.reuters.com/r{n}", "snippet": "AI revenue up",
                 "domain": "reuters.com", "date": None}]

    def news(query, days, limit, preferred):
        calls.append(("news", query, days))
        return [{"title": "Broadcom wins OpenAI order", "url": "https://www.cnbc.com/n1", "snippet": "10 GW",
                 "domain": "cnbc.com", "source": "CNBC", "date": "2026-11-10"}]

    def reader(url, max_chars):
        calls.append(("read", url))
        return {"url": url, "title": "Broadcom wins OpenAI order", "date": "2026-11-10",
                "text": "Broadcom will deliver 10 gigawatts of custom accelerators starting in 2026.", "chars": 80}

    return search, news, reader


def test_run_web_research_tool_loop_and_notes(monkeypatch):
    engine_calls, requests = [], []
    replies = iter([
        {"tool_calls": [{"id": "c1", "type": "function",
                         "function": {"name": "search_news", "arguments": json.dumps({"query": "Broadcom OpenAI", "days": 7})}}]},
        {"tool_calls": [{"id": "c2", "type": "function",
                         "function": {"name": "read_page", "arguments": '{"source": "W2"}'}}]},
        {"content": "DONE"},
        {"content": json.dumps({"findings": [
            {"theme": "AI demand", "fact": "AI revenue of $16.7 billion (+221%)", "source": "S1"},
            {"theme": "Customers and concentration", "fact": "10 GW contract with OpenAI", "source": "W2"}],
            "gaps": ["Capacity and supply"]})},
    ])

    def fake_chat(base_url, model, messages, **kwargs):
        requests.append({"messages": [dict(m) for m in messages], **kwargs})
        return {"message": next(replies), "finish_reason": "stop", "usage": {"prompt_tokens": 100, "completion_tokens": 10}}

    monkeypatch.setattr(local_llm, "chat", fake_chat)
    search, news, reader = _fake_engines(engine_calls)
    result = web_research.run_web_research(
        symbol="AVGO", name="Broadcom", playbook=get_playbook("ai_chips"), release=RELEASE,
        base_url="http://localhost:1234", model="qwen", max_calls=4, today=date(2026, 11, 15),
        search=search, news=news, reader=reader)

    # 3 căutări standard rulate de cod (a doua ca știri), apoi uneltele cerute de model
    assert [c[0] for c in engine_calls] == ["web", "news", "web", "news", "read"]
    assert engine_calls[3] == ("news", "Broadcom OpenAI", 7) and engine_calls[4] == ("read", "https://www.cnbc.com/n1")
    system = requests[0]["messages"][0]["content"]
    assert "Today is 2026-11-15" in system and "Capacity and supply" in system
    user = requests[0]["messages"][1]["content"]
    assert "[S1] ✓ The earnings release of 2026-09-02" in user and "$34.8 billion" in user  # comunicatul întreg
    assert "[W1] ✓ Rezultat 1 (reuters.com)" in user  # sursă de încredere pentru profil
    assert requests[0]["tools"] and requests[0]["reasoning"] == "low"
    schema = requests[-1]["schema"]["properties"]["findings"]["items"]["properties"]
    assert schema["source"]["enum"] == ["S1", "W1", "W2", "W3"] and "AI demand" in schema["theme"]["enum"]
    assert "Write the texts in English" in requests[-1]["messages"][-1]["content"]
    assert result["notes"][1] == {"theme": "Customers and concentration", "fact": "10 GW contract with OpenAI", "source": "W2"}
    assert result["gaps"] == ["Capacity and supply"] and result["calls"] == 2
    page = next(s for s in result["sources"] if s["id"] == "W2")  # știrea găsită de două ori are un singur id
    assert page["kind"] == "pagina" and page["read"] is True and "text" not in page
    assert [e["tool"] for e in result["log"] if not e.get("seed")] == ["search_news", "read_page"]
    assert any("10 gigawatts" in t for t in result["texts"])


def test_run_web_research_respects_call_limit(monkeypatch):
    call = {"id": "c", "type": "function", "function": {"name": "cauta_web", "arguments": '{"query": "x"}'}}
    sent = []

    def fake_chat(base_url, model, messages, **kwargs):
        sent.append(kwargs)
        if kwargs.get("schema"):
            return {"message": {"content": '{"findings": [], "gaps": []}'}, "usage": {}}
        return {"message": {"tool_calls": [call, call]}, "usage": {}}  # cere mereu încă două căutări

    monkeypatch.setattr(local_llm, "chat", fake_chat)
    engine_calls = []
    search, news, reader = _fake_engines(engine_calls)
    result = web_research.run_web_research(
        symbol="AVGO", name="Broadcom", playbook=get_playbook("ai_chips"), release=None, base_url="u", model="m",
        max_calls=3, search=search, news=news, reader=reader)
    assert len([c for c in engine_calls if c[0] == "web"]) == 2 + 3  # 2 standard pe web + limita de 3
    assert result["calls"] == 3 and sent[-1].get("schema")


def _assert_tool_protocol(messages):
    """What a strict chat template (Qwen, llama.cpp, OpenAI) requires: right after an assistant message with tool
    calls, one `tool` message for each of them, and never two assistant messages in a row."""
    for i, message in enumerate(messages):
        following = messages[i + 1:]
        if message["role"] == "assistant" and following:
            assert following[0]["role"] != "assistant"
        calls = message.get("tool_calls") or []
        answers = following[:len(calls)]
        assert [m["role"] for m in answers] == ["tool"] * len(calls)
        assert sorted(m["tool_call_id"] for m in answers) == sorted(c["id"] for c in calls)


def test_tool_calls_left_open_by_the_time_budget_are_answered_before_the_notes(monkeypatch):
    """D-03: the search time ends after the first of three tools; the other two must still get a `tool` answer."""
    clock = {"now": 1000.0}
    monkeypatch.setattr(web_research.time, "monotonic", lambda: clock["now"])
    call = lambda n: {"id": f"c{n}", "type": "function",  # noqa: E731
                      "function": {"name": "search_web", "arguments": json.dumps({"query": f"query {n}"})}}
    sent = []

    def fake_chat(base_url, model, messages, **kwargs):
        sent.append({"messages": [dict(m) for m in messages], **kwargs})
        if kwargs.get("schema"):
            return {"message": {"content": '{"findings": [], "gaps": []}'}, "usage": {}}
        return {"message": {"content": "", "tool_calls": [call(1), call(2), call(3)]}, "usage": {}}

    monkeypatch.setattr(local_llm, "chat", fake_chat)
    engine_calls = []
    search, news, reader = _fake_engines(engine_calls)

    def slow_search(query, limit, preferred):
        if query.startswith("query"):
            clock["now"] += 3500  # one slow search uses up the search time (3600 s minus the notes' reserve)
        return search(query, limit, preferred)

    result = web_research.run_web_research(
        symbol="AVGO", name="Broadcom", playbook=get_playbook("ai_chips"), release=None, base_url="u", model="m",
        max_calls=6, search=slow_search, news=news, reader=reader, deadline=clock["now"] + 3600)
    assert result["truncated"] is True and result["calls"] == 1
    assert [q for kind, q, *_ in engine_calls if q.startswith("query")] == ["query 1"]
    assert len(sent) == 2 and sent[-1]["schema"]
    notes_messages = sent[-1]["messages"]
    _assert_tool_protocol(notes_messages)
    assert [m["content"] for m in notes_messages[-3:-1]] == [web_research.TOOL_NOT_RUN] * 2
    assert notes_messages[-1]["role"] == "user"


@pytest.mark.parametrize("answered", [0, 1, 2])
def test_answer_open_tool_calls(answered):
    calls = [{"id": "a", "function": {"name": "search_web"}}, {"id": "b", "function": {"name": "read_page"}}]
    messages = [{"role": "user", "content": "x"}, {"role": "assistant", "content": "", "tool_calls": calls},
                *({"role": "tool", "tool_call_id": c["id"], "content": "result"} for c in calls[:answered])]
    closed = local_llm.answer_open_tool_calls(messages, "Stopped")
    assert closed[:len(messages)] == messages and len(messages) == 2 + answered  # the input list is not modified
    _assert_tool_protocol([*closed, {"role": "user", "content": "notes"}])
    assert [m["content"] for m in closed[2:]] == ["result"] * answered + ["Stopped"] * (2 - answered)


def test_answer_open_tool_calls_without_ids_or_with_repeated_ids():
    twice = {"id": "c", "function": {"name": "search_web"}}
    messages = [{"role": "assistant", "content": "", "tool_calls": [twice, twice]},
                {"role": "tool", "tool_call_id": "c", "content": "result"}]
    assert len(local_llm.answer_open_tool_calls(messages, "Stopped")) == 3  # one answer is still missing
    no_ids = [{"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "read_page"}}, {}]}]
    assert [m["tool_call_id"] for m in local_llm.answer_open_tool_calls(no_ids, "Stopped")[1:]] == ["read_page", "call"]
    for untouched in ([], [{"role": "user", "content": "x"}], [{"role": "assistant", "content": "DONE"}]):
        assert local_llm.answer_open_tool_calls(untouched, "Stopped") == untouched


# ── Raportul cu sursele noi ──────────────────────────────────────────────────

WEB = {"notes": [{"theme": "Cererea AI", "fact": "Venituri AI 16,7 mld. USD", "source": "S1"},
                 {"theme": "Clienți și concentrare", "fact": "Contract de 10 GW", "source": "W4"}],
       "gaps": ["Capacitate și aprovizionare"],
       "sources": [{"id": "S1", "title": "Comunicat", "url": RELEASE["url"], "domain": "sec.gov", "date": "2026-09-02"},
                   {"id": "W4", "title": "Broadcom wins OpenAI order", "url": "https://www.cnbc.com/n1",
                    "domain": "cnbc.com", "source": "CNBC", "date": "2026-11-10"}]}


def test_local_sources_section_with_web_notes_and_release():
    news = [{"title": "Broadcom shares fall", "source": "Reuters", "published": "2026-11-13", "url": "https://r/1"}]
    text = local_sources_section(news, RELEASE, WEB)
    assert "[S1] The company's EARNINGS RELEASE (SEC 8-K, 2026-09-02)" in text
    assert "- [W4] Clienți și concentrare: Contract de 10 GW (CNBC, 2026-11-10)" in text
    assert "Themes with nothing found: Capacitate și aprovizionare" in text and "[1] 2026-11-13 · Reuters" in text
    assert "You have no internet access" in local_sources_section(news, None, None)
    links = report_sources(news, RELEASE, WEB)
    assert [link["title"][:4] for link in links] == ["[S1]", "[W4]", "[1] "]


def test_local_schema_allows_cited_sources_and_profile_themes():
    playbook = get_playbook("ai_software")
    schema = _schema_for_news(2, ["W4", "S1"], playbook)
    assert schema["properties"]["catalysts"]["items"]["properties"]["source"]["enum"] == \
        ["1", "2", "W4", "S1", "analyst_price_targets"]
    sector = schema["properties"]["sector"]
    assert sector["minItems"] == sector["maxItems"] == len(playbook.themes)
    assert sector["items"]["properties"]["theme"]["enum"] == playbook.themes


def test_normalize_report_keeps_sector_section():
    report = normalize_report({"verdict": {}, "sector": [
        {"tema": "Cererea AI", "constatare": "Venituri AI 16,7 mld. USD, +221% an/an", "dovada": "[S1]"}]})
    assert report["sector"] == [{"theme": "Cererea AI", "finding": "Venituri AI 16,7 mld. USD, +221% an/an",
                                 "evidence": "[S1]"}]


def test_numbers_from_sources_are_marked_separately():
    sourced = NumberChecker(numbers_in_texts([RELEASE["text"]]))
    markup, stats = annotate("AI: 16,7 mld. USD (+221%), ghidaj 34,8 mld.; P/E 18,8; altceva 77,7",
                             NumberChecker([18.75]), sourced)
    assert stats == {"ok": 1, "calc": 0, "src": 3, "flag": 1, "sign": 0} and 'class="num-src"' in str(markup)


# ── Alegerea furnizorului și a căutării ──────────────────────────────────────

def test_report_options_parse():
    options = builder.ReportOptions.parse("Local", "0", "AI_Chips")
    assert options == builder.ReportOptions(provider="local", web=False, sector="ai_chips")
    assert builder.ReportOptions.parse("altceva", None, "").provider is None
    assert builder.ReportOptions.parse(None, "1").web is True


def _local_only(monkeypatch, web_fails=False):
    seen = {}
    monkeypatch.setattr(report_writer, "loaded_model", lambda *a, **k: "qwen")

    def fake_research(**kwargs):
        seen["research"] = kwargs
        if web_fails:
            raise RuntimeError("motorul de căutare a refuzat")
        return WEB

    def fake_local(*args, **kwargs):
        seen["local"] = kwargs
        return {"data": {}, "sources": [], "provider": "local", "model": "qwen"}

    monkeypatch.setattr(report_writer, "run_web_research", fake_research)
    monkeypatch.setattr(report_writer, "run_report_local", fake_local)
    return seen


def test_write_report_runs_web_research_for_local_model(monkeypatch):
    seen = _local_only(monkeypatch)
    settings = Settings(_env_file=None, LOCAL_LLM_WEB_MAX_CALLS=4)
    playbook = get_playbook("ai_chips")
    result = builder.write_report("AVGO", {"name": "Broadcom Inc."}, {}, [], settings,
                                  builder.ReportOptions(provider="local"), playbook, RELEASE)
    assert seen["research"]["name"] == "Broadcom" and seen["research"]["max_calls"] == 4
    assert seen["research"]["playbook"] is playbook and seen["research"]["release"] is RELEASE
    assert seen["local"]["web"] is WEB and result["web"] is WEB and result["web_error"] is None

    seen = _local_only(monkeypatch)
    builder.write_report("AVGO", {}, {}, [], settings, builder.ReportOptions(provider="local", web=False))
    assert "research" not in seen and seen["local"]["web"] is None


def test_write_report_continues_without_web_when_search_fails(monkeypatch):
    seen = _local_only(monkeypatch, web_fails=True)
    result = builder.write_report("AVGO", {}, {}, [], Settings(_env_file=None), builder.ReportOptions(provider="local"))
    assert seen["local"]["web"] is None and "a refuzat" in result["web_error"]


def test_generate_endpoint_passes_choices(db_session, monkeypatch):
    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import app
    from app.web.routes import analysis as routes

    captured = {}

    def fake_generate(symbol, settings, cached_research=None, options=None, progress=None):
        captured.update(symbol=symbol, options=options)
        raise RuntimeError("stop here")

    def _override():
        yield db_session

    monkeypatch.setattr(builder, "generate_analysis", fake_generate)
    app.dependency_overrides[get_db] = _override
    try:
        response = TestClient(app).post("/api/analiza/avgo?force=true&provider=gemini&web=0&sector=ai_chips")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 422 and response.json()["error"] == "stop here"
    # the language of the request is fixed in the options (the worker thread does not see the request)
    assert captured["symbol"] == "AVGO"
    assert captured["options"] == builder.ReportOptions(provider="gemini", web=False, sector="ai_chips", lang="en")
    assert routes.runs.latest_run(db_session, "AVGO").status == "failed"


def test_page_shows_controls_sector_and_web_research(db_session, monkeypatch):
    from datetime import datetime, timezone

    from tests.test_report import REPORT_JSON, _page, _patch_network, _store

    _patch_network(monkeypatch)
    monkeypatch.setattr(report_writer, "loaded_model", lambda *a, **k: "qwen/qwen3.8-27b")
    monkeypatch.setattr(report_writer, "run_web_research", lambda **k: {**WEB, "log": [
        {"tool": "cauta_web", "args": "Broadcom data center revenue guidance", "results": 4, "seed": True},
        {"tool": "cauta_stiri", "args": "Broadcom OpenAI", "results": 6}], "calls": 1, "seconds": 300,
        "usage": {}, "texts": ["Broadcom expects $10.5 billion of custom accelerator orders"]})
    report = {**REPORT_JSON, "sector": [{"tema": "Cererea AI", "constatare": "Contract de 10 GW cu OpenAI",
                                         "dovada": "[W4]"}]}
    monkeypatch.setattr(report_writer, "run_report_local", lambda *a, **k: {
        "data": report, "sources": [], "provider": "local", "model": "qwen/qwen3.8-27b"})
    payload = builder.generate_analysis("AVGO", Settings(_env_file=None), options=builder.ReportOptions(provider="local"))
    assert payload["sector_profile"] == {"key": "ai_chips", "label": "AI — chips (accelerators, networking, memory)",
                                         "auto": True, "ai": True}
    assert payload["report_lang"] == "en"
    assert payload["web_research"]["calls"] == 1 and "texts" not in payload["web_research"]
    assert 10.5e9 in payload["source_numbers"]  # cifrele din textele surselor, pentru verificarea „din surse"
    assert payload["report_options"] == {"provider": "local", "web": None, "sector": None, "lang": "en"}
    _store(db_session, payload, datetime.now(tz=timezone.utc))
    page = _page(db_session, "/analiza/AVGO")
    assert "Raportul îl scrie" in page and 'id="an-sector"' in page and "Automat — AI — cipuri" in page
    assert "Analiză de sector — AI — cipuri" in page and "Contract de" in page
    assert "Cercetarea modelului local pe internet (1 căutări proprii" in page
    assert "după 1 căutări proprii pe internet" in page and "Broadcom OpenAI" in page


def test_snippet_date_and_trusted_company_site(monkeypatch):
    assert web_search.snippet_date("Oct 12, 2026 · Data center revenue") == ("2026-10-12", "Data center revenue")
    assert web_search.snippet_date("fără dată") == (None, "fără dată")
    book, log = web_research.SourceBook(), []
    search, news, reader = _fake_engines([])

    def ir_search(query, limit, preferred):
        return [{"title": "NVIDIA outlook", "url": "https://investor.nvidia.com/q3", "snippet": "", "domain":
                 "investor.nvidia.com"}, {"title": "Blog", "url": "https://blog.example/x", "snippet": "",
                                          "domain": "blog.example"}]

    tools = web_research._Tools(book, get_playbook("ai_chips"), log, ir_search, news, reader, "nvidia.com")
    output = tools.run("cauta_web", {"query": "NVIDIA outlook"})
    assert "[W1] ✓ NVIDIA outlook" in output and "[W2] Blog" in output


def test_web_research_is_kept_when_local_report_times_out(monkeypatch):
    from tests.test_report import _patch_network

    _patch_network(monkeypatch)
    monkeypatch.setattr(report_writer, "loaded_model", lambda *a, **k: "qwen")
    monkeypatch.setattr(report_writer, "run_web_research", lambda **k: {**WEB, "log": [], "calls": 2, "seconds": 1080,
                                                                    "usage": {}, "texts": []})

    def timeout(*a, **k):
        raise local_llm.LocalLLMError("Modelul local nu a terminat în 3600 s (LOCAL_LLM_TIMEOUT)")

    monkeypatch.setattr(report_writer, "run_report_local", timeout)
    payload = builder.generate_analysis("AVGO", Settings(_env_file=None), options=builder.ReportOptions(provider="local"))
    assert payload["report"] is None and "3600 s" in payload["report_error"]
    assert payload["web_research"]["calls"] == 2 and len(payload["web_research"]["notes"]) == 2


def test_relevant_excerpt_keeps_the_lede_and_the_paragraphs_with_figures():
    from app.services.analysis.web_research import relevant_excerpt

    filler = "Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor. " * 6
    page = "\n".join([
        "Broadcom expects AI revenue to double next year, the company said on Thursday.",
        filler, filler,
        "AI semiconductor revenue reached $16.7 billion in the quarter, up 221% year over year.",
        filler,
        "The company guided fiscal 2027 AI revenue to roughly $115 billion.",
        filler,
    ])
    excerpt = relevant_excerpt(page, {"semiconductor", "guided", "revenue"}, limit=400)
    assert len(excerpt) <= 400 and excerpt.startswith("Broadcom expects AI revenue")
    assert "$16.7 billion" in excerpt and "Lorem ipsum" not in excerpt and "…" in excerpt
    assert relevant_excerpt("short page", set(), limit=400) == "short page"


def test_page_reader_uses_the_disk_cache_unless_disabled(tmp_path):
    from app.services import web_search

    assert builder._page_reader(Settings(_env_file=None, PAGE_CACHE_DAYS=0)) is web_search.read_page
    reader = builder._page_reader(Settings(_env_file=None, PAGE_CACHE_DIR=str(tmp_path), PAGE_CACHE_DAYS=7))
    assert reader is not web_search.read_page and callable(reader)


def test_read_page_from_the_cache_is_marked_in_the_log(monkeypatch):
    replies = iter([
        {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": "read_page",
                                                                       "arguments": '{"source": "W1"}'}}]},
        {"content": "DONE"},
        {"content": json.dumps({"findings": [], "gaps": []})},
    ])
    monkeypatch.setattr(local_llm, "chat", lambda *a, **k: {"message": next(replies), "finish_reason": "stop",
                                                            "usage": {}})
    calls = []
    search, news, _reader = _fake_engines(calls)

    def cached_reader(url, max_chars):
        return {"url": url, "title": "Cached page", "date": None, "text": "Revenue rose 20% to $5 billion.",
                "chars": 31, "cached": True}

    result = web_research.run_web_research(
        symbol="AVGO", name="Broadcom", playbook=get_playbook("ai_chips"), release=None,
        base_url="http://localhost:1234", model="qwen", max_calls=2, today=date(2026, 11, 15),
        search=search, news=news, reader=cached_reader)
    read = [e for e in result["log"] if e["tool"] == "read_page"]
    assert read and read[0]["cached"] is True


def test_pages_read_in_earlier_turns_are_compacted(monkeypatch):
    """WP-06 (F-10): the full text of a page stays in the conversation for one turn only."""
    long_text = " ".join(f"Sentence {i} says revenue grew {i}% to ${i}.1 billion in the quarter." for i in range(80))
    read = lambda ref: {"id": "c" + ref, "type": "function",  # noqa: E731
                        "function": {"name": "read_page", "arguments": json.dumps({"source": ref})}}
    replies = iter([{"tool_calls": [read("W1")]}, {"tool_calls": [read("W2")]}, {"content": "DONE"},
                    {"content": json.dumps({"findings": [], "gaps": []})}])
    sent = []

    def fake_chat(base_url, model, messages, **kwargs):
        sent.append([dict(m) for m in messages])
        return {"message": next(replies), "finish_reason": "stop", "usage": {}}

    def reader(url, max_chars):
        return {"url": url, "title": "Page", "date": "2026-11-10", "text": long_text, "chars": len(long_text)}

    monkeypatch.setattr(local_llm, "chat", fake_chat)
    search, news, _ = _fake_engines([])
    web_research.run_web_research(symbol="AVGO", name="Broadcom", playbook=get_playbook("ai_chips"), release=None,
                                  base_url="http://localhost:1234", model="qwen", max_calls=4,
                                  today=date(2026, 11, 15), search=search, news=news, reader=reader)
    pages = lambda messages: [m["content"] for m in messages if m.get("role") == "tool"]  # noqa: E731
    second_call, third_call = pages(sent[1]), pages(sent[2])
    assert len(second_call[0]) > 2000  # W1, read in the previous turn: still whole for the turn after it
    first_page, latest_page = third_call
    assert len(first_page) <= web_research.COMPACT_CHARS + 120 and "already read" in first_page
    assert first_page.startswith("[W1]") and "revenue grew" in first_page  # the header and lines with figures
    assert len(latest_page) > 2000  # the page of the latest turn is whole


def test_compact_page_keeps_the_header_and_sentences_with_figures():
    page = "[W4] Title (reuters.com, 2026-11-10)\nNo figures here. Revenue rose 12% to $4.1 billion. Margins hold."
    compact = web_research.compact_page(page)
    assert compact.splitlines()[0] == "[W4] Title (reuters.com, 2026-11-10)"
    assert "Revenue rose 12% to $4.1 billion." in compact and "No figures here" not in compact
