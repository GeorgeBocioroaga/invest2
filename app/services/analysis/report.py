"""The analyst report: verified data (yfinance + SEC) + sources (SEC release, web, news) → structured report.

The rule: valuation, margins, history, consensus, balance sheet, analyst targets and insider data come only from
the VERIFIED DATA block; guidance and sector KPIs may come from cited sources ([S1] SEC release, [W…] web research,
[n] news). Figures are then checked automatically against the data and the source texts (see verify.py).
Prompts are in English; the report text is written in the language chosen on the page (`lang`).
"""

from __future__ import annotations

import copy
import json
import logging
from datetime import datetime, timezone
from typing import Any

from app.core.i18n import DEFAULT_LANGUAGE, language_name
from app.services import local_llm
from app.services.analysis.facts import build_facts, facts_block
from app.services.analysis.research import grounded_call
from app.services.analysis.sectors import DEFAULT_PLAYBOOK, Playbook, search_hints, sector_section
from app.services.analysis.report_normalize import (  # noqa: F401 - re-exported
    AXES,
    RATINGS,
    RATING_STEMS,
    _AXIS_KEYS,
    _CITE_RE,
    _FIELD_ALIASES,
    _MOTIV_KEYS,
    _RATING_KEYS,
    _SECTION_KEYS,
    _canon_key,
    _items,
    _pick,
    _plain,
    _text,
    _unwrap,
    _verdict_entry,
    canonicalize,
    match_rating,
    normalize_report,
    report_is_usable,
    strip_citations,
)
from app.services.analysis.verified_data import (  # noqa: F401 - re-exported
    HEALTH_KEYS,
    VERIFIED_KEYS,
    _MULTIPLES,
    _pct100,
    _period_labels,
    _round,
    build_verified_data,
    english_keys,
    health_summary,
    holders_summary,
    insiders_summary,
    peer_comparison,
    targets_summary,
)

logger = logging.getLogger(__name__)

