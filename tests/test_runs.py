"""Background analysis runs (queue, progress, cancel, resume, recovery), local-model streaming with time budgets,
and the daily Gemini request counter."""

from __future__ import annotations

import json
import time
from datetime import date, datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db import kv
from app.db.models import AnalysisRun, AnalysisRunStage, CompanyAnalysis
from app.services import gemini_client, gemini_quota, local_llm
from app.services.analysis import builder, runs, web_research
from app.services.analysis import progress as stages
from app.services.analysis.progress import Cancelled
from app.services.analysis.sectors import get_playbook


# ── Local-model streaming ────────────────────────────────────────────────────

def _sse(chunks: list[dict]) -> list[bytes]:
    return [f"data: {json.dumps(c)}\n\n".encode() for c in chunks] + [b"data: [DONE]\n\n"]


def _delta(content=None, reasoning=None, tool_calls=None, finish=None) -> dict:
    delta = {}
    if content is not None:
        delta["content"] = content
    if reasoning is not None:
        delta["reasoning_content"] = reasoning
    if tool_calls is not None:
        delta["tool_calls"] = tool_calls
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


def _mock_stream(monkeypatch, handler):
    real_client = httpx.Client
    monkeypatch.setattr(local_llm.httpx, "Client",
                        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))


def test_stream_assembles_content_tool_calls_and_usage(monkeypatch):
    sent = {}

    def handler(request):
        sent.update(json.loads(request.content))
        chunks = [_delta(reasoning="thinking"), _delta(content='{"a": '), _delta(content="1}"),
                  _delta(tool_calls=[{"index": 0, "id": "c1", "function": {"name": "search_web", "arguments": '{"q'}}]),
                  _delta(tool_calls=[{"index": 0, "function": {"arguments": 'uery": "x"}'}}], finish="tool_calls"),
                  {"choices": [], "usage": {"prompt_tokens": 50, "completion_tokens": 5}}]
        return httpx.Response(200, content=iter(_sse(chunks)))

    _mock_stream(monkeypatch, handler)
    seen = []
    result = local_llm.chat("http://lm", "m", [{"role": "user", "content": "hi"}], stream=True,
                            on_tokens=lambda n, speed, tail: seen.append((n, tail)))
    assert sent["stream"] is True and sent["stream_options"] == {"include_usage": True}
    assert result["message"]["content"] == '{"a": 1}'
    assert result["message"]["tool_calls"] == [
        {"id": "c1", "type": "function", "function": {"name": "search_web", "arguments": '{"query": "x"}'}}]
    assert result["finish_reason"] == "tool_calls" and result["usage"]["prompt_tokens"] == 50
    assert seen[-1] == (5, '{"a": 1}')  # final progress: 5 token chunks, the text tail


def test_stream_stops_when_cancelled(monkeypatch):
    def handler(request):
        return httpx.Response(200, content=iter(_sse([_delta(content=str(i)) for i in range(50)])))

    _mock_stream(monkeypatch, handler)
    asked = {"n": 0}

    def should_stop():
        asked["n"] += 1
        return asked["n"] > 5

    with pytest.raises(local_llm.LocalLLMCancelled):
        local_llm.chat("http://lm", "m", [], should_stop=should_stop)


def test_stream_deadline_keeps_partial_text(monkeypatch):
    def slow_chunks():
        for chunk in _sse([_delta(content=f"part{i} ") for i in range(20)]):
            time.sleep(0.05)
            yield chunk

    _mock_stream(monkeypatch, lambda request: httpx.Response(200, content=slow_chunks()))
    with pytest.raises(local_llm.LocalLLMTimeout) as info:
        local_llm.chat("http://lm", "m", [], deadline=time.monotonic() + 0.3)
    assert info.value.partial.startswith("part0 ") and "part19" not in info.value.partial


