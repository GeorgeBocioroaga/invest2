"""Modelul local (LM Studio): detectare, cerere cu schemă JSON, alegerea modelului pentru raport."""

from datetime import datetime, timezone

import httpx
import pytest

from app.core.config import Settings
from app.services import local_llm
from app.services.analysis import builder
from app.services.analysis import report_writer
from app.services.analysis.report import LOCAL_REPORT_SCHEMA, run_report_local

MODELS = {"data": [
    {"id": "text-embedding-nomic", "type": "embeddings", "state": "loaded"},
    {"id": "cydonia-24b", "type": "llm", "state": "not-loaded"},
    {"id": "qwen/qwen3.8-27b", "type": "vlm", "state": "loaded", "loaded_context_length": 16384},
]}


def test_loaded_model_picks_loaded_chat_model(monkeypatch):
    def fake_get(url, timeout=None):
        assert url == "http://localhost:1234/api/v0/models"
        return httpx.Response(200, json=MODELS, request=httpx.Request("GET", url))

    monkeypatch.setattr(local_llm.httpx, "get", fake_get)
    assert local_llm.loaded_model("http://localhost:1234/v1") == "qwen/qwen3.8-27b"
    assert local_llm.loaded_model("http://localhost:1234", "qwen/qwen3.8-27b") == "qwen/qwen3.8-27b"
    assert local_llm.loaded_model("http://localhost:1234", "cydonia-24b") is None  # descărcat, dar neîncărcat


def test_loaded_model_when_server_is_down(monkeypatch):
    def refused(url, timeout=None):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(local_llm.httpx, "get", refused)
    assert local_llm.loaded_model("http://localhost:1234") is None


def test_report_schema_for_local_model():
    schema = local_llm.to_json_schema({"type": "OBJECT", "properties": {
        "a": {"type": "ARRAY", "items": {"type": "STRING", "enum": ["x"]}}}})
    assert schema == {"type": "object", "properties": {"a": {"type": "array", "items": {"type": "string", "enum": ["x"]}}}}
    props = LOCAL_REPORT_SCHEMA["properties"]
    assert props["strengths"]["minItems"] == props["strengths"]["maxItems"] == 3
    assert props["verdict"]["properties"]["valuation"]["properties"]["rating"]["enum"] == ["cheap", "fair", "expensive"]


def _post(content, sent, finish="stop"):
    def fake_post(url, json=None, timeout=None):
        sent.append((url, json, timeout))
        body = {"choices": [{"message": {"content": content}, "finish_reason": finish}],
                "usage": {"prompt_tokens": 9000, "completion_tokens": 2500}}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    return fake_post


def test_chat_json_sends_schema_and_parses_answer(monkeypatch):
    sent = []
    monkeypatch.setattr(local_llm.httpx, "post", _post('<think>plan</think>{"rating": "scumpă"}', sent))
    result = local_llm.chat_json("http://localhost:1234", "qwen/qwen3.8-27b", "prompt", {"type": "object"},
                                 name="x", timeout=60)
    assert result["data"] == {"rating": "scumpă"} and result["usage"]["completion_tokens"] == 2500
    url, body, timeout = sent[0]
    assert url == "http://localhost:1234/v1/chat/completions" and timeout == 60
    assert body["response_format"]["json_schema"]["schema"] == {"type": "object"}
    assert body["reasoning_effort"] == "none"  # fără „gândire": tot bugetul merge în răspuns


def test_chat_json_reports_empty_answer(monkeypatch):
    monkeypatch.setattr(local_llm.httpx, "post", _post("", [], finish="length"))
    with pytest.raises(local_llm.LocalLLMError, match="finish_reason=length"):
        local_llm.chat_json("http://localhost:1234", "m", "p", {"type": "object"})


