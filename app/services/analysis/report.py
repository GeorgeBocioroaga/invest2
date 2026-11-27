"""The analyst report: verified data (yfinance + SEC) + sources (SEC release, web, news) → structured report.

The rule: valuation, margins, history, consensus, balance sheet, analyst targets and insider data come only from
the VERIFIED DATA block; guidance and sector KPIs may come from cited sources ([S1] SEC release, [S2] the 10-Q /
10-K / 20-F text, [W…] web research, [n] news). Figures are then checked automatically against the data and the
source texts (see verify.py).
Prompts are in English; the report text is written in the language chosen on the page (`lang`).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from app.core.i18n import DEFAULT_LANGUAGE, language_name
from app.services import local_llm
from app.services.analysis import report_sectioned
from app.services.analysis.primary_sources import ids_hint, primary_ids, primary_links
from app.services.analysis.facts import build_facts, facts_block
from app.services.analysis.watch import METRIC_KEYS
from app.services.llm_provider import GeminiProvider, LocalOpenAIProvider
from app.services.analysis.research import grounded_call
from app.services.analysis.sectors import DEFAULT_PLAYBOOK, Playbook, search_hints, sector_section
from app.services.analysis.report_normalize import (  # noqa: F401 - re-exported (builder, views, tests)
    AXES,
    RATINGS,
    match_rating,
    normalize_report,
    report_is_usable,
    strip_citations,
)
from app.services.analysis.verified_data import build_verified_data, peer_comparison  # noqa: F401 - re-exported
from app.services.analysis.report_prompts import (  # noqa: F401 - re-exported (tests, older imports)
    CATALYST_FROM_DATA,
    CONFORM_PROMPT,
    FILING_BLOCK,
    LOCAL_REPORT_SCHEMA,
    LOCAL_WEB_SECTION,
    NEWS_LIMIT,
    NEWS_SECTION,
    NO_RELEASE,
    RELEASE_BLOCK,
    REPORT_PROMPT,
    REPORT_SCHEMA,
    WEB_SECTION,
    _schema_for_news,
)

logger = logging.getLogger(__name__)
ANSWER_HEADING = "\n### 4. ANSWER"


def build_report_prompt(symbol: str, profile: dict[str, Any], verified: dict[str, Any], sources_section: str,
                        playbook: Playbook | None = None, lang: str = DEFAULT_LANGUAGE) -> str:
    return REPORT_PROMPT.format(
        language=language_name(lang),
        symbol=symbol, name=profile.get("name") or symbol,
        sector=profile.get("sector") or "-", industry=profile.get("industry") or "-",
        as_of=datetime.now(tz=timezone.utc).date().isoformat(),
        # compact JSON (no indentation): ~20% fewer tokens, same content
        verified=json.dumps(verified, ensure_ascii=False, separators=(",", ":"), default=str),
        facts=facts_block(build_facts(verified)),
        sector_section=sector_section(playbook or DEFAULT_PLAYBOOK),
        sources_section=sources_section,
        metric_keys=", ".join(METRIC_KEYS),
    )


def build_report_context(symbol: str, profile: dict[str, Any], verified: dict[str, Any], sources_section: str,
                         playbook: Playbook | None = None, lang: str = DEFAULT_LANGUAGE) -> str:
    """Sections 1–3 of the prompt (data, sector, figures, sources, rules), without the answer format: the immutable
    prefix of the sectioned report, whose passes each ask for their own part."""
    return build_report_prompt(symbol, profile, verified, sources_section, playbook, lang).split(ANSWER_HEADING)[0]


def news_lines(news: list[dict[str, Any]], limit: int = NEWS_LIMIT) -> str:
    """"[1] 2026-11-12 · Reuters — title" for the RSS news (already ordered: major sources first)."""
    lines = []
    for i, item in enumerate(news[:limit], start=1):
        published = str(item.get("published") or "")[:10]
        lines.append(f"[{i}] {published or 'no date'} · {item.get('source') or '-'} — {item.get('title') or ''}")
    return "\n".join(lines) or "(no recent news)"


def release_block(release: dict[str, Any] | None, filing: dict[str, Any] | None = None) -> str:
    """[S1] the earnings release (8-K or 6-K) and [S2] the 10-Q / 10-K / 20-F text, as they go in the prompt."""
    block = RELEASE_BLOCK.format(form=release.get("form") or "8-K", filed=release["filed"],
                                 text=release["text"]) if release else NO_RELEASE
    if filing:
        block += "\n" + FILING_BLOCK.format(form=filing["form"], period=filing.get("period") or "?",
                                             filed=filing["filed"], text=filing["text"])
    return block


def notes_lines(web: dict[str, Any]) -> str:
    """"- [W3] AI demand: fact (reuters.com, 2026-11-02)" — the model's notes, with the source and its date."""
    by_id = {s["id"]: s for s in web.get("sources") or []}
    lines = []
    for note in web.get("notes") or []:
        source = by_id.get(note["source"]) or {}
        meta = ", ".join(x for x in (source.get("source") or source.get("domain"), source.get("date")) if x)
        lines.append(f"- [{note['source']}] {note['theme']}: {note['fact']}" + (f" ({meta})" if meta else ""))
    return "\n".join(lines) or "(nothing found)"


