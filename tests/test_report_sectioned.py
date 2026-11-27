"""The local report in 3 passes (WP-06, ADR-3) and the LLMProvider abstraction (ADR-4). No LM Studio, no Gemini:
a fake provider records every conversation it is sent."""

from __future__ import annotations

import json

import pytest

from app.services import local_llm
from app.services.analysis import report_sectioned
from app.services.analysis.progress import Progress
from app.services.analysis.report import _schema_for_news, normalize_report
from app.services.analysis.schema import AXES, REPORT_KEYS
from app.services.llm_provider import GeminiProvider, LLMProvider, LocalOpenAIProvider, to_gemini_schema
from tests.test_report import REPORT_JSON

ANSWERS = {  # what the model answers to each pass (the fields it is asked for)
    "fundamentals": [{"text": "P/E forward 18.8 vs. peers 27.5", "evidence": "pe_forward"}] * 4,
    "discrepancies": [],
    "sector": [{"theme": "AI demand", "finding": "AI revenue +63%", "evidence": "[S1]"}],
    "catalysts": [{"date": "2026-11-05", "text": "Contract", "effect": "positive", "source": "1"}],
    "strengths": [{"title": "Margins", "detail": "Gross margin 77.7%", "evidence": "gross_margin_ttm_pct"}] * 3,
    "risks": [{"title": "Concentration", "detail": "Top clients", "evidence": "[1]", "signal": "share of top 5"}] * 3,
    "sources": [{"n": "1", "title": "Earnings", "publication": "Reuters", "date": "2026-11-05"}],
    "verdict": {"valuation": {"rating": "fair", "reason": "P/E 18.8"}, "momentum": {"rating": "positive",
                "reason": "beats"}, "confidence": {"rating": "high", "reason": "complete"}},
    "summary": "Fair valuation; strong momentum.",
    "watch": [{"indicator": "Gross margin", "threshold": "below 70%", "when": "Q1 FY27",
               "predicate": {"metric_key": "gross_margin_ttm_pct", "operator": "<", "value": 70, "unit": "%",
                             "period": "latest"}}] * 3,
}
SCHEMA = _schema_for_news(1, ["S1"], None)


class FakeProvider:
    name, model_id = "local", "fake/model"

    def __init__(self, fail_at: int | None = None, error: Exception | None = None) -> None:
        self.calls: list[dict] = []
        self.fail_at, self.error = fail_at, error

    def is_available(self) -> bool:
        return True

    def chat_json(self, messages, schema, *, name="answer", reasoning="none", max_tokens=4096, temperature=0.2):
        self.calls.append({"messages": json.loads(json.dumps(messages)), "schema": schema, "name": name,
                           "reasoning": reasoning, "max_tokens": max_tokens})
        if self.fail_at == len(self.calls):
            raise self.error
        return {"data": {k: ANSWERS[k] for k in schema["properties"]}, "usage": {"completion_tokens": 100},
                "speed": 4.2}


class FakeProgress(Progress):
    def __init__(self, saved=None) -> None:
        self.store = dict(saved or {})
        self.stages: list[tuple] = []

    def saved(self, name):
        return self.store.get(name)

    def save(self, name, data, seconds=None):
        self.store[name] = json.loads(json.dumps(data))

    def stage(self, name, status, detail=None):
        self.stages.append((name, status, detail))


def test_the_fake_and_both_real_providers_satisfy_the_protocol():
    assert isinstance(FakeProvider(), LLMProvider)
    assert isinstance(LocalOpenAIProvider("http://127.0.0.1:9", "m"), LLMProvider)
    assert isinstance(GeminiProvider("k", "gemini-4-hydrogen"), LLMProvider)