REPORT_PROMPT = """You are a senior equity analyst (fundamental analysis, 6–12 month horizon). Analyze {symbol} — {name}, sector {sector} / {industry}.

### 1. VERIFIED DATA (as of {as_of}, amounts in USD) — the ONLY source for these figures
```json
{verified}
```
Null fields are unavailable. "valuation_benchmarks" holds the peers from the same industry and their median, and
"valuation_benchmarks.vs_peer_median" states, already computed, whether each metric is above or below the median and
what that means (for multiples: above = more expensive). Use it for comparisons; do not compare the numbers yourself.
"financial_health" holds the balance sheet for the last two fiscal years and the Piotroski F score (0–9, higher =
healthier), Altman Z / Z'' (bankruptcy risk; safe / grey / distress zone) and Beneish M (above −1.78 = possible
earnings manipulation). "analyst_price_targets" holds the consensus and the latest analyst actions, with date and firm.
"insiders" holds trades by officers and directors from SEC Form 4 filings (90 days and 12 months): open-market buys
are a stronger signal than sales, and sales under 10b5-1 plans are scheduled months ahead and say little. "holders"
holds the ownership structure from 13F filings (quarterly, up to 45 days late).

{sector_section}

### 1c. FIGURES CALCULATED BY THE APP (from Section 1) — cite them by id
{facts}

{sources_section}

### 3. ACCURACY RULES
- Valuation, margins, quarterly history, consensus estimates, balance sheet, analyst targets and insider data come ONLY
  from Section 1. For a figure listed in Section 1c (growth, upside to the targets, distance from the 52-week range,
  revisions, peer comparison, net cash), write its id in braces instead of the number, e.g. "upside of {{F1}} to the
  mean target": the app inserts the exact value. Do not recompute those. Other simple calculations are allowed with
  the formula shown (e.g. "PEG = 18.8 / 35 = 0.54").
- Company guidance and sector KPIs (e.g. data center revenue, capex, backlog) may come from the Section 2 sources,
  with the source in "evidence" (e.g. "[S1]", "[W3]", "[4]"). Do not write figures without a source.
- If a source contradicts Section 1, keep Section 1 and note the discrepancy in "discrepancies".
- If a metric is missing, say it is unavailable. Do not estimate or invent.
- Every statement in "fundamentals", "sector", "strengths" and "risks" has "evidence": the Section 1 field name
  (e.g. "pe_forward vs. peer_median.pe_forward") or the source ([S1], [W3], [n]).
- No personalized advice and no price targets of your own.
- Write every text value in {language}, concisely (max. 25 words per item; max. 40 in "sector"). Keep the JSON keys,
  the rating words, the theme names and the source ids exactly as specified (in English). Do NOT use straight double
  quotes (") inside texts; use ' instead.

### 4. ANSWER — ONLY valid JSON with the structure below.
Text between < > is an INSTRUCTION: replace it with real content about {symbol}; do not copy it.
```json
{{
  "verdict": {{
    "valuation": {{"rating": "<one of: cheap / fair / expensive>", "reason": "<one sentence with figures: multiples vs. growth and vs. peers>"}},
    "momentum": {{"rating": "<one of: positive / neutral / negative>", "reason": "<one sentence: surprises, estimate revisions, news>"}},
    "confidence": {{"rating": "<one of: high / medium / low>", "reason": "<one sentence: which data is missing or uncertain>"}}
  }},
  "summary": "<3-4 sentences: valuation + momentum>",
  "fundamentals": [{{"text": "<observation with figures>", "evidence": "<Section 1 field name>"}}],
  "sector": [{{"theme": "<theme from Section 1b>", "finding": "<what the data and sources show, with figures and period>", "evidence": "<field or [S1] / [W3] / [n]>"}}],
  "catalysts": [{{"date": "<YYYY-MM-DD>", "text": "<the event>", "effect": "<likely effect>", "source": "1"}}],
  "strengths": [{{"title": "<short title>", "detail": "<why it matters and why it could last>", "evidence": "<field or [n]>"}}],
  "risks": [{{"title": "<short title>", "detail": "<what could go wrong>", "evidence": "<field or [n]>", "signal": "<the early signal that it is happening>"}}],
  "watch": [{{"indicator": "<metric>", "threshold": "<numeric threshold>", "when": "<report / month>"}}],
  "discrepancies": ["<discrepancy; empty list if none>"],
  "sources": [{{"n": "1", "title": "<article title>", "publication": "<publication>", "date": "<YYYY-MM-DD>"}}]
}}
```
"rating" is REQUIRED on every axis and holds exactly ONE word from its list (e.g. "expensive").
"fundamentals": 4–6 items (valuation vs. benchmarks, profitability, growth, balance-sheet health with the
Piotroski/Altman/Beneish scores, debt and liquidity, cash-flow quality and shareholder dilution; insider trades and
changes among large holders only if notable).
"sector": one item for EACH theme of Section 1b, in the same order, with "theme" copied exactly.
"catalysts": 3–5, including recent rating / price-target changes from "analyst_price_targets" (with date and firm).
"strengths": EXACTLY 3. "risks": EXACTLY 3. "watch": 3–4, measurable (metric + threshold + when)."""

# Section 2 of the prompt: Gemini searches the web itself (Google Search); the local model gets the SEC release,
# the RSS news and, if it searched the internet, its own research notes (see web_research.py)
WEB_SECTION = """### 2. SOURCES
{release}
WEB SEARCH (Google Search) — recent facts and guidance, each with a date and a source [n]:
- The latest quarterly report and earnings call (even if up to 90 days ago): guidance, management commentary, price reaction.
- Events of the last 30 days: products, contracts, acquisitions, management changes, lawsuits, regulation, supply chain, competition.
- Rating and price-target changes of the last 30 days.
- The Section 1b themes, especially the sector KPIs.
Prefer primary sources (company releases, SEC, the call transcript), then Reuters, Bloomberg, CNBC, WSJ.
{hints}"""

