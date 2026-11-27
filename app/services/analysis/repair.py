"""Targeted repair of the sentences with unverified figures (ANL-20).

After the report is written and its figures checked, the sentences that still hold a red figure (found neither in the
verified data, nor among the figures the app calculated, nor in the sources read) go back to the model in ONE short
call: replace each red figure with an id of a calculated figure {F…} or a value from the verified data, or drop it
and rephrase. No new figures and no ranges ("between X and Y"). The app re-checks every rewritten sentence and keeps
it only if it has fewer red figures and no new unverified one; otherwise the original stays.

The catalysts are not repaired: they come from the news, so their figures are expected to be outside the data.
v2 (WP-05): the red figures come straight from verify_text() (tokens with their state, no HTML parsed back), the
verdict sentences and the figures with the wrong sign ("+15%" where the data says −15%) are repaired first.
By default only the local model's reports are repaired (REPORT_REPAIR=local); with Gemini the call would use one of
the ~20 free daily requests (REPORT_REPAIR=all to allow it, off to disable).
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable

from app.core.i18n import language_name
from app.services import local_llm
from app.services.analysis.facts import facts_block, substitute_text
from app.services.analysis.verify import NumberChecker, verify_text

logger = logging.getLogger(__name__)

MAX_SENTENCES = 12

REPAIR_PROMPT = """Some sentences of an equity report contain figures that could not be verified. Rewrite ONLY these
sentences. For every unverified figure (listed after each sentence; "wrong sign" = the data has the same number with the
opposite sign, e.g. a decline written as growth):
- if a figure calculated by the app (list below) states the same thing, write its id in braces, e.g. {{F3}};
- else, if the verified data (below) holds the value, write that value;
- else remove the figure and rephrase the sentence without it.
Do not add any other figure. Never write ranges or alternatives ("between X and Y", "X to Y"). Keep the meaning,
the length (max. 40 words) and the language ({language}). Keep the other figures of the sentence unchanged.

FIGURES CALCULATED BY THE APP:
{facts}

VERIFIED DATA (USD):
{verified}

SENTENCES:
{sentences}

Answer ONLY with JSON: {{"fixes": [{{"id": <sentence number>, "text": "<the rewritten sentence>"}}]}}"""

REPAIR_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"fixes": {"type": "array", "items": {
        "type": "object", "properties": {"id": {"type": "integer"}, "text": {"type": "string"}},
        "required": ["id", "text"]}}},
    "required": ["fixes"],
}

# (section, field) of the report texts that are checked against the data (catalysts excluded: they come from news)
_FIELDS: tuple[tuple[str, str], ...] = (("fundamentals", "text"), ("sector", "finding"),
                                        ("strengths", "detail"), ("risks", "detail"))


def _locations(report: dict[str, Any]) -> list[tuple[tuple[Any, ...], str]]:
    """Every checked text of the report with its path: ("verdict", axis, "reason"), ("summary",), (section, i, field)."""
    found: list[tuple[tuple[Any, ...], str]] = []
    for axis, value in (report.get("verdict") or {}).items():
        if isinstance(value, dict) and value.get("reason"):
            found.append((("verdict", axis, "reason"), value["reason"]))
    if report.get("summary"):
        found.append((("summary",), report["summary"]))
    for section, field in _FIELDS:
        for i, item in enumerate(report.get(section) or []):
            if isinstance(item, dict) and item.get(field):
                found.append(((section, i, field), item[field]))
    return found


def _set(report: dict[str, Any], path: tuple[Any, ...], text: str) -> None:
    node: Any = report
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = text


Checkers = tuple[NumberChecker, NumberChecker | None, NumberChecker | None]


def red_sentences(report: dict[str, Any], checkers: Checkers) -> list[dict[str, Any]]:
    """The checked texts that hold a red figure, with those figures as written; the verdict reasons and the
    sentences with a wrong sign first (the dealbreakers of the quality gate)."""
    result = []
    for path, text in _locations(report):
        verified = verify_text(text, checkers)
        flags = verified.flags
        if flags:
            result.append({"path": path, "text": text, "flags": len(flags),
                           "red": [t.raw.strip() for t in flags if t.state == "flag"],
                           "wrong_sign": [t.raw.strip() for t in verified.sign_errors]})
    result.sort(key=lambda item: (item["path"][0] != "verdict", not item["wrong_sign"]))
    return result[:MAX_SENTENCES]


def build_prompt(items: list[dict[str, Any]], facts: list[dict[str, Any]], verified: dict[str, Any], lang: str) -> str:
    lines = []
    for i, item in enumerate(items, 1):
        problems = [f"unverified: {', '.join(item['red'])}"] if item["red"] else []
        if item.get("wrong_sign"):
            problems.append(f"wrong sign: {', '.join(item['wrong_sign'])}")
        lines.append(f"{i}. {item['text']}\n   {'; '.join(problems) or 'unverified: ?'}")
    return REPAIR_PROMPT.format(language=language_name(lang), facts=facts_block(facts),
                                verified=json.dumps(verified, ensure_ascii=False, separators=(",", ":"), default=str),
                                sentences="\n".join(lines))


def repair_report(report: dict[str, Any], facts: list[dict[str, Any]], verified: dict[str, Any],
                  checkers: Checkers, ask: Callable[[str], Any],
                  lang: str = "en") -> tuple[dict[str, Any], dict[str, Any]]:
    """(the report with the accepted fixes, a summary {tried, fixed, changes, seconds, error}).

    `ask(prompt)` returns the model's JSON ({"fixes": [...]}); it is only called when there are red figures."""
    items = red_sentences(report, checkers)
    summary: dict[str, Any] = {"tried": len(items), "fixed": 0, "changes": [], "seconds": 0.0, "error": None}
    if not items:
        return report, summary
    started = time.monotonic()
    try:
        answer = ask(build_prompt(items, facts, verified, lang)) or {}
    except local_llm.LocalLLMCancelled:
        raise
    except Exception as exc:  # the repair is optional: the report stays as it was
        logger.warning("report_repair_failed", extra={"error": str(exc)[:200]})
        summary.update(error=str(exc)[:200], seconds=round(time.monotonic() - started, 1))
        return report, summary
    repaired = json.loads(json.dumps(report))
    by_id = {f["id"]: f for f in facts}
    for fix in answer.get("fixes") or []:
        if not isinstance(fix, dict):
            continue
        try:
            index = int(fix.get("id")) - 1
        except (TypeError, ValueError):
            continue
        if not 0 <= index < len(items):
            continue
        unknown: list[str] = []
        text = substitute_text(str(fix.get("text") or "").strip(), by_id, lang, unknown)
        if not text or unknown or len(text) > 600:
            continue
        original = items[index]["text"]
        after = verify_text(text, checkers).stats
        # fewer red figures (wrong signs included), and the sentence still says something (not gutted to a few words)
        if after["flag"] < items[index]["flags"] and len(text) >= 0.4 * len(original):
            _set(repaired, items[index]["path"], text)
            summary["fixed"] += 1
            summary["changes"].append({"before": original, "after": text})
    summary["seconds"] = round(time.monotonic() - started, 1)
    return repaired, summary