def test_stream_unsupported_falls_back_to_plain_request(monkeypatch):
    _mock_stream(monkeypatch, lambda request: httpx.Response(400, text="'stream' is not supported"))

    class Plain:
        status_code = 200

        @staticmethod
        def json():
            return {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}], "usage": {}}

    monkeypatch.setattr(local_llm.httpx, "post", lambda *a, **k: Plain())
    assert local_llm.chat("http://lm", "m", [], stream=True)["message"]["content"] == "ok"


def test_repair_partial_json():
    assert local_llm.repair_partial_json('{"verdict": {"valuation": {"rating": "fair"') == {
        "verdict": {"valuation": {"rating": "fair"}}}
    assert local_llm.repair_partial_json("") is None


# ── Time budgets in the web research and the report ──────────────────────────

def _engines():
    def search(query, limit, preferred=()):
        return [{"title": "Result", "url": "https://www.reuters.com/a", "domain": "reuters.com",
                 "snippet": "Revenue rose 20%"}]

    def news(query, days, limit, preferred=()):
        return []

    def reader(url, max_chars):
        return {"url": url, "title": "t", "text": "x", "chars": 1}

    return search, news, reader


def test_web_research_out_of_time_still_writes_notes(monkeypatch):
    sent = []

    def fake_chat(base_url, model, messages, **kwargs):
        sent.append(kwargs)
        if kwargs.get("schema"):
            return {"message": {"content": json.dumps({"findings": [
                {"theme": "AI demand", "fact": "Revenue rose 20%", "source": "W1"}], "gaps": []})}, "usage": {}}
        raise local_llm.LocalLLMTimeout("budget", partial="")

    monkeypatch.setattr(local_llm, "chat", fake_chat)
    search, news, reader = _engines()
    deadline = time.monotonic() + 3600
    result = web_research.run_web_research(
        symbol="AVGO", name="Broadcom", playbook=get_playbook("ai_chips"), release=None, base_url="u", model="m",
        today=date(2026, 11, 15), search=search, news=news, reader=reader, deadline=deadline, stream=True)
    assert result["truncated"] is True and result["notes"][0]["fact"] == "Revenue rose 20%"
    # the search turn ends before the deadline (time is kept for the notes); the notes get the full budget
    assert sent[0]["deadline"] < deadline and sent[-1]["deadline"] == deadline and sent[0]["stream"] is True


def test_web_research_recovers_notes_cut_short(monkeypatch):
    def fake_chat(base_url, model, messages, **kwargs):
        if kwargs.get("schema"):
            raise local_llm.LocalLLMTimeout(
                "budget", partial='{"findings": [{"theme": "AI demand", "fact": "Revenue rose 20%", "source": "W1"}, {"th')
        return {"message": {"content": "DONE"}, "usage": {}}

    monkeypatch.setattr(local_llm, "chat", fake_chat)
    search, news, reader = _engines()
    result = web_research.run_web_research(
        symbol="AVGO", name="Broadcom", playbook=get_playbook("ai_chips"), release=None, base_url="u", model="m",
        search=search, news=news, reader=reader, deadline=time.monotonic() + 3600)
    assert result["truncated"] is True and len(result["notes"]) == 1


def test_local_report_keeps_a_usable_partial_answer(monkeypatch):
    from tests.test_report import REPORT_JSON

    full = json.dumps(REPORT_JSON)
    cut = full[: full.index('"catalysts"')] if '"catalysts"' in full else full[: int(len(full) * 0.9)]

    def fake_chat_json(*args, **kwargs):
        raise local_llm.LocalLLMTimeout("budget", partial=cut)

    monkeypatch.setattr(local_llm, "chat_json", fake_chat_json)
    from app.services.analysis.report import run_report_local

    result = run_report_local("AVGO", {"name": "Broadcom"}, {}, [], "u", "m", deadline=time.monotonic() + 1)
    assert result["partial"] is True and result["provider"] == "local"

    def hopeless(*args, **kwargs):
        raise local_llm.LocalLLMTimeout("budget", partial='{"verdict": {')

    monkeypatch.setattr(local_llm, "chat_json", hopeless)
    with pytest.raises(local_llm.LocalLLMTimeout):
        run_report_local("AVGO", {"name": "Broadcom"}, {}, [], "u", "m")