def test_run_report_local_uses_rss_news_instead_of_web_search(monkeypatch):
    from tests.test_report import REPORT_JSON

    seen = {}

    def fake_chat(base_url, model, prompt, schema, **kwargs):
        seen.update(prompt=prompt, schema=schema, **kwargs)
        return {"data": REPORT_JSON, "usage": {}, "model": model}

    monkeypatch.setattr(local_llm, "chat_json", fake_chat)
    news = [{"title": "Broadcom beats estimates", "source": "Reuters", "published": "2026-11-12T10:00:00+00:00",
             "url": "https://r/1"}]
    result = run_report_local("AVGO", {"name": "Broadcom Inc."}, {"evaluare": {"pe_forward": 18.75}}, news,
                              "http://localhost:1234", "qwen/qwen3.8-27b")
    assert "[1] 2026-11-12 · Reuters — Broadcom beats estimates" in seen["prompt"]
    assert "Google Search" not in seen["prompt"] and '"pe_forward":18.75' in seen["prompt"]
    source = seen["schema"]["properties"]["catalysts"]["items"]["properties"]["source"]
    assert source["enum"] == ["1", "analyst_price_targets"] and seen["reasoning"] == "none"
    assert "enum" not in LOCAL_REPORT_SCHEMA["properties"]["catalysts"]["items"]["properties"]["source"]
    assert "Write every text value in English" in seen["prompt"]
    assert result["provider"] == "local" and result["sources"][0]["uri"] == "https://r/1"


# ── Alegerea modelului pentru raport ─────────────────────────────────────────

def _settings(**changes):
    return Settings(_env_file=None, GEMINI_API_KEY="k", **changes)


def _providers(monkeypatch, local_model="qwen/qwen3.8-27b", local_fails=False):
    calls = []
    monkeypatch.setattr(report_writer, "loaded_model", lambda *a, **k: local_model)

    def fake_local(*a, **k):
        calls.append("local")
        if local_fails:
            raise local_llm.LocalLLMError("Modelul local nu a terminat în 1800 s")
        return {"data": {}, "sources": [], "provider": "local", "model": local_model}

    def fake_gemini(*a, **k):
        calls.append("gemini")
        return {"data": {}, "sources": []}

    monkeypatch.setattr(report_writer, "run_report_local", fake_local)
    monkeypatch.setattr(report_writer, "run_report", fake_gemini)
    return calls


def test_write_report_prefers_local_model(monkeypatch):
    calls = _providers(monkeypatch)
    assert builder.write_report("AVGO", {}, {}, [], _settings())["provider"] == "local"
    assert calls == ["local"]


def test_write_report_falls_back_to_gemini(monkeypatch):
    calls = _providers(monkeypatch, local_fails=True)
    result = builder.write_report("AVGO", {}, {}, [], _settings())
    assert calls == ["local", "gemini"] and result["provider"] == "gemini" and result["model"] == _settings().GEMINI_MODEL
    calls = _providers(monkeypatch, local_model=None)  # LM Studio oprit
    assert builder.write_report("AVGO", {}, {}, [], _settings())["provider"] == "gemini" and calls == ["gemini"]


def test_write_report_respects_provider_setting(monkeypatch):
    calls = _providers(monkeypatch, local_model=None)
    with pytest.raises(RuntimeError, match="LM Studio"):  # doar local → fără Gemini, chiar dacă există cheie
        builder.write_report("AVGO", {}, {}, [], _settings(REPORT_PROVIDER="local"))
    assert calls == []
    calls = _providers(monkeypatch)
    assert builder.write_report("AVGO", {}, {}, [], _settings(REPORT_PROVIDER="gemini"))["provider"] == "gemini"
    assert calls == ["gemini"]


def test_local_report_end_to_end_without_gemini_key(db_session, monkeypatch):
    from tests.test_report import REPORT_JSON, _page, _patch_network, _store

    _patch_network(monkeypatch)
    monkeypatch.setattr(report_writer, "loaded_model", lambda *a, **k: "qwen/qwen3.8-27b")
    monkeypatch.setattr(report_writer, "run_report_local", lambda *a, **k: {
        "data": REPORT_JSON, "sources": [], "provider": "local", "model": "qwen/qwen3.8-27b"})
    payload = builder.generate_analysis("AVGO", Settings(_env_file=None))  # fără GEMINI_API_KEY
    assert payload["report_provider"] == "local" and payload["report_error"] is None
    assert payload["report"]["verdict"]["valuation"]["rating"] == "fair"
    assert "GEMINI_API_KEY" in payload["research_error"]  # cercetarea web are nevoie de Gemini
    _store(db_session, payload, datetime.now(tz=timezone.utc))
    assert "Scris local de qwen/qwen3.8-27b (LM Studio)" in _page(db_session, "/analiza/AVGO")
