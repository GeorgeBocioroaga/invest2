"""One interface for the models that write and repair the reports (WP-06, ADR-4): the local OpenAI-compatible server
(LM Studio, Ollama /v1, llama-server, vLLM at LOCAL_LLM_URL) and Gemini. No framework: a Protocol and two small
classes, so the domain code (report.py, report_sectioned.py, repair.py) never branches on the provider.

- chat_json(messages_or_prompt, schema, …): one structured answer → {"data", "usage", "model", "speed"}. The schema
  is standard JSON Schema (lower-case types, minItems, enum): the local server enforces it while generating;
  GeminiProvider converts it to Gemini's responseSchema.
- GeminiProvider keeps the app's rules: extract_text() skips the "thought" parts, the key and the model come from the
  runtime override (the profile chosen on /settings or /analiza, applied to the settings by runtime_settings).
"""

from __future__ import annotations

import json
from typing import Any, Protocol, runtime_checkable

from app.services import gemini_client, local_llm


@runtime_checkable
class LLMProvider(Protocol):
    name: str
    model_id: str

    def is_available(self) -> bool: ...

    def chat_json(self, messages: list[dict[str, Any]] | str, schema: dict[str, Any], *, name: str = "answer",
                  reasoning: str = "none", max_tokens: int = 4096, temperature: float = 0.2) -> dict[str, Any]: ...


def _messages(messages: list[dict[str, Any]] | str) -> list[dict[str, Any]]:
    return [{"role": "user", "content": messages}] if isinstance(messages, str) else messages


class LocalOpenAIProvider:
    """The local model through local_llm (streamed, cancellable, bounded by the stage's deadline)."""

    name = "local"

    def __init__(self, base_url: str, model: str, timeout: float = 1800.0, **stream_options: Any) -> None:
        self.base_url, self.model_id, self.timeout = base_url, model, timeout
        self.stream_options = stream_options  # stream / deadline / should_stop / on_tokens / read_timeout

    def is_available(self) -> bool:
        return local_llm.loaded_model(self.base_url, self.model_id) is not None

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
        return local_llm.chat(self.base_url, self.model_id, messages, timeout=self.timeout,
                              **{**self.stream_options, **kwargs})

    def chat_json(self, messages: list[dict[str, Any]] | str, schema: dict[str, Any], *, name: str = "answer",
                  reasoning: str = "none", max_tokens: int = 4096, temperature: float = 0.2) -> dict[str, Any]:
        conversation = _messages(messages)
        result = local_llm.chat_json(self.base_url, self.model_id, conversation[-1]["content"], schema,
                                     messages=conversation, name=name, reasoning=reasoning, temperature=temperature,
                                     max_tokens=max_tokens, timeout=self.timeout, **self.stream_options)
        return {"data": result["data"], "usage": result.get("usage") or {}, "model": self.model_id,
                "speed": result.get("speed")}


_GEMINI_KEYS = {"type", "format", "description", "nullable", "enum", "maxItems", "minItems", "properties",
                "required", "items", "propertyOrdering"}


def to_gemini_schema(node: Any) -> Any:
    """Standard JSON Schema → Gemini's responseSchema (upper-case types, only the keys Gemini accepts)."""
    if isinstance(node, dict):
        result = {}
        for key, value in node.items():
            if key not in _GEMINI_KEYS:
                continue
            if key == "type" and isinstance(value, str):
                result[key] = value.upper()
            elif key == "properties" and isinstance(value, dict):
                result[key] = {k: to_gemini_schema(v) for k, v in value.items()}
            else:
                result[key] = to_gemini_schema(value)
        return result
    if isinstance(node, list):
        return [to_gemini_schema(v) for v in node]
    return node


class GeminiProvider:
    """Gemini without Google Search (structured answers: the direct report fallback, the restructuring, the repair).
    The grounded report keeps its own call (research.grounded_call), which also returns the sources."""

    name = "gemini"

    def __init__(self, api_key: str, model: str, timeout: float = 150.0) -> None:
        self.api_key, self.model_id, self.timeout = api_key, model, timeout

    @classmethod
    def from_settings(cls, settings: Any, model: str | None = None) -> "GeminiProvider":
        """The key and model in effect: `settings` already carry the runtime override of the chosen profile
        (runtime_settings.apply_gemini_override); `model` = the model chosen for this generation."""
        return cls(settings.GEMINI_API_KEY, model or settings.GEMINI_RESEARCH_MODEL or settings.GEMINI_MODEL)

    def is_available(self) -> bool:
        return bool(self.api_key)

    def generation_config(self, schema: dict[str, Any] | None, max_tokens: int, temperature: float,
                          thinking_budget: int | None = None) -> dict[str, Any]:
        config: dict[str, Any] = {"temperature": temperature, "maxOutputTokens": max_tokens}
        if schema is not None:
            config.update(responseMimeType="application/json", responseSchema=to_gemini_schema(schema))
        # 2.5 models: a thinking budget; 0 (off) only exists on the Flash models
        if self.model_id.startswith("gemini-2.5") and thinking_budget is not None and                 (thinking_budget > 0 or "flash" in self.model_id):
            config["thinkingConfig"] = {"thinkingBudget": thinking_budget}
        return config

    def generate_text(self, prompt: str, config: dict[str, Any]) -> str:
        payload = gemini_client.generate(self.model_id, self.api_key, {"contents": [{"parts": [{"text": prompt}]}],
                                                                       "generationConfig": config},
                                         timeout=self.timeout)
        text = gemini_client.extract_text(payload)  # the "thought" parts are skipped
        if not text.strip():
            candidate = (payload.get("candidates") or [{}])[0]
            raise gemini_client.GeminiError(f"Gemini returned no text (finishReason={candidate.get('finishReason')})")
        return text

    def chat_json(self, messages: list[dict[str, Any]] | str, schema: dict[str, Any], *, name: str = "answer",
                  reasoning: str = "none", max_tokens: int = 4096, temperature: float = 0.2) -> dict[str, Any]:
        prompt = messages if isinstance(messages, str) else "\n\n".join(m.get("content") or "" for m in messages)
        thinking = 0 if reasoning in ("", "none") else 4096
        text = self.generate_text(prompt, self.generation_config(schema, max_tokens, temperature, thinking))
        try:
            data = json.loads(text, strict=False)
        except ValueError:
            import json_repair

            data = json_repair.loads(text)
        if not isinstance(data, dict):
            raise gemini_client.GeminiError("Gemini did not return a JSON object")
        return {"data": data, "usage": {}, "model": self.model_id, "speed": None}
