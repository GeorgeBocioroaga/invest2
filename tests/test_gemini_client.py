"""Tratarea limitelor Gemini: reîncercare la limita pe minut / supraîncărcare, oprire la limita zilnică."""

import httpx
import pytest

from app.services import gemini_client
from app.services.gemini_client import GeminiError, GeminiQuotaError, parse_quota_error

OK = {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}


def _quota_body(quota_id: str, metric: str, value: str = "10", delay: str | None = "34s") -> dict:
    details = [{
        "@type": "type.googleapis.com/google.rpc.QuotaFailure",
        "violations": [{"quotaMetric": metric, "quotaId": quota_id, "quotaValue": value}],
    }]
    if delay:
        details.append({"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay})
    return {"error": {"code": 429, "message": "You exceeded your current quota", "status": "RESOURCE_EXHAUSTED",
                      "details": details}}


MINUTE = _quota_body("GenerateRequestsPerMinutePerProjectPerModel-FreeTier",
                     "generativelanguage.googleapis.com/generate_content_free_tier_requests", "10", "2s")
DAY = _quota_body("GenerateRequestsPerDayPerProjectPerModel-FreeTier",
                  "generativelanguage.googleapis.com/generate_content_free_tier_requests", "250", "40s")
TOKENS = _quota_body("GenerateContentInputTokensPerModelPerMinute-FreeTier",
                     "generativelanguage.googleapis.com/generate_content_free_tier_input_token_count", "250000", None)


def _response(status: int, body: dict) -> httpx.Response:
    return httpx.Response(status, json=body, request=httpx.Request("POST", "https://gemini"))


@pytest.fixture()
def fake(monkeypatch):
    """Coadă de răspunsuri + înregistrarea pauzelor (fără să aștepte efectiv)."""
    state = {"responses": [], "calls": 0, "sleeps": []}

    def fake_post(url, headers=None, json=None, timeout=None):
        state["calls"] += 1
        return state["responses"].pop(0)

    monkeypatch.setattr(gemini_client.httpx, "post", fake_post)
    monkeypatch.setattr(gemini_client.time, "sleep", lambda s: state["sleeps"].append(s))
    return state


def test_parse_quota_kinds():
    assert parse_quota_error(_response(429, MINUTE)).kind == "minute"
    day = parse_quota_error(_response(429, DAY))
    assert (day.kind, day.metric, day.limit, day.retry_after) == ("day", "requests", "250", 40.0)
    tokens = parse_quota_error(_response(429, TOKENS))
    assert (tokens.kind, tokens.metric, tokens.retry_after) == ("minute", "tokens", None)
    assert parse_quota_error(_response(429, {"error": {"message": "Quota exceeded per day"}})).kind == "day"


def test_minute_limit_waits_and_retries(fake):
    fake["responses"] = [_response(429, MINUTE), _response(200, OK)]
    assert gemini_client.generate("m", "k", {}) == OK
    assert fake["calls"] == 2 and fake["sleeps"] == [3.0]  # retryDelay 2s + 1s marjă


def test_token_limit_without_delay_uses_default(fake):
    fake["responses"] = [_response(429, TOKENS), _response(200, OK)]
    gemini_client.generate("m", "k", {})
    assert fake["sleeps"] == [gemini_client.DEFAULT_MINUTE_DELAY + 1.0]


def test_daily_limit_fails_immediately_with_clear_message(fake):
    fake["responses"] = [_response(429, DAY)]
    with pytest.raises(GeminiQuotaError, match="daily Gemini limit") as exc:
        gemini_client.generate("m", "k", {})
    assert fake["calls"] == 1 and fake["sleeps"] == []
    assert "250" in str(exc.value)


def test_minute_limit_gives_up_after_retries(fake):
    fake["responses"] = [_response(429, MINUTE)] * 3
    with pytest.raises(GeminiQuotaError, match="per-minute"):
        gemini_client.generate("m", "k", {}, max_retries=2)
    assert fake["calls"] == 3 and len(fake["sleeps"]) == 2


def test_overload_retries_then_reports(fake):
    overloaded = _response(503, {"error": {"code": 503, "message": "The model is overloaded"}})
    fake["responses"] = [overloaded, _response(200, OK)]
    assert gemini_client.generate("m", "k", {}) == OK
    assert fake["sleeps"] == [5.0]

    fake["responses"] = [overloaded] * 3
    fake["sleeps"].clear()
    with pytest.raises(GeminiError, match="overloaded"):
        gemini_client.generate("m", "k", {})
    assert fake["sleeps"] == [5.0, 15.0]


def test_other_errors_are_not_retried(fake):
    fake["responses"] = [_response(400, {"error": {"message": "API key not valid"}})]
    with pytest.raises(GeminiError, match="400"):
        gemini_client.generate("m", "k", {})
    assert fake["calls"] == 1


def test_retry_delay_is_capped(fake):
    long_wait = _quota_body("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "requests", "10", "600s")
    fake["responses"] = [_response(429, long_wait), _response(200, OK)]
    gemini_client.generate("m", "k", {})
    assert fake["sleeps"] == [gemini_client.MAX_RETRY_DELAY + 1.0]