# (a) three passes, one canonical v3 report
def test_three_passes_make_the_canonical_report():
    provider = FakeProvider()
    result = report_sectioned.run_sectioned(provider, "CONTEXT", SCHEMA, "medium")
    assert [c["name"] for c in provider.calls] == ["report_fundamentals", "report_sector", "report_verdict"]
    assert [c["max_tokens"] for c in provider.calls] == [4096, 5120, 2048]
    assert [c["reasoning"] for c in provider.calls] == ["medium", "medium", "low"]  # pass 3 thinks little
    assert [sorted(c["schema"]["properties"]) for c in provider.calls] == [
        ["discrepancies", "fundamentals"], ["catalysts", "risks", "sector", "sources", "strengths"],
        ["summary", "verdict", "watch"]]
    report = normalize_report(result["data"])
    assert set(REPORT_KEYS) <= set(report) and set(report["verdict"]) == set(AXES)
    assert report["verdict"]["valuation"]["rating"] == "fair" and len(report["strengths"]) == 3
    assert report["watch"][0]["predicate"]["metric_key"] == "gross_margin_ttm_pct"
    assert result["partial"] is False and result["usage"] == {"completion_tokens": 300}


# (b) the prefix is byte-for-byte the same: the KV cache of the server is reused
def test_every_pass_extends_the_same_conversation_byte_for_byte():
    provider = FakeProvider()
    report_sectioned.run_sectioned(provider, "CONTEXT " * 500, SCHEMA)
    first, second, third = (c["messages"] for c in provider.calls)
    dump = lambda messages: json.dumps(messages, ensure_ascii=False, sort_keys=True)  # noqa: E731
    assert dump(first[:2]) == dump(second[:2]) == dump(third[:2])
    assert first[0]["role"] == "system" and first[1]["content"].startswith("CONTEXT")
    assert dump(second[:len(first)]) == dump(first) and dump(third[:len(second)]) == dump(second)
    assert second[3]["role"] == "assistant" and json.loads(second[3]["content"]) == {
        "discrepancies": [], "fundamentals": ANSWERS["fundamentals"]}


# (c) a resumed run does not ask the finished passes again
def test_resume_after_a_failure_in_pass_3_reuses_passes_1_and_2():
    progress = FakeProgress()
    with pytest.raises(local_llm.LocalLLMError):
        report_sectioned.run_sectioned(FakeProvider(fail_at=3, error=local_llm.LocalLLMError("crashed")), "C",
                                       SCHEMA, progress=progress)
    assert set(progress.store) == {"report_fundamentals", "report_sector"}
    resumed = FakeProvider()
    result = report_sectioned.run_sectioned(resumed, "C", SCHEMA, progress=progress)
    assert [c["name"] for c in resumed.calls] == ["report_verdict"]
    assert [p["status"] for p in result["passes"]] == ["reused", "reused", "done"]
    # the reused answers are put back with the same bytes: the prefix of pass 3 is the one of the first attempt
    assert resumed.calls[0]["messages"][3]["content"] == report_sectioned.answer_text(progress.store[
        "report_fundamentals"])
    assert normalize_report(result["data"])["verdict"]["momentum"]["rating"] == "positive"


# (d) the time budget runs out: what is written is kept, marked partial
def test_budget_ending_in_pass_2_or_3_returns_a_partial_report():
    cut = local_llm.LocalLLMTimeout("budget", partial='{"verdict": {"valuation": {"rating": "fair", "reason": "P/E')
    result = report_sectioned.run_sectioned(FakeProvider(fail_at=3, error=cut), "C", SCHEMA)
    assert result["partial"] is True and result["data"]["strengths"] and result["data"]["verdict"]["valuation"]
    assert [p["status"] for p in result["passes"]] == ["done", "done", "partial"]
    early = report_sectioned.run_sectioned(FakeProvider(fail_at=2, error=local_llm.LocalLLMTimeout("b")), "C", SCHEMA)
    assert early["partial"] is True and early["data"]["fundamentals"] and "verdict" not in early["data"]
    with pytest.raises(local_llm.LocalLLMTimeout):  # nothing usable after pass 1: the caller decides
        report_sectioned.run_sectioned(FakeProvider(fail_at=1, error=local_llm.LocalLLMTimeout("b")), "C", SCHEMA)