GEMINI_REPAIR_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {"fixes": {"type": "ARRAY", "items": {
        "type": "OBJECT", "properties": {"id": {"type": "INTEGER"}, "text": {"type": "STRING"}},
        "required": ["id", "text"]}}},
    "required": ["fixes"],
}


def gemini_ask(api_key: str, model: str) -> Callable[[str], Any]:
    """One structured Gemini call (no search): counts as one request of the daily limit."""
    def ask(prompt: str) -> Any:
        from app.services import gemini_client  # imported here so tests can replace the client

        config: dict[str, Any] = {"temperature": 0, "maxOutputTokens": 4096, "responseMimeType": "application/json",
                                  "responseSchema": GEMINI_REPAIR_SCHEMA}
        if model.startswith("gemini-2.5-flash"):
            config["thinkingConfig"] = {"thinkingBudget": 0}
        payload = gemini_client.generate(model, api_key, {"contents": [{"parts": [{"text": prompt}]}],
                                                          "generationConfig": config}, timeout=90)
        return json.loads(gemini_client.extract_text(payload), strict=False)

    return ask


def local_ask(base_url: str, model: str, **stream_options: Any) -> Callable[[str], Any]:
    def ask(prompt: str) -> Any:
        return local_llm.chat_json(base_url, model, prompt, REPAIR_SCHEMA, name="reparare", reasoning="none",
                                   max_tokens=3072, **stream_options)["data"]

    return ask


def run_repair(report_data: dict[str, Any] | None, report: dict[str, Any], facts: list[dict[str, Any]],
               verified: dict[str, Any], source_numbers: list[float], settings: Any, lang: str, progress: Any,
               stream_options: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The repair step of a generation: which model (the one that wrote the report), the checkpoint of a resumed run,
    the stage shown in the progress panel. Returns (the report, the summary or None when the step does not apply)."""
    from app.services.analysis import progress as stages
    from app.services.analysis import quality

    mode = (getattr(settings, "REPORT_REPAIR", "local") or "local").lower()
    provider = report.get("provider")
    if not report_data or mode == "off" or (mode == "local" and provider != "local") or \
            provider not in ("local", "gemini"):
        return report_data, None
    saved = progress.saved(stages.REPAIR)
    if saved:
        progress.stage(stages.REPAIR, "reused")
        from app.services.analysis.schema import upgrade_report  # a stage saved before v3 has the old keys

        return upgrade_report(saved.get("report")) or report_data, saved.get("summary")
    checkers = quality.checkers({"verified_data": verified, "facts": facts, "source_numbers": source_numbers})
    if not red_sentences(report_data, checkers):
        progress.stage(stages.REPAIR, "skipped", "no unverified figures")
        return report_data, {"tried": 0, "fixed": 0, "changes": [], "seconds": 0.0, "error": None}
    if provider == "local":
        ask = local_ask(settings.LOCAL_LLM_URL, report.get("model") or settings.LOCAL_LLM_MODEL,
                        timeout=float(settings.LOCAL_LLM_TIMEOUT), **(stream_options or {}))
    else:
        if not settings.GEMINI_API_KEY:
            return report_data, None
        ask = gemini_ask(settings.GEMINI_API_KEY, report.get("model") or settings.GEMINI_MODEL)
    progress.stage(stages.REPAIR, "running")
    repaired, summary = repair_report(report_data, facts, verified, checkers, ask, lang)
    progress.stage(stages.REPAIR, "failed" if summary["error"] else "done",
                   summary["error"] or f"{summary['fixed']} of {summary['tried']} sentences fixed")
    progress.save(stages.REPAIR, {"report": repaired, "summary": summary}, summary["seconds"])
    return repaired, summary