# ── The run queue ────────────────────────────────────────────────────────────

def _payload(symbol="AVGO", report=True):
    return {"symbol": symbol, "generated_at": datetime.now(tz=timezone.utc).isoformat(),
            "report": {"rezumat": "ok"} if report else None, "research_error": None, "report_error": None}


def _settings(**overrides):
    return Settings(_env_file=None, **overrides)


@pytest.fixture()
def queue(monkeypatch):
    q = runs.RunQueue(settings_factory=lambda: _settings())
    q.inline = True
    monkeypatch.setattr(runs, "QUEUE", q)
    return q


def test_run_saves_analysis_and_progress(db_session, queue, monkeypatch):
    def fake_generate(symbol, settings, cached_research=None, options=None, progress=None):
        progress.stage(stages.COLLECT, "running")
        progress.stage(stages.COLLECT, "done")
        progress.tokens(stages.REPORT, 120, 4.2, "...the report text")
        return _payload(symbol)

    monkeypatch.setattr(builder, "generate_analysis", fake_generate)
    run = runs.start_run(db_session, "AVGO", builder.ReportOptions(provider="local"))
    db_session.expire_all()
    run = db_session.get(AnalysisRun, run.id)
    assert run.status == "done" and run.analysis_id is not None and run.finished_at is not None
    assert json.loads(run.options_json)["provider"] == "local" and json.loads(run.options_json)["lang"] == "en"
    view = runs.run_view(db_session, run)
    names = [s["name"] for s in view["stages"]]
    assert names == ["collect", "report", "save"] and view["stages"][1]["tps"] == 4.2
    assert view["active"] is False and view["resumable"] is False
    assert db_session.get(CompanyAnalysis, run.analysis_id).symbol == "AVGO"


def test_partial_outcomes():
    assert runs.run_outcome(_payload()) == "done"
    assert runs.run_outcome(_payload(report=False)) == "done_partial"
    assert runs.run_outcome({**_payload(), "report_partial": True}) == "done_partial"
    assert runs.run_outcome({**_payload(), "web_research": {"truncated": True}}) == "done_partial"


def test_cancel_during_run(db_session, queue, monkeypatch):
    def fake_generate(symbol, settings, cached_research=None, options=None, progress=None):
        progress.cancel_event.set()  # as if the Cancel button was pressed now
        progress.check()
        return _payload(symbol)

    monkeypatch.setattr(builder, "generate_analysis", fake_generate)
    run = runs.start_run(db_session, "AVGO")
    db_session.expire_all()
    assert db_session.get(AnalysisRun, run.id).status == "cancelled"
    assert db_session.query(CompanyAnalysis).count() == 0


def test_cancel_queued_run(db_session, queue):
    run = AnalysisRun(symbol="AVGO", status="queued", options_json="{}", created_at=datetime.now(tz=timezone.utc))
    db_session.add(run)
    db_session.commit()
    assert queue.cancel(run.id, db_session.get_bind()) == "cancelled"
    queue.submit(run.id, db_session.get_bind())  # the worker skips it: no longer queued
    db_session.expire_all()
    assert db_session.get(AnalysisRun, run.id).status == "cancelled"


def test_resume_reuses_finished_stages(db_session, queue, monkeypatch):
    attempts = []

    def fake_generate(symbol, settings, cached_research=None, options=None, progress=None):
        attempts.append(progress.saved(stages.WEB))
        if len(attempts) == 1:
            progress.save(stages.WEB, {"notes": [{"fapt": "x"}]}, 300)
            raise RuntimeError("LM Studio crashed")
        return _payload(symbol)

    monkeypatch.setattr(builder, "generate_analysis", fake_generate)
    run = runs.start_run(db_session, "AVGO")
    db_session.expire_all()
    run = db_session.get(AnalysisRun, run.id)
    assert run.status == "failed" and "crashed" in run.error and runs.run_view(db_session, run)["resumable"]
    run = runs.resume_run(db_session, run)
    db_session.expire_all()
    run = db_session.get(AnalysisRun, run.id)
    assert attempts == [None, {"notes": [{"fapt": "x"}]}]
    assert run.status == "done" and run.error is None
    assert runs.run_view(db_session, run)["attempt"] == 2