def local_sources_section(news: list[dict[str, Any]], release: dict[str, Any] | None,
                          web: dict[str, Any] | None, filing: dict[str, Any] | None = None) -> str:
    common = {"release": release_block(release, filing), "news": news_lines(news),
              "release_id": ids_hint(release, filing)}
    if web is None:
        return NEWS_SECTION.format(**common)
    return LOCAL_WEB_SECTION.format(notes=notes_lines(web), gaps="; ".join(web.get("gaps") or []) or "none",
                                    **common)


def cited_web_ids(web: dict[str, Any] | None) -> list[str]:
    """The W… ids used in the notes, in order of appearance (only these can be cited in the report)."""
    ids: list[str] = []
    for note in (web or {}).get("notes") or []:
        if note["source"].startswith("W") and note["source"] not in ids:
            ids.append(note["source"])
    return ids


def report_sources(news: list[dict[str, Any]], release: dict[str, Any] | None,
                   web: dict[str, Any] | None, filing: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The source links shown under the report: the SEC release and filing text, the pages behind the notes, the
    RSS news."""
    sources = primary_links(release, filing)
    by_id = {s["id"]: s for s in (web or {}).get("sources") or []}
    for sid in cited_web_ids(web):
        source = by_id[sid]
        meta = ", ".join(x for x in (source.get("source") or source.get("domain"), source.get("date")) if x)
        sources.append({"title": f"[{sid}] {source['title']} ({meta})", "uri": source["url"]})
    sources += [{"title": f"[{i}] {n.get('title')} ({n.get('source') or '-'})", "uri": n.get("url")}
                for i, n in enumerate(news[:NEWS_LIMIT], start=1) if n.get("url")]
    return sources


def run_report_local(symbol: str, profile: dict[str, Any], verified: dict[str, Any], news: list[dict[str, Any]],
                     base_url: str, model: str, reasoning: str = "none", timeout: float = 1800.0,
                     playbook: Playbook | None = None, release: dict[str, Any] | None = None,
                     web: dict[str, Any] | None = None, lang: str = DEFAULT_LANGUAGE, sectioned: bool = False,
                     progress: Any = None, filing: dict[str, Any] | None = None,
                     **stream_options: Any) -> dict[str, Any]:
    """The report written by the local model (LocalOpenAIProvider: LM Studio, Ollama, llama-server…): the same
    verified data, plus the SEC release, the RSS news and (optionally) the notes of its own internet research; the
    JSON schema is enforced while generating.

    `sectioned` (LOCAL_LLM_SECTIONED): 3 short passes with a KV-cache-friendly prefix and a checkpoint each
    (report_sectioned.py, `progress` = the run's checkpoints); otherwise one answer. `stream_options` (stream /
    deadline / should_stop / on_tokens / read_timeout) go to every call. When the deadline cuts the single answer
    short, the partial JSON is kept if it still makes a usable report (`partial` = True); otherwise LocalLLMTimeout
    propagates."""
    playbook = playbook or DEFAULT_PLAYBOOK
    sources_section = local_sources_section(news, release, web, filing)
    extra = cited_web_ids(web) + primary_ids(release, filing)
    schema = _schema_for_news(len(news[:NEWS_LIMIT]), extra, playbook)
    sources = report_sources(news, release, web, filing)
    provider = LocalOpenAIProvider(base_url, model, timeout=timeout, **stream_options)
    if sectioned:
        context = build_report_context(symbol, profile, verified, sources_section, playbook, lang)
        result = report_sectioned.run_sectioned(provider, context, schema, reasoning, progress)
        return {"data": result["data"], "sources": sources, "provider": "local", "model": model,
                "usage": result["usage"], "speed": result["speed"], "partial": result["partial"],
                "sectioned": result["passes"]}
    prompt = build_report_prompt(symbol, profile, verified, sources_section, playbook, lang)
    # "thinking" tokens count in the same budget as the answer
    max_tokens = 8192 if reasoning in ("", "none") else 16384  # with thinking: a context of at least 32768
    try:
        result = provider.chat_json(prompt, schema, name="raport_analist", reasoning=reasoning, max_tokens=max_tokens)
    except local_llm.LocalLLMTimeout as exc:
        data = local_llm.repair_partial_json(exc.partial)
        if data and report_is_usable(normalize_report(data)):
            logger.warning("local_report_partial_kept", extra={"symbol": symbol, "chars": len(exc.partial)})
            return {"data": data, "sources": sources, "provider": "local", "model": model, "usage": {},
                    "partial": True}
        raise
    return {"data": result["data"], "sources": sources, "provider": "local", "model": model,
            "usage": result["usage"], "speed": result.get("speed")}


def run_report(symbol: str, profile: dict[str, Any], verified: dict[str, Any], api_key: str, model: str,
               playbook: Playbook | None = None, release: dict[str, Any] | None = None,
               lang: str = DEFAULT_LANGUAGE, filing: dict[str, Any] | None = None) -> dict[str, Any]:
    playbook = playbook or DEFAULT_PLAYBOOK
    name = profile.get("short_name") or profile.get("name") or symbol
    section = WEB_SECTION.format(release=release_block(release, filing),
                                 hints=search_hints(playbook, name, symbol, datetime.now(tz=timezone.utc).year))
    result = grounded_call(build_report_prompt(symbol, profile, verified, section, playbook, lang), api_key, model)
    if not report_is_usable(normalize_report(result["data"])):
        # The model chose another structure: restructure it with an enforced schema (no search, no new content)
        result["data"] = conform_report(result["data"], api_key, model)
        result["conformed"] = True
    if release or filing:
        result["sources"] = primary_links(release, filing) + list(result.get("sources") or [])
    result.setdefault("grounded", True)
    return result


def run_report_gemini_direct(symbol: str, profile: dict[str, Any], verified: dict[str, Any],
                             news: list[dict[str, Any]], api_key: str, model: str,
                             playbook: Playbook | None = None, release: dict[str, Any] | None = None,
                             lang: str = DEFAULT_LANGUAGE, filing: dict[str, Any] | None = None) -> dict[str, Any]:
    """Structured Gemini report without Google Search (fallback when a free-tier key has no Search grounding quota).
    Uses the same verified data, SEC release and filing text and RSS news as the local model (GeminiProvider: the
    "thought"
    parts of the answer are skipped)."""
    from app.services.analysis.research import parse_json_response, repair_json_locally

    playbook = playbook or DEFAULT_PLAYBOOK
    provider = GeminiProvider(api_key, model)
    prompt = build_report_prompt(symbol, profile, verified, local_sources_section(news, release, None, filing),
                                 playbook, lang)
    text = provider.generate_text(prompt, provider.generation_config(REPORT_SCHEMA, 32768, 0.2, thinking_budget=4096))
    try:
        data = parse_json_response(text)
    except ValueError:
        data = repair_json_locally(text)
        if data is None:
            raise
    if not report_is_usable(normalize_report(data)):
        data = conform_report(data, api_key, model)
    return {"data": data, "sources": report_sources(news, release, None, filing), "grounded": False}


def conform_report(raw: Any, api_key: str, model: str) -> dict[str, Any]:
    """The answer moved into the enforced schema by one more call (no search, no new content)."""
    provider = GeminiProvider(api_key, model, timeout=90)
    prompt = CONFORM_PROMPT + json.dumps(raw, ensure_ascii=False, default=str)
    data = json.loads(provider.generate_text(prompt, provider.generation_config(REPORT_SCHEMA, 16384, 0,
                                                                                 thinking_budget=0)), strict=False)
    return data if isinstance(data, dict) else {}
