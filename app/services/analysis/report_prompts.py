"""The texts and schemas of the analyst report (split out of report.py, WP-06): the prompt template, the sources
sections, the JSON schema Gemini gets (responseSchema) and the stricter one the local model gets (item counts, the
profile's themes, the source ids), and the structured "watch" predicate (ADR-5).
"""

from __future__ import annotations

import copy
from typing import Any

from app.services import local_llm
from app.services.analysis.report_normalize import AXES, RATINGS
from app.services.analysis.sectors import DEFAULT_PLAYBOOK, Playbook
from app.services.analysis.watch import METRIC_KEYS, OPERATORS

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
- Each "watch" item gets a "predicate" the app checks by itself later: "metric_key" is one of {metric_keys}
  (custom_qualitative when the threshold is on none of them: segments, guidance, products, people); "operator" is
  <, <=, > or >=; "value" the number of the threshold (percentages as 70, not 0.7); "unit" %, USD or x; "period"
  "latest", a quarter ("Q1 FY27") or a fiscal year ("FY27").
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
  "watch": [{{"indicator": "<metric>", "threshold": "<numeric threshold>", "when": "<report / month>", "predicate": {{"metric_key": "<from the list>", "operator": "<one of: < / <= / > / >=>", "value": 70.0, "unit": "<% / USD / x>", "period": "<latest / Q1 FY27 / FY27>"}}}}],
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

RELEASE_BLOCK = """[S1] The company's EARNINGS RELEASE (SEC {form}, {filed}) — primary source for guidance and segments:
{text}"""
FILING_BLOCK = """[S2] The company's latest {form} (SEC, period {period}, filed {filed}) — management's discussion and notes,
primary source for segment drivers, backlog (RPO) and asset lives:
{text}"""
NO_RELEASE = "(The SEC earnings release is not available.)"
NEWS_LIMIT = 10  # RSS news in the local model's prompt (deduplicated; ANL-21: a small context)


# ── The enforced schema (a safety net) ───────────────────────────────────────

def _str() -> dict[str, Any]:
    return {"type": "STRING"}


def _obj(fields: tuple[str, ...]) -> dict[str, Any]:
    return {"type": "OBJECT", "properties": {f: _str() for f in fields}, "required": list(fields)}


def _watch_item() -> dict[str, Any]:
    """indicator / threshold / when, plus the structured predicate (ADR-5) the app evaluates by itself."""
    item = _obj(("indicator", "threshold", "when"))
    item["properties"]["predicate"] = {
        "type": "OBJECT",
        "properties": {"metric_key": {"type": "STRING", "enum": list(METRIC_KEYS)},
                       "operator": {"type": "STRING", "enum": list(OPERATORS)}, "value": {"type": "NUMBER"},
                       "unit": _str(), "period": _str()},
        "required": ["metric_key", "operator", "value"]}
    return item


def _rating(axis: str) -> dict[str, Any]:
    return {"type": "OBJECT", "properties": {"rating": {"type": "STRING", "enum": list(RATINGS[axis])}, "reason": _str()},
            "required": ["rating", "reason"]}


REPORT_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "verdict": {"type": "OBJECT", "properties": {axis: _rating(axis) for axis in AXES},
                    "required": list(AXES)},
        "summary": _str(),
        "fundamentals": {"type": "ARRAY", "items": _obj(("text", "evidence"))},
        "sector": {"type": "ARRAY", "items": _obj(("theme", "finding", "evidence"))},
        "catalysts": {"type": "ARRAY", "items": _obj(("date", "text", "effect", "source"))},
        "strengths": {"type": "ARRAY", "items": _obj(("title", "detail", "evidence"))},
        "risks": {"type": "ARRAY", "items": _obj(("title", "detail", "evidence", "signal"))},
        "watch": {"type": "ARRAY", "items": _watch_item()},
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
    # the local model always writes a predicate (custom_qualitative when no metric fits): the grammar enforces it
    schema["properties"]["watch"]["items"]["required"].append("predicate")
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