def test_staged_reuses_saved_output():
    class Saved(stages.Progress):
        def __init__(self):
            self.events = []

        def saved(self, name):
            return {"data": 1} if name == stages.RESEARCH else None

        def stage(self, name, status, detail=None):
            self.events.append((name, status))

    progress = Saved()
    assert builder._staged(progress, stages.RESEARCH, lambda: pytest.fail("must not run")) == {"data": 1}
    assert progress.events == [(stages.RESEARCH, "reused")]


def test_recover_interrupts_running_and_requeues_queued(db_session, queue, monkeypatch):
    monkeypatch.setattr(builder, "generate_analysis", lambda symbol, settings, **_: _payload(symbol))
    now = datetime.now(tz=timezone.utc)
    rows = {status: AnalysisRun(symbol=s, status=status, options_json="{}", created_at=now)
            for status, s in (("running", "AAA"), ("cancelling", "BBB"), ("queued", "CCC"))}
    db_session.add_all(rows.values())
    db_session.commit()
    assert queue.recover(db_session.get_bind()) == 1
    db_session.expire_all()
    assert db_session.get(AnalysisRun, rows["running"].id).status == "interrupted"
    assert db_session.get(AnalysisRun, rows["running"].id).error == runs.INTERRUPTED_MESSAGE
    assert db_session.get(AnalysisRun, rows["cancelling"].id).status == "cancelled"
    assert db_session.get(AnalysisRun, rows["queued"].id).status == "done"


def test_shutdown_marks_running_run_interrupted(db_session, queue, monkeypatch):
    def fake_generate(symbol, settings, cached_research=None, options=None, progress=None):
        queue.shutdown()  # the app stops while this run is in progress
        progress.check()
        return _payload(symbol)

    monkeypatch.setattr(builder, "generate_analysis", fake_generate)
    run = runs.start_run(db_session, "AVGO")
    db_session.expire_all()
    run = db_session.get(AnalysisRun, run.id)
    assert run.status == "interrupted" and run.error == runs.INTERRUPTED_MESSAGE


def test_start_run_returns_the_active_one(db_session, queue):
    run = AnalysisRun(symbol="AVGO", status="running", options_json="{}", created_at=datetime.now(tz=timezone.utc))
    db_session.add(run)
    db_session.commit()
    assert runs.start_run(db_session, "AVGO").id == run.id


def test_deadlines_follow_the_budgets():
    context = runs.RunContext(1, _settings(ANALYSIS_WEB_BUDGET_MIN=20, ANALYSIS_REPORT_BUDGET_MIN=90,
                                           ANALYSIS_TOTAL_BUDGET_MIN=60), lambda: None, None)
    now = time.monotonic()
    assert 19 * 60 < context.deadline(stages.WEB) - now <= 20 * 60 + 1
    assert 59 * 60 < context.deadline(stages.REPORT) - now <= 60 * 60 + 1  # capped by the total budget
    assert context.deadline(stages.COLLECT) - now <= 60 * 60 + 1
    unlimited = runs.RunContext(1, _settings(ANALYSIS_TOTAL_BUDGET_MIN=0, ANALYSIS_WEB_BUDGET_MIN=0), lambda: None, None)
    assert unlimited.deadline(stages.WEB) is None


# ── Routes ───────────────────────────────────────────────────────────────────