NEWS_SECTION = """### 2. SOURCES — the only ones for events, guidance and sector KPIs
You have no internet access: do not add events or figures from memory (they may be outdated).
{release}
RECENT NEWS (Google News / Yahoo Finance RSS), cited by their number [n]:
{news}
A catalyst's "source" is the news number, {release_id}or "analyst_price_targets" for rating changes (Section 1).
"sources" lists only the news items you cite, with the same number."""

LOCAL_WEB_SECTION = """### 2. SOURCES — the only ones for events, guidance and sector KPIs
Do not add events or figures from memory (they may be outdated).
{release}
YOUR INTERNET RESEARCH (notes, each with its source):
{notes}
Themes with nothing found: {gaps}
RECENT NEWS (Google News / Yahoo Finance RSS), cited by their number [n]:
{news}
A catalyst's "source" is the news number, a W… id, {release_id}or "analyst_price_targets" for rating changes
(Section 1). "sources" lists the sources you cite: "n" is the news number or the id (e.g. W3, S1)."""

RELEASE_BLOCK = """[S1] The company's EARNINGS RELEASE (SEC 8-K, {filed}) — primary source for guidance and segments:
{text}"""
NO_RELEASE = "(The SEC earnings release is not available.)"
NEWS_LIMIT = 10  # RSS news in the local model's prompt (deduplicated; ANL-21: a small context)

# Internal axis keys (stored in saved reports) → the English key used in the prompt and schema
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
    )


def news_lines(news: list[dict[str, Any]], limit: int = NEWS_LIMIT) -> str:
    """"[1] 2026-11-12 · Reuters — title" for the RSS news (already ordered: major sources first)."""
    lines = []
    for i, item in enumerate(news[:limit], start=1):
        published = str(item.get("published") or "")[:10]
        lines.append(f"[{i}] {published or 'no date'} · {item.get('source') or '-'} — {item.get('title') or ''}")
    return "\n".join(lines) or "(no recent news)"


def release_block(release: dict[str, Any] | None) -> str:
    return RELEASE_BLOCK.format(filed=release["filed"], text=release["text"]) if release else NO_RELEASE


def notes_lines(web: dict[str, Any]) -> str:
    """"- [W3] AI demand: fact (reuters.com, 2026-11-02)" — the model's notes, with the source and its date."""
    by_id = {s["id"]: s for s in web.get("sources") or []}
    lines = []
    for note in web.get("notes") or []:
        source = by_id.get(note["sursa"]) or {}
        meta = ", ".join(x for x in (source.get("source") or source.get("domain"), source.get("date")) if x)
        lines.append(f"- [{note['sursa']}] {note['tema']}: {note['fapt']}" + (f" ({meta})" if meta else ""))
    return "\n".join(lines) or "(nothing found)"


def local_sources_section(news: list[dict[str, Any]], release: dict[str, Any] | None,
                          web: dict[str, Any] | None) -> str:
    common = {"release": release_block(release), "news": news_lines(news),
              "release_id": '"S1" (the release), ' if release else ""}
    if web is None:
        return NEWS_SECTION.format(**common)
    return LOCAL_WEB_SECTION.format(notes=notes_lines(web), gaps="; ".join(web.get("gaps") or []) or "none",
                                    **common)


def cited_web_ids(web: dict[str, Any] | None) -> list[str]:
    """The W… ids used in the notes, in order of appearance (only these can be cited in the report)."""
    ids: list[str] = []
    for note in (web or {}).get("notes") or []:
        if note["sursa"].startswith("W") and note["sursa"] not in ids:
            ids.append(note["sursa"])
    return ids


