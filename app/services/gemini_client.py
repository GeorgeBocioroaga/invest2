"""Apeluri HTTP către Gemini, cu tratarea limitelor și a supraîncărcării.

- 429 cu limită pe minut (cereri sau tokeni): așteaptă `retryDelay` indicat de Google (max. 65 s)
  și reîncearcă, de cel mult MAX_RETRIES ori.
- 429 cu limită zilnică: nu are rost să reîncerci → eroare imediată, cu mesaj clar.
- 500/503 (model supraîncărcat): reîncearcă după 5 s, apoi 15 s.
Mesajele de eroare spun ce limită s-a atins, ca să știi dacă aștepți un minut sau până mâine.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Callable

import httpx

logger = logging.getLogger(__name__)

# Hooks for the daily request counter (services/gemini_quota.py registers them at startup; a client does not
# depend on the database). A guard runs before a request and may raise GeminiQuotaError; a listener is told about
# every request Google answered (except 429, which is not counted against the quota).
_guards: list[Callable[[str], None]] = []
_listeners: list[Callable[[str, int], None]] = []


def add_guard(fn: Callable[[str], None]) -> None:
    if fn not in _guards:
        _guards.append(fn)


def add_listener(fn: Callable[[str, int], None]) -> None:
    if fn not in _listeners:
        _listeners.append(fn)


def _notify(model: str, status: int) -> None:
    for listener in list(_listeners):
        try:
            listener(model, status)
        except Exception as exc:  # counting must never break a request
            logger.warning("gemini_listener_failed", extra={"error": str(exc)})

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
MAX_RETRIES = 2
MAX_RETRY_DELAY = 65.0
DEFAULT_MINUTE_DELAY = 20.0
OVERLOAD_DELAYS = (5.0, 15.0)


@dataclass
class QuotaInfo:
    kind: str                 # "minute" | "day" | "unknown"
    metric: str               # "requests" | "tokens" | ""
    limit: str | None
    retry_after: float | None

    def describe(self) -> str:
        what = f" ({self.metric})" if self.metric else ""
        limit = f", limit {self.limit}" if self.limit else ""
        if self.kind == "day":
            return (f"The daily Gemini limit{what}{limit} has been reached. It resets at midnight Pacific time "
                    f"(~10:00 in Romania); until then analyses run without the AI part.")
        if self.kind == "minute":
            return f"The per-minute Gemini limit{what}{limit} has been reached. Try again in a minute."
        return "Gemini refused the request (429, unknown limit). Try again in a minute."


class GeminiError(RuntimeError):
    pass


class GeminiQuotaError(GeminiError):
    def __init__(self, info: QuotaInfo) -> None:
        super().__init__(info.describe())
        self.info = info


def _parse_delay(value: Any) -> float | None:
    match = re.match(r"^\s*([\d.]+)\s*s\s*$", str(value or ""))
    return float(match.group(1)) if match else None


def parse_quota_error(response: httpx.Response) -> QuotaInfo:
    """Citește QuotaFailure + RetryInfo din corpul unui răspuns 429."""
    try:
        error = (response.json() or {}).get("error") or {}
    except ValueError:
        error = {}
    kind, metric, limit, retry_after = "unknown", "", None, None
    for detail in error.get("details") or []:
        if not isinstance(detail, dict):
            continue
        for violation in detail.get("violations") or []:
            quota_id = str(violation.get("quotaId") or "")
            quota_metric = str(violation.get("quotaMetric") or "").lower()
            if "PerDay" in quota_id:
                kind = "day"  # limita zilnică are prioritate: reîncercarea nu ajută
            elif "PerMinute" in quota_id and kind != "day":
                kind = "minute"
            metric = "tokens" if "token" in quota_metric else ("requests" if quota_metric else metric)
            if violation.get("quotaValue"):
                limit = str(violation["quotaValue"])
        if detail.get("retryDelay"):
            retry_after = _parse_delay(detail["retryDelay"])
    if kind == "unknown":
        message = str(error.get("message") or "").lower()
        if "per day" in message or "daily" in message:
            kind = "day"
        elif "per minute" in message:
            kind = "minute"
    return QuotaInfo(kind, metric, limit, retry_after)


def generate(model: str, api_key: str, body: dict[str, Any], timeout: float = 150.0,
             max_retries: int = MAX_RETRIES) -> dict[str, Any]:
    """POST generateContent; întoarce JSON-ul răspunsului sau ridică GeminiError/GeminiQuotaError."""
    for guard in list(_guards):
        guard(model)
    attempt = 0
    while True:
        response = httpx.post(
            GEMINI_URL.format(model=model),
            headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
            json=body,
            timeout=timeout,
        )
        if response.status_code != 429:
            _notify(model, response.status_code)
        if response.status_code == 200:
            return response.json()

        if response.status_code == 429:
            info = parse_quota_error(response)
            if info.kind == "day" or attempt >= max_retries:
                raise GeminiQuotaError(info)
            delay = min(info.retry_after or DEFAULT_MINUTE_DELAY, MAX_RETRY_DELAY) + 1.0
            logger.info("gemini_rate_limited_retrying", extra={"delay": delay, "kind": info.kind, "attempt": attempt + 1})
        elif response.status_code in (500, 503) and attempt < min(max_retries, len(OVERLOAD_DELAYS)):
            delay = OVERLOAD_DELAYS[attempt]
            logger.info("gemini_overloaded_retrying", extra={"delay": delay, "status": response.status_code})
        elif response.status_code in (500, 503):
            raise GeminiError("The Gemini model is overloaded right now (503). Try again in a few minutes.")
        else:
            raise GeminiError(f"Gemini answered {response.status_code}: {response.text[:200]}")

        attempt += 1
        time.sleep(delay)