@pytest.fixture()
def client(db_session, queue):
    from app.db.session import get_db
    from app.main import app

    def _override():
        yield db_session

    app.dependency_overrides[get_db] = _override
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_run_endpoints(client, db_session, monkeypatch):
    assert client.get("/api/analiza/AVGO/run").json() == {"status": "none"}
    assert client.post("/api/analiza/AVGO/run/cancel").status_code == 404
    assert client.post("/api/analiza/AVGO/run/resume").status_code == 404
    outcomes = iter([RuntimeError("yfinance is down"), None])

    def fake_generate(symbol, settings, cached_research=None, options=None, progress=None):
        error = next(outcomes)
        if error:
            raise error
        return _payload(symbol)

    monkeypatch.setattr(builder, "generate_analysis", fake_generate)
    failed = client.post("/api/analiza/AVGO?force=true")
    assert failed.status_code == 422 and failed.json()["error"] == "yfinance is down"
    status = client.get("/api/analiza/AVGO/run").json()
    assert status["status"] == "failed" and status["resumable"] is True
    page = client.get("/analiza/AVGO").text
    assert 'id="an-run"' in page and '"status": "failed"' in page  # the page offers Resume
    resumed = client.post(f"/api/analiza/AVGO/run/resume?id={status['id']}").json()
    assert resumed["status"] == "done" and resumed["analysis_id"]
    assert client.get(f"/api/analiza/AVGO/run?id={status['id']}").json()["status"] == "done"


def test_page_shows_partial_report_notice(client, db_session, monkeypatch):
    from tests.test_analysis import _fake_payload
    from tests.test_report import REPORT_JSON
    from app.services.analysis.report import normalize_report

    payload = {**_fake_payload(), "report": normalize_report(REPORT_JSON), "report_partial": True,
               "web_research": {"notes": [], "sources": [], "log": [], "truncated": True, "error": None}}
    db_session.add(CompanyAnalysis(symbol="AVGO", created_at=datetime.now(tz=timezone.utc), status="ok",
                                   payload_json=json.dumps(payload)))
    db_session.commit()
    page = client.get("/analiza/AVGO").text
    assert "ran out of its time budget while writing" in page
    assert "The web research ran out of its time budget" in page


# ── The daily Gemini counter ─────────────────────────────────────────────────

def test_gemini_counter_counts_and_blocks_at_the_limit(db_session, monkeypatch):
    calls = []

    class Answer:
        def __init__(self, status):
            self.status_code = status

        def json(self):
            return {"candidates": []}

    statuses = iter([200, 200])
    monkeypatch.setattr(gemini_client.httpx, "post", lambda *a, **k: calls.append(1) or Answer(next(statuses)))
    from sqlalchemy.orm import Session

    gemini_quota.install(session_factory=lambda: Session(bind=db_session.get_bind()),
                         settings_factory=lambda: _settings(GEMINI_DAILY_LIMIT=2))
    try:
        gemini_client.generate("m", "k", {})
        gemini_client.generate("m", "k", {})
        assert gemini_quota.used_today(db_session) == 2
        with pytest.raises(gemini_client.GeminiQuotaError) as info:
            gemini_client.generate("m", "k", {})
        assert "counted by the app" in str(info.value) and len(calls) == 2  # blocked before sending
        status = gemini_quota.status(db_session, _settings(GEMINI_DAILY_LIMIT=2, GEMINI_API_KEY="k"))
        assert status["used"] == 2 and status["remaining"] == 0 and status["reached"] is True
    finally:
        gemini_quota.uninstall()


def test_gemini_day_follows_pacific_time():
    # 07:30 UTC on 22 Nov is still 21 Nov in California
    assert gemini_quota.pacific_day(datetime(2026, 11, 22, 7, 30, tzinfo=timezone.utc)) == "2026-11-21"
    assert gemini_quota.pacific_day(datetime(2026, 11, 22, 9, 30, tzinfo=timezone.utc)) == "2026-11-22"
    assert 0 < gemini_quota.resets_in_hours(datetime(2026, 11, 22, 7, 30, tzinfo=timezone.utc)) <= 24