def test_run_report_local_sectioned_end_to_end(monkeypatch):
    from app.services.analysis.report import run_report_local

    calls = []

    def fake_chat_json(base_url, model, prompt, schema, *, messages=None, **kwargs):
        calls.append({"messages": messages, "schema": schema, "kwargs": kwargs})
        return {"data": ANSWERS, "usage": {}, "model": model}  # the whole answer: each pass keeps its own part

    monkeypatch.setattr(local_llm, "chat_json", fake_chat_json)
    news = [{"title": "Broadcom beats", "source": "Reuters", "published": "2026-11-12", "url": "https://r/1"}]
    result = run_report_local("AVGO", {"name": "Broadcom"}, {"valuation_and_price": {"pe_forward": 18.75}}, news,
                              "http://127.0.0.1:9", "qwen", sectioned=True, deadline=None)
    assert len(calls) == 3 and result["provider"] == "local" and len(result["sectioned"]) == 3
    context = calls[0]["messages"][1]["content"]
    assert '"pe_forward":18.75' in context and "### 4. ANSWER" not in context and "metric_key" in context
    assert all(c["messages"][1]["content"] == context for c in calls)
    assert calls[0]["kwargs"]["deadline"] is None  # the stage's stream options reach every pass
    report = normalize_report(result["data"])
    assert report["verdict"]["valuation"]["rating"] == "fair" and report["fundamentals"]


def test_write_report_uses_the_sectioned_local_report_and_checkpoints_each_pass(monkeypatch):
    from app.core.config import Settings
    from app.services.analysis import report_writer

    monkeypatch.setattr(report_writer, "loaded_model", lambda *a, **k: "qwen")
    seen = {}

    def fake_local(*args, **kwargs):
        seen.update(kwargs)
        return {"data": REPORT_JSON, "sources": [], "provider": "local", "model": "qwen"}

    monkeypatch.setattr(report_writer, "run_report_local", fake_local)
    progress = FakeProgress()
    report_writer.write_report("AVGO", {}, {}, [], Settings(_env_file=None, LOCAL_LLM_WEB=False), progress=progress)
    assert seen["sectioned"] is True and seen["progress"] is progress
    report_writer.write_report("AVGO", {}, {}, [], Settings(_env_file=None, LOCAL_LLM_WEB=False,
                                                            LOCAL_LLM_SECTIONED=False))
    assert seen["sectioned"] is False


# ── GeminiProvider ───────────────────────────────────────────────────────────

def test_gemini_provider_skips_thoughts_and_converts_the_schema(monkeypatch):
    from app.services import gemini_client

    sent = {}

    def fake_generate(model, api_key, body, timeout=150.0, **kwargs):
        sent.update(model=model, key=api_key, body=body)
        return {"candidates": [{"content": {"parts": [{"text": "thinking…", "thought": True},
                                                      {"text": '{"fixes": []}'}]}}]}

    monkeypatch.setattr(gemini_client, "generate", fake_generate)
    provider = GeminiProvider("key-2", "gemini-2.5-flash")
    schema = {"type": "object", "properties": {"fixes": {"type": "array", "minItems": 1, "items": {"type": "string"}}},
              "required": ["fixes"], "additionalProperties": False}
    assert provider.chat_json("prompt", schema, temperature=0)["data"] == {"fixes": []}
    config = sent["body"]["generationConfig"]
    assert config["responseSchema"]["type"] == "OBJECT" and "additionalProperties" not in config["responseSchema"]
    assert config["responseSchema"]["properties"]["fixes"]["minItems"] == 1
    assert config["thinkingConfig"] == {"thinkingBudget": 0} and sent["key"] == "key-2"
    pro = GeminiProvider("k", "gemini-2.5-pro")  # Pro cannot switch thinking off
    assert "thinkingConfig" not in pro.generation_config(schema, 100, 0, thinking_budget=0)
    assert to_gemini_schema({"type": "string", "enum": ["a"]}) == {"type": "STRING", "enum": ["a"]}


def test_gemini_provider_uses_the_runtime_override():
    from app.core.config import Settings

    settings = Settings(_env_file=None, GEMINI_API_KEY="profile-key", GEMINI_MODEL="gemini-4-hydrogen")
    assert GeminiProvider.from_settings(settings).model_id == "gemini-4-hydrogen"
    chosen = GeminiProvider.from_settings(settings, "gemini-2.5-flash")
    assert chosen.model_id == "gemini-2.5-flash" and chosen.api_key == "profile-key"
    assert not GeminiProvider.from_settings(Settings(_env_file=None, GEMINI_API_KEY="")).is_available()
