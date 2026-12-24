"""Model local prin LM Studio (API compatibil OpenAI, implicit http://localhost:1234): fără tokeni Gemini.

- loaded_model(): modelul de chat încărcat în LM Studio (sau None dacă serverul e oprit / nu e niciun model)
- chat(): o cerere de chat, opțional cu unelte (tool calling) sau cu răspuns JSON impus
- chat_json(): un răspuns JSON care respectă o schemă (`response_format: json_schema` → gramatică în llama.cpp)

Modelul ajunge pe internet doar prin uneltele din analysis/web_research.py (căutare, citirea unei pagini).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import Counter
from typing import Any, Callable

import httpx
import json_repair

logger = logging.getLogger(__name__)

CHAT_TYPES = ("llm", "vlm")  # „vlm" = model care înțelege și imagini (ex. Qwen3.8); embedding-urile nu scriu text
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


class LocalLLMError(RuntimeError):
    pass


class LocalLLMCancelled(LocalLLMError):
    """The caller asked to stop; the stream was closed, so LM Studio stops generating."""


class LocalLLMTimeout(LocalLLMError):
    """The time budget ran out; `partial` holds the text written so far (it may still be usable)."""

    def __init__(self, message: str, partial: str = "") -> None:
        super().__init__(message)
        self.partial = partial


# Without any token for this long the call is considered stuck (prompt processing of ~20k tokens takes minutes)
DEFAULT_READ_TIMEOUT = 900.0
PROGRESS_EVERY_TOKENS = 25
TAIL_CHARS = 400
WATCH_INTERVAL = 1.0


def _base(url: str) -> str:
    return url.rstrip("/").removesuffix("/v1")


def loaded_model(base_url: str, preferred: str = "", timeout: float = 3.0) -> str | None:
    """Id-ul modelului de chat încărcat în LM Studio; `preferred` = doar acel model, dacă e încărcat."""
    try:
        response = httpx.get(f"{_base(base_url)}/api/v0/models", timeout=timeout)
        response.raise_for_status()
        models = response.json().get("data") or []
    except (httpx.HTTPError, ValueError):
        return None
    loaded = [m.get("id") for m in models
              if isinstance(m, dict) and m.get("type") in CHAT_TYPES and m.get("state") == "loaded"]
    if preferred:
        return preferred if preferred in loaded else None
    return loaded[0] if loaded else None


def to_json_schema(node: Any) -> Any:
    """Schema în formatul Gemini (tipuri cu majuscule: OBJECT, STRING) → JSON Schema standard."""
    if isinstance(node, dict):
        return {key: (value.lower() if key == "type" and isinstance(value, str) else to_json_schema(value))
                for key, value in node.items()}
    if isinstance(node, list):
        return [to_json_schema(value) for value in node]
    return node


def chat(base_url: str, model: str, messages: list[dict[str, Any]], *, tools: list[dict[str, Any]] | None = None,
         schema: dict[str, Any] | None = None, name: str = "raspuns", reasoning: str = "none",
         temperature: float = 0.2, max_tokens: int = 8192, timeout: float = 1800.0, stream: bool = False,
         deadline: float | None = None, should_stop: Callable[[], bool] | None = None,
         on_tokens: Callable[[int, float | None, str], None] | None = None,
         read_timeout: float = DEFAULT_READ_TIMEOUT) -> dict[str, Any]:
    """O cerere de chat. `tools` = unelte pe care modelul le poate apela; `schema` = răspuns JSON impus.
    `reasoning`: none = răspunde direct; low/medium/high = gândește întâi (tokenii de gândire intră în
    `max_tokens`). Întoarce {"message", "finish_reason", "usage"} sau ridică LocalLLMError.

    stream=True (or a deadline / should_stop) reads the answer as it is written: the call can then be stopped
    (should_stop → LocalLLMCancelled), bounded in wall-clock time (deadline = time.monotonic() value →
    LocalLLMTimeout with the partial text) and followed (on_tokens(count, tokens_per_s, tail)). Closing the stream
    makes LM Studio stop generating; `timeout` then only applies to the non-streaming fallback."""
    body: dict[str, Any] = {"model": model, "temperature": temperature, "max_tokens": max_tokens, "messages": messages}
    if tools:
        body["tools"] = tools
    if schema is not None:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}
    if reasoning:
        body["reasoning_effort"] = reasoning
    if stream or deadline is not None or should_stop is not None:
        try:
            return _chat_stream(base_url, body, deadline=deadline, should_stop=should_stop, on_tokens=on_tokens,
                                read_timeout=read_timeout)
        except _StreamUnsupported as exc:
            logger.warning("local_llm_stream_unsupported", extra={"error": str(exc)})
            left = None if deadline is None else deadline - time.monotonic()
            if left is not None and left <= 0:
                raise LocalLLMTimeout("The time budget ran out before the model answered") from exc
            timeout = min(timeout, left) if left is not None else timeout
    try:
        response = httpx.post(f"{_base(base_url)}/v1/chat/completions", json=body, timeout=timeout)
    except httpx.TimeoutException as exc:
        raise LocalLLMError(f"The local model did not finish within {timeout:.0f} s (LOCAL_LLM_TIMEOUT)") from exc
    except httpx.HTTPError as exc:
        raise LocalLLMError(f"LM Studio is not responding: {exc}") from exc
    if response.status_code != 200:
        raise LocalLLMError(f"LM Studio answered {response.status_code}: {response.text[:200]}")
    payload = response.json()
    choice = (payload.get("choices") or [{}])[0]
    return {"message": choice.get("message") or {}, "finish_reason": choice.get("finish_reason"),
            "usage": payload.get("usage") or {}}


def tool_call_id(call: dict[str, Any]) -> str:
    """The id a tool answer refers to; some local models leave it out."""
    return call.get("id") or (call.get("function") or {}).get("name") or "call"


def answer_open_tool_calls(messages: list[dict[str, Any]], content: str) -> list[dict[str, Any]]:
    """The conversation with `content` as the answer to each tool call of the last assistant message that has none.
    Strict chat templates (Qwen, llama.cpp, OpenAI) refuse, with HTTP 400, tool calls left without an answer."""
    last = next((i for i in reversed(range(len(messages))) if messages[i].get("role") == "assistant"), None)
    if last is None:
        return messages
    answered = Counter(m.get("tool_call_id") for m in messages[last + 1:] if m.get("role") == "tool")
    missing = []
    for call_id in map(tool_call_id, messages[last].get("tool_calls") or []):
        if answered[call_id] > 0:
            answered[call_id] -= 1
        else:
            missing.append({"role": "tool", "tool_call_id": call_id, "content": content})
    return [*messages, *missing]


class _StreamUnsupported(LocalLLMError):
    """The server refused the streaming request (old LM Studio); the caller retries without streaming."""


class _StreamState:
    """The answer assembled from the streamed chunks (OpenAI format: content / reasoning / tool-call deltas)."""

    def __init__(self) -> None:
        self.content: list[str] = []
        self.tool_calls: dict[int, dict[str, Any]] = {}
        self.finish_reason: str | None = None
        self.usage: dict[str, Any] = {}
        self.tokens = 0
        self.first_token_at: float | None = None
        self.tail = ""

    def add(self, chunk: dict[str, Any]) -> bool:
        """Applies one chunk; True when it carried new tokens."""
        if chunk.get("usage"):
            self.usage = chunk["usage"]
        grew = False
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            text = delta.get("content")
            if text:
                self.content.append(text)
                self.tail = (self.tail + text)[-TAIL_CHARS:]
                grew = True
            if delta.get("reasoning_content") or delta.get("reasoning"):
                grew = True  # thinking tokens: counted, not kept
            for call in delta.get("tool_calls") or []:
                slot = self.tool_calls.setdefault(int(call.get("index") or 0), {
                    "id": None, "type": "function", "function": {"name": "", "arguments": ""}})
                if call.get("id"):
                    slot["id"] = call["id"]
                function = call.get("function") or {}
                slot["function"]["name"] += function.get("name") or ""
                slot["function"]["arguments"] += function.get("arguments") or ""
                grew = True
            if choice.get("finish_reason"):
                self.finish_reason = choice["finish_reason"]
        if grew:
            self.tokens += 1
            if self.first_token_at is None:
                self.first_token_at = time.monotonic()
        return grew

    def speed(self) -> float | None:
        if self.first_token_at is None or self.tokens < 2:
            return None
        elapsed = time.monotonic() - self.first_token_at
        return self.tokens / elapsed if elapsed > 0 else None

    def result(self) -> dict[str, Any]:
        message: dict[str, Any] = {"role": "assistant", "content": "".join(self.content)}
        if self.tool_calls:
            message["tool_calls"] = [self.tool_calls[i] for i in sorted(self.tool_calls)]
        usage = dict(self.usage)
        usage.setdefault("completion_tokens", self.tokens)
        return {"message": message, "finish_reason": self.finish_reason, "usage": usage, "speed": self.speed()}


def _chat_stream(base_url: str, body: dict[str, Any], *, deadline: float | None,
                 should_stop: Callable[[], bool] | None, on_tokens: Callable[[int, float | None, str], None] | None,
                 read_timeout: float) -> dict[str, Any]:
    body = {**body, "stream": True, "stream_options": {"include_usage": True}}
    state = _StreamState()
    stop_reason: list[str] = []
    finished = threading.Event()

    def expired() -> str | None:
        if should_stop is not None and should_stop():
            return "cancel"
        if deadline is not None and time.monotonic() > deadline:
            return "deadline"
        return None

    def stopped_error() -> LocalLLMError:
        if stop_reason and stop_reason[0] == "cancel":
            return LocalLLMCancelled("Cancelled")
        return LocalLLMTimeout("The time budget for this step ran out", partial="".join(state.content))

    if expired():
        stop_reason.append(expired() or "")
        raise stopped_error()
    timeout = httpx.Timeout(connect=10.0, read=read_timeout, write=60.0, pool=10.0)
    try:
        with httpx.Client(timeout=timeout) as client, \
                client.stream("POST", f"{_base(base_url)}/v1/chat/completions", json=body) as response:
            if response.status_code != 200:
                text = response.read().decode("utf-8", "replace")[:200]
                if response.status_code in (400, 422) and "stream" in text.lower():
                    raise _StreamUnsupported(f"LM Studio answered {response.status_code}: {text}")
                raise LocalLLMError(f"LM Studio answered {response.status_code}: {text}")

            # While the model processes the prompt nothing arrives; a watcher closes the stream on cancel/deadline
            def watch() -> None:
                while not finished.wait(WATCH_INTERVAL):
                    reason = expired()
                    if reason:
                        stop_reason.append(reason)
                        response.close()
                        return

            threading.Thread(target=watch, name="llm-stream-watch", daemon=True).start()
            for line in response.iter_lines():
                reason = expired()
                if reason:
                    stop_reason.append(reason)
                    break
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except ValueError:
                    continue
                if state.add(chunk) and on_tokens is not None and state.tokens % PROGRESS_EVERY_TOKENS == 0:
                    on_tokens(state.tokens, state.speed(), state.tail)
    except httpx.TimeoutException as exc:
        if stop_reason:
            raise stopped_error() from exc
        raise LocalLLMError(f"The local model wrote nothing for {read_timeout:.0f} s (LOCAL_LLM_READ_TIMEOUT)") from exc
    except httpx.HTTPError as exc:
        if stop_reason:
            raise stopped_error() from exc
        raise LocalLLMError(f"LM Studio is not responding: {exc}") from exc
    finally:
        finished.set()
    if stop_reason:
        raise stopped_error()
    if on_tokens is not None:
        on_tokens(state.tokens, state.speed(), state.tail)
    return state.result()


def parse_json_content(result: dict[str, Any]) -> dict[str, Any]:
    content = _THINK_RE.sub("", result["message"].get("content") or "").strip()
    if not content:
        raise LocalLLMError(f"The local model returned no text (finish_reason={result.get('finish_reason')}); "
                            "if it thinks too long, raise max_tokens or use LOCAL_LLM_REASONING=none")
    try:
        data = json.loads(content, strict=False)
    except ValueError:
        data = json_repair.loads(content)
    if not isinstance(data, dict) or not data:
        raise LocalLLMError("The local model did not return a JSON object")
    return data


def chat_json(base_url: str, model: str, prompt: str, schema: dict[str, Any], *, name: str = "raspuns",
              reasoning: str = "none", temperature: float = 0.2, max_tokens: int = 8192,
              timeout: float = 1800.0, messages: list[dict[str, Any]] | None = None,
              **stream_options: Any) -> dict[str, Any]:
    """Un răspuns JSON care respectă `schema`. Întoarce {"data", "usage", "model"} sau ridică LocalLLMError.
    `messages`: a whole conversation instead of the single `prompt` (the sectioned report's passes).
    `stream_options` = stream / deadline / should_stop / on_tokens / read_timeout (see chat())."""
    result = chat(base_url, model, messages or [{"role": "user", "content": prompt}], schema=schema, name=name,
                  reasoning=reasoning, temperature=temperature, max_tokens=max_tokens, timeout=timeout,
                  **stream_options)
    return {"data": parse_json_content(result), "usage": result["usage"], "model": model,
            "speed": result.get("speed")}


def repair_partial_json(text: str) -> dict[str, Any] | None:
    """The JSON object from an answer cut short by the time budget (closes the open strings and brackets)."""
    text = _THINK_RE.sub("", text or "").strip()
    if not text:
        return None
    try:
        data = json_repair.loads(text)
    except Exception:  # json_repair is lenient, but a cut-off answer can still be hopeless
        return None
    return data if isinstance(data, dict) and data else None
