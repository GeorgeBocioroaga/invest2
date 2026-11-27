"""Gemini API key profiles, model selection (/settings + /analiza + summarize), model listing, thought-part
filtering, direct-report fallback when Search grounding hits 429, and standalone init_db()."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app.core.config import Settings
from app.db.models import AnalysisRun, SocialPost, Ticker, TickerMention
from app.db.session import get_db
from app.main import app
from app.services import gemini_client, gemini_quota
from app.services import runtime_settings as rs
from app.services.analysis import builder, runs
from app.services.analysis import report_writer
from tests.test_report import REPORT_JSON


def test_extract_text_skips_thought_parts():
    payload = {"candidates": [{"content": {"parts": [
        {"text": "internal chain of thought", "thought": True},
        {"text": '{"ok": '},
        {"text": "true}"},
    ]}}]}
    assert gemini_client.extract_text(payload) == '{"ok": true}'


def test_list_models_filters_and_sorts_without_counting_quota(monkeypatch):
    seen_guards: list[str] = []
    seen_listeners: list[tuple[str, int]] = []
    gemini_client.add_guard(lambda m: seen_guards.append(m))
    gemini_client.add_listener(lambda m, s: seen_listeners.append((m, s)))
    try:
        raw = {"models": [
            {"name": "models/gemini-2.5-flash", "displayName": "Gemini 2.5 Flash",
             "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-3.8-flash", "displayName": "Gemini 3.8 Flash",
             "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-4-hydrogen", "displayName": "Gemini 4 Hydrogen",
             "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-3.8-flash-tts", "displayName": "TTS",
             "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-3-pro-image", "displayName": "Image",
             "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-embedding-001", "displayName": "Emb",
             "supportedGenerationMethods": ["embedContent"]},
        ]}

        def fake_get(url, params=None, headers=None, timeout=None):
            assert headers["x-goog-api-key"] == "AQ.test-key"
            return httpx.Response(200, json=raw, request=httpx.Request("GET", url))

        monkeypatch.setattr(gemini_client.httpx, "get", fake_get)
        models = gemini_client.list_models("AQ.test-key")
        assert [m["id"] for m in models] == ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-2.5-flash"]
        assert seen_guards == [] and seen_listeners == []
    finally:
        gemini_client._guards.pop()
        gemini_client._listeners.pop()


def test_runtime_gemini_keys_and_models_precedence(db_session):
    base = Settings(_env_file=None, GEMINI_API_KEY="AQ.env_key_1234567890", GEMINI_MODEL="gemini-4-hydrogen")
    cfg0 = rs.resolve_gemini_config(db_session, base)
    assert cfg0.key_id == "env" and cfg0.api_key == "AQ.env_key_1234567890" and cfg0.effective_analysis_model == "gemini-4-hydrogen"

    added = rs.add_gemini_key(db_session, "Paid Pro", "AQ.pro_key_abcdefghij", activate=True)
    assert added["id"] == "paid-pro"
    assert "abcdefghij" not in added["masked"] and added["masked"].endswith("ghij")

    rs.save_gemini_settings(db_session, active_key_id="paid-pro", model="gemini-3.8-flash",
                            research_model="gemini-4-neon")
    db_session.commit()

    cfg1 = rs.resolve_gemini_config(db_session, base)
    assert cfg1.key_id == "paid-pro" and cfg1.api_key == "AQ.pro_key_abcdefghij"
    assert cfg1.model == "gemini-3.8-flash" and cfg1.research_model == "gemini-4-neon"
    assert cfg1.effective_analysis_model == "gemini-4-neon"

    # Per-call override wins over stored settings
    cfg2 = rs.resolve_gemini_config(db_session, base, key_id="env", model="gemini-3.5-flash")
    assert cfg2.key_id == "env" and cfg2.api_key == "AQ.env_key_1234567890"
    assert cfg2.effective_analysis_model == "gemini-3.5-flash"

    # Path injection in model ID is rejected
    with pytest.raises(ValueError):
        rs.save_gemini_settings(db_session, model="../evil")

    # Deleting active key reverts cleanly to env
    assert rs.delete_gemini_key(db_session, "paid-pro") is True
    assert rs.delete_gemini_key(db_session, "env") is False
    cfg3 = rs.resolve_gemini_config(db_session, base)
    assert cfg3.key_id == "env" and cfg3.api_key == "AQ.env_key_1234567890"


def test_write_report_falls_back_to_direct_gemini_when_search_grounding_hits_429(monkeypatch):
    def search_429(*args, **kwargs):
        raise gemini_client.GeminiQuotaError(
            gemini_client.QuotaInfo(kind="day", metric="requests", limit="0", retry_after=None))

    seen = {}

    def fake_direct(symbol, profile, verified, news, api_key, model, playbook=None, release=None, lang="en",
                    filing=None):
        seen.update(symbol=symbol, model=model, news=news)
        return {"data": REPORT_JSON, "sources": [{"title": "[1] Reuters", "uri": "https://r/1"}], "grounded": False}

    monkeypatch.setattr(report_writer, "run_report", search_429)
    monkeypatch.setattr(report_writer, "run_report_gemini_direct", fake_direct)
    settings = Settings(_env_file=None, GEMINI_API_KEY="AQ.free", REPORT_PROVIDER="gemini",
                        GEMINI_MODEL="gemini-4-hydrogen")
    news = [{"title": "AVGO beats", "source": "Reuters", "url": "https://r/1"}]
    result = builder.write_report("AVGO", {"name": "Broadcom"}, {}, news, settings)
    assert result["provider"] == "gemini" and result["model"] == "gemini-4-hydrogen" and result["grounded"] is False
    assert seen["model"] == "gemini-4-hydrogen" and seen["news"] == news

    # Local app daily quota limit must NOT bypass via direct fallback
    def local_limit(*args, **kwargs):
        raise gemini_client.GeminiQuotaError(
            gemini_client.QuotaInfo(kind="day", metric="requests", limit="20 (counted by the app)", retry_after=None))

    monkeypatch.setattr(report_writer, "run_report", local_limit)
    with pytest.raises(builder.ReportError, match="counted by the app"):
        builder.write_report("AVGO", {"name": "Broadcom"}, {}, news, settings)


def test_settings_and_analysis_routes_manage_keys_and_models_without_leaking_secrets(db_session, monkeypatch):
    secret_env = "AQ.SUPER_SECRET_ENV_KEY_9999"
    secret_pro = "AQ.SUPER_SECRET_PRO_KEY_7777"
    test_settings = Settings(_env_file=None, GEMINI_API_KEY=secret_env, GEMINI_MODEL="gemini-4-hydrogen")
    monkeypatch.setattr("app.web.routes.settings.get_settings", lambda: test_settings)
    monkeypatch.setattr("app.web.routes.analysis.get_settings", lambda: test_settings)
    monkeypatch.setattr("app.web.routes.ticker.get_settings", lambda: test_settings)

    q = runs.RunQueue(settings_factory=lambda: test_settings)
    q.inline = True
    monkeypatch.setattr(runs, "QUEUE", q)

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        client = TestClient(app)
        page0 = client.get("/settings")
        assert page0.status_code == 200
        assert secret_env not in page0.text and "9999" in page0.text

        # Add a second named key via UI route
        added = client.post("/settings/gemini-keys/add",
                            data={"label": "Pro Tier", "api_key": secret_pro, "activate": "1"})
        assert added.status_code == 200
        assert secret_pro not in added.text and "Pro Tier" in added.text and "7777" in added.text

        # Save model settings via main /settings form
        form = {
            "subreddits_json": json.dumps([{"subreddit": "stocks", "enabled": True, "weight": 1}]),
            "weights_json": json.dumps({"trend": 0.0, "sentiment": 0.0, "fundamental": 0.5, "momentum": 0.5}),
            "min_market_cap": "2000000000",
            "ingest_sorts": "hot,new",
            "reddit_source": "arctic",
            "gemini_submitted": "1",
            "gemini_active_key": "pro-tier",
            "gemini_model": "gemini-3.8-flash",
            "gemini_research_model": "gemini-4-neon",
        }
        saved = client.post("/settings", data=form)
        assert saved.status_code == 200 and secret_pro not in saved.text

        # Live models API uses selected key without leaking it
        monkeypatch.setattr(gemini_client, "list_models",
                            lambda key: [{"id": "gemini-4-neon", "name": "Gemini 4 Neon"}] if key == secret_pro else [])
        models_resp = client.get("/api/settings/gemini-models?key_id=pro-tier")
        assert models_resp.status_code == 200
        assert models_resp.json() == {"key_id": "pro-tier", "models": [{"id": "gemini-4-neon", "name": "Gemini 4 Neon"}]}

        # /analiza page exposes model and key selectors (since 2 keys exist) with masked previews only
        an_page = client.get("/analiza/AVGO").text
        assert 'id="an-gemini-model"' in an_page and 'id="an-gemini-key"' in an_page
        assert secret_env not in an_page and secret_pro not in an_page

        # Per-run override propagates cleanly through RunQueue without storing raw keys in options_json
        captured = {}

        def fake_generate(symbol, settings, cached_research=None, options=None, progress=None):
            captured.update(api_key=settings.GEMINI_API_KEY, model=settings.GEMINI_RESEARCH_MODEL or settings.GEMINI_MODEL,
                            options=options)
            return {"symbol": symbol, "generated_at": datetime.now(tz=timezone.utc).isoformat(),
                    "report": {"rezumat": "ok"}, "research_error": None, "report_error": None}

        monkeypatch.setattr(builder, "generate_analysis", fake_generate)
        run_resp = client.post("/api/analiza/AVGO?force=true&provider=gemini&gemini_model=gemini-3.5-flash&gemini_key=env")
        assert run_resp.status_code == 200
        assert captured["api_key"] == secret_env and captured["model"] == "gemini-3.5-flash"
        run_row = db_session.get(AnalysisRun, run_resp.json()["id"])
        assert secret_env not in (run_row.options_json or "") and secret_pro not in (run_row.options_json or "")

        # Reddit summarize uses active runtime key & general model
        db_session.add(Ticker(symbol="MU", is_valid=True, company_name="Micron"))
        db_session.add(SocialPost(source_id="p_sum", source="reddit_arctic", subreddit="stocks",
                                  title="Long $MU", body="Strong memory cycle", author="u",
                                  created_utc=datetime.now(tz=timezone.utc), url="u", permalink="p"))
        db_session.add(TickerMention(symbol="MU", post_source_id="p_sum", created_utc=datetime.now(tz=timezone.utc),
                                     source="reddit_arctic", subreddit="stocks", sentiment_compound=0.5, source_type="post"))
        db_session.commit()
        sum_seen = {}

        def fake_summarize(db, post, symbol, api_key, model):
            sum_seen.update(api_key=api_key, model=model)
            return {"summary": "- Bullish on MU", "comments_count": 0, "source": "post content"}

        monkeypatch.setattr("app.web.routes.ticker.summarize_post", fake_summarize)
        sum_resp = client.post("/api/post/p_sum/summarize")
        assert sum_resp.status_code == 200
        assert sum_seen == {"api_key": secret_pro, "model": "gemini-3.8-flash"}

        # Quota status reflects saved key even when .env key is empty
        empty_env = Settings(_env_file=None, GEMINI_API_KEY="")
        assert gemini_quota.status(db_session, empty_env)["configured"] is True

        # Delete saved key via route
        deleted = client.post("/settings/gemini-keys/delete", data={"key_id": "pro-tier"})
        assert deleted.status_code == 200
        assert gemini_quota.status(db_session, empty_env)["configured"] is False
    finally:
        app.dependency_overrides.clear()


def test_init_db_standalone_registers_models_and_creates_tables(tmp_path, monkeypatch):
    """S-01: init_db() imports app.db.models before create_all() so a fresh DB gets all ORM tables."""
    from app.db import session as db_session_mod

    db_file = tmp_path / "standalone.db"
    eng = db_session_mod.make_engine(f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setattr(db_session_mod, "engine", eng)
    monkeypatch.setattr(db_session_mod, "settings", Settings(_env_file=None, DATABASE_URL=f"sqlite:///{db_file.as_posix()}"))
    try:
        db_session_mod.init_db()
        tables = set(inspect(eng).get_table_names())
        assert {"tickers", "social_posts", "score_snapshots", "signal_outcomes", "settings_kv"} <= tables
    finally:
        eng.dispose()