def report_sources(news: list[dict[str, Any]], release: dict[str, Any] | None,
                   web: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The source links shown under the report: the SEC release, the pages behind the notes, the RSS news."""
    sources = []
    if release:
        sources.append({"title": f"[S1] Earnings release (SEC 8-K, {release['filed']}): {release.get('title') or ''}",
                        "uri": release["url"]})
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
                     web: dict[str, Any] | None = None, lang: str = DEFAULT_LANGUAGE,
                     **stream_options: Any) -> dict[str, Any]:
    """The report written by the local model (LM Studio): the same verified data, plus the SEC release, the RSS news
    and (optionally) the notes of its own internet research; the JSON schema is enforced while generating.

    `stream_options` (stream / deadline / should_stop / on_tokens / read_timeout) go to local_llm.chat. When the
    deadline cuts the answer short, the partial JSON is repaired and kept if it still makes a usable report
    (`partial` = True); otherwise LocalLLMTimeout propagates."""
    playbook = playbook or DEFAULT_PLAYBOOK
    prompt = build_report_prompt(symbol, profile, verified, local_sources_section(news, release, web), playbook, lang)
    extra = cited_web_ids(web) + (["S1"] if release else [])
    schema = _schema_for_news(len(news[:NEWS_LIMIT]), extra, playbook)
    # "thinking" tokens count in the same budget as the answer
    max_tokens = 8192 if reasoning in ("", "none") else 16384  # with thinking: a context of at least 32768
    sources = report_sources(news, release, web)
    try:
        result = local_llm.chat_json(base_url, model, prompt, schema, name="raport_analist", reasoning=reasoning,
                                     max_tokens=max_tokens, timeout=timeout, **stream_options)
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
               lang: str = DEFAULT_LANGUAGE) -> dict[str, Any]:
    playbook = playbook or DEFAULT_PLAYBOOK
    name = profile.get("short_name") or profile.get("name") or symbol
    section = WEB_SECTION.format(release=release_block(release),
                                 hints=search_hints(playbook, name, symbol, datetime.now(tz=timezone.utc).year))
    result = grounded_call(build_report_prompt(symbol, profile, verified, section, playbook, lang), api_key, model)
    if not report_is_usable(normalize_report(result["data"])):
        # The model chose another structure: restructure it with an enforced schema (no search, no new content)
        result["data"] = conform_report(result["data"], api_key, model)
        result["conformed"] = True
    if release:
        result["sources"] = [{"title": f"[S1] Earnings release (SEC 8-K, {release['filed']})",
                              "uri": release["url"]}] + list(result.get("sources") or [])
    result.setdefault("grounded", True)
    return result


def run_report_gemini_direct(symbol: str, profile: dict[str, Any], verified: dict[str, Any],
                             news: list[dict[str, Any]], api_key: str, model: str,
                             playbook: Playbook | None = None, release: dict[str, Any] | None = None,
                             lang: str = DEFAULT_LANGUAGE) -> dict[str, Any]:
    """Structured Gemini report without Google Search (fallback when a free-tier key has no Search grounding quota).
    Uses the same verified data, SEC 8-K release and RSS news as the local model."""
    from app.services import gemini_client
    from app.services.analysis.research import parse_json_response, repair_json_locally

    playbook = playbook or DEFAULT_PLAYBOOK
    prompt = build_report_prompt(symbol, profile, verified, local_sources_section(news, release, None), playbook, lang)
    config: dict[str, Any] = {
        "temperature": 0.2,
        "maxOutputTokens": 32768,
        "responseMimeType": "application/json",
        "responseSchema": REPORT_SCHEMA,
    }
    if model.startswith("gemini-2.5"):
        config["thinkingConfig"] = {"thinkingBudget": 4096}
    payload = gemini_client.generate(model, api_key, {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": config,
    }, timeout=150.0)
    text = gemini_client.extract_text(payload)
    if not text.strip():
        candidate = (payload.get("candidates") or [{}])[0]
        raise RuntimeError(f"Gemini returned no text (finishReason={candidate.get('finishReason')})")
    try:
        data = parse_json_response(text)
    except ValueError:
        data = repair_json_locally(text)
        if data is None:
            raise
    if not report_is_usable(normalize_report(data)):
        data = conform_report(data, api_key, model)
    return {"data": data, "sources": report_sources(news, release, None), "grounded": False}


# ── Schemă impusă (plasă de siguranță) ───────────────────────────────────────

def _str() -> dict[str, Any]:
    return {"type": "STRING"}


def _obj(fields: tuple[str, ...]) -> dict[str, Any]:
    return {"type": "OBJECT", "properties": {f: _str() for f in fields}, "required": list(fields)}


def _rating(axis: str) -> dict[str, Any]:
    return {"type": "OBJECT", "properties": {"rating": {"type": "STRING", "enum": list(RATINGS[axis])}, "reason": _str()},
            "required": ["rating", "reason"]}


REPORT_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "verdict": {"type": "OBJECT", "properties": {AXES[axis]: _rating(axis) for axis in RATINGS},
                    "required": list(AXES.values())},
        "summary": _str(),
        "fundamentals": {"type": "ARRAY", "items": _obj(("text", "evidence"))},
        "sector": {"type": "ARRAY", "items": _obj(("theme", "finding", "evidence"))},
        "catalysts": {"type": "ARRAY", "items": _obj(("date", "text", "effect", "source"))},
        "strengths": {"type": "ARRAY", "items": _obj(("title", "detail", "evidence"))},
        "risks": {"type": "ARRAY", "items": _obj(("title", "detail", "evidence", "signal"))},
        "watch": {"type": "ARRAY", "items": _obj(("indicator", "threshold", "when"))},
        "discrepancies": {"type": "ARRAY", "items": _str()},
        "sources": {"type": "ARRAY", "items": _obj(("n", "title", "publication", "date"))},
    },
    "required": ["verdict", "summary", "fundamentals", "sector", "catalysts", "strengths", "risks", "watch",
                 "discrepancies", "sources"],
}


def _local_schema() -> dict[str, Any]:
    """The same schema in standard JSON Schema, with the item counts from the prompt enforced while generating."""
    schema = local_llm.to_json_schema(REPORT_SCHEMA)
    for field, low, high in (("fundamentals", 4, 6), ("catalysts", 0, 5), ("strengths", 3, 3),
                             ("risks", 3, 3), ("watch", 3, 4)):
        schema["properties"][field].update({"minItems": low, "maxItems": high})
    return schema


LOCAL_REPORT_SCHEMA = _local_schema()
CATALYST_FROM_DATA = "analyst_price_targets"


def _schema_for_news(count: int, extra_ids: list[str] | tuple[str, ...] = (),
                     playbook: Playbook | None = None) -> dict[str, Any]:
    """A catalyst's source can only be a news item given, a source from the notes (W…, S1) or the analyst data;
    the "sector" section has exactly the profile's themes, in order (no invented values)."""
    schema = copy.deepcopy(LOCAL_REPORT_SCHEMA)
    allowed = [str(i) for i in range(1, count + 1)] + list(extra_ids) + [CATALYST_FROM_DATA]
    schema["properties"]["catalysts"]["items"]["properties"]["source"] = {"type": "string", "enum": allowed}
    themes = (playbook or DEFAULT_PLAYBOOK).themes
    sector = schema["properties"]["sector"]
    sector.update({"minItems": len(themes), "maxItems": len(themes)})
    sector["items"]["properties"]["theme"] = {"type": "string", "enum": themes}
    return schema


CONFORM_PROMPT = """Move the content of the report below into the required JSON schema. Do NOT add information, do
NOT invent and do NOT rephrase: only put each piece of information into the right field (e.g. "Valuation_description"
→ verdict.valuation.reason, "description" → text/detail). Fields with no information stay an empty string or list.
Keep the language of the texts as it is.

REPORT:
"""


def conform_report(raw: Any, api_key: str, model: str) -> dict[str, Any]:
    from app.services import gemini_client  # import local, ca testele să poată înlocui clientul

    config: dict[str, Any] = {"temperature": 0, "maxOutputTokens": 16384,
                              "responseMimeType": "application/json", "responseSchema": REPORT_SCHEMA}
    if model.startswith("gemini-2.5-flash"):
        config["thinkingConfig"] = {"thinkingBudget": 0}
    payload = gemini_client.generate(model, api_key, {
        "contents": [{"parts": [{"text": CONFORM_PROMPT + json.dumps(raw, ensure_ascii=False, default=str)}]}],
        "generationConfig": config,
    }, timeout=90)
    data = json.loads(gemini_client.extract_text(payload), strict=False)
    return data if isinstance(data, dict) else {}
