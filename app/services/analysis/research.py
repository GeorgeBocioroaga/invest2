"""Cercetare cu Gemini + Google Search (grounding), doar pentru ce nu oferă nicio librărie gratuită.

Gemini primește datele deja cunoscute (ca să nu le caute din nou) și completează:
- estimări de consens lipsă (venituri istorice, OCF, marjă brută), fiecare cu sursa
- un KPI specific sectorului (ex. venituri AI la semiconductori), realizat + estimat
- câteva puncte cheie despre afacere (segmente, clienți, poziție competitivă)
Știrile (RSS), ratingurile și țintele analiștilor (yfinance) vin din librării, iar rezultatul se refolosește
până la următorul trimestru raportat (builder.reusable_research) → cât mai puține cereri și tokeni.

Toate valorile venite de aici sunt marcate „web" în UI: pot fi greșite și trebuie verificate.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import json_repair

from app.services import gemini_client
from app.services.analysis import credible_sources as credible

logger = logging.getLogger(__name__)


PROMPT = """You are a financial analyst. Use Google Search to complete the data below about {name} ({symbol}), sector: {sector} / {industry}.
The fiscal year ends in {fy_end_month}. Fiscal quarters analyzed (label → approximate end of the period):
{quarters}

DATA ALREADY KNOWN (do not search for it again; use it for context):
{known}

TASKS
1. "estimates": for each quarter in the list, the analysts' CONSENSUS estimate (before the report) for:
   "revenue" (USD), "ocf" (operating cash flow, USD), "gross_margin_pct" (GAAP gross margin %, the same basis as the
   actual values in the table; put null if you only find a non-GAAP/adjusted margin).
   For future quarters you may also use company guidance, saying so in "source".
   Put null if you cannot find a published figure. Do NOT calculate or invent values.
2. "sector_kpi": the most important sector-specific metric for this company
   (profile "{sector_label}": {sector_kpis}), with the actual value and the consensus/guidance estimate per quarter.
   null if there is no relevant one.
3. "profile": 3-5 key points about the business (Morningstar, investor relations, annual reports etc.):
   segments, major customers and concentration, competitive position. Each with its source.
(News, ratings and analyst targets, strengths and risks come from other sources — do not include them.)

Write the texts in {language}, concisely (no introductions). Amounts in USD as whole numbers (e.g. 29591000000, not
"29.6B"). Inside texts do NOT use straight double quotes ("); use ' instead.
Answer ONLY with valid JSON, in the format:
```json
{{
  "estimates": [{{"quarter": "Q3 FY26", "revenue": 29400000000, "ocf": null, "gross_margin_pct": 78.5, "source": "reuters.com"}}],
  "sector_kpi": {{"name": "AI revenue", "unit": "USD", "values": [{{"quarter": "Q3 FY26", "actual": 5200000000, "estimate": 5100000000, "source": "cnbc.com"}}]}},
  "profile": [{{"text": "...", "source": "morningstar.com"}}]
}}
```"""

REPAIR_PROMPT = """The text below was meant to be a JSON object but has syntax errors (unescaped quotes, missing
commas etc.). Return EXACTLY the same content as valid JSON: do not add, remove or rephrase anything, only fix the
syntax.

"""

REVENUE_PROMPT = """For {name} ({symbol}), find the analysts' CONSENSUS estimate for REVENUE that applied before each
quarterly report below. These figures appear in the articles published at the report, e.g. CNBC ("revenue: $X vs. $Y
expected, according to LSEG"), Reuters, MarketWatch, Barron's.
The ACTUAL revenue is given only so you can identify the right quarter:
{revenue_actuals}

Search each quarter separately (e.g. "{name} Q3 fiscal 2026 earnings revenue expected"). Put null if you cannot find a
published figure; do NOT calculate or invent. Amounts in USD as whole numbers.
Answer ONLY with JSON:
```json
{{"revenue_consensus": [{{"quarter": "Q3 FY26", "estimate": 29400000000, "source": "cnbc.com"}}]}}
```"""


def sources_rule() -> str:
    """Put before every Google Search prompt: which sites Gemini may use (credible_sources.py)."""
    return ("SOURCES (search in English): use only the company's own releases and investor relations, SEC filings and "
            f"the credible financial press: {credible.prompt_list()}. Never use {credible.prompt_blocked()}. "
            "Name the site (e.g. reuters.com) in every 'source' field.\n\n")


def drop_blocked(data: Any) -> Any:
    """The items (estimates, KPI values, profile points) whose source is a blocked site are removed."""
    if isinstance(data, dict):
        return {key: drop_blocked(value) for key, value in data.items()}
    if isinstance(data, list):
        return [drop_blocked(item) for item in data
                if not (isinstance(item, dict) and credible.classify(str(item.get("source") or "")) == "blocked")]
    return data


_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL)
_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")


def build_prompt(context: dict[str, Any]) -> str:
    defaults = {"sector_label": "General", "sector_kpis": "revenue, margins", "language": "English"}
    return PROMPT.format(**{**defaults, **context})


def parse_json_response(text: str) -> dict[str, Any]:
    match = _JSON_BLOCK_RE.search(text)
    candidate = match.group(1) if match else text[text.find("{"): text.rfind("}") + 1]
    if not candidate:
        raise ValueError("The Gemini answer contains no JSON")
    try:
        # strict=False: the model sometimes puts raw newlines in texts
        data = json.loads(candidate, strict=False)
    except json.JSONDecodeError:
        repaired = _TRAILING_COMMA_RE.sub(r"\1", candidate)
        data = json.loads(repaired, strict=False)
    if not isinstance(data, dict):
        raise ValueError("The Gemini answer is not a JSON object")
    return data


def _sources(candidate: dict[str, Any]) -> list[dict[str, str]]:
    meta = candidate.get("groundingMetadata") or {}
    seen: set[str] = set()
    sources = []
    for chunk in meta.get("groundingChunks") or []:
        web = chunk.get("web") or {}
        uri, title = web.get("uri"), web.get("title") or web.get("domain")
        if uri and uri not in seen:
            seen.add(uri)
            # Gemini's links are redirects; the title is the site (e.g. "reuters.com")
            sources.append({"title": title or uri, "uri": uri, "credibility": credible.classify(title)})
    return sources


def grounded_call(prompt: str, api_key: str, model: str, timeout: float = 150.0) -> dict[str, Any]:
    """Un apel Gemini cu Google Search. Întoarce {"data", "sources", "queries"} sau ridică excepție."""
    generation_config: dict[str, Any] = {"temperature": 0.2, "maxOutputTokens": 32768}
    if model.startswith("gemini-2.5"):
        # la 2.5, tokenii de „gândire" intră în același buget cu răspunsul
        generation_config["thinkingConfig"] = {"thinkingBudget": 4096}
    payload = gemini_client.generate(model, api_key, {
        "contents": [{"parts": [{"text": sources_rule() + prompt}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": generation_config,
    }, timeout=timeout)
    candidate = (payload.get("candidates") or [{}])[0]
    text = "".join(p.get("text", "") for p in (candidate.get("content") or {}).get("parts") or [])
    if not text.strip():
        raise RuntimeError(f"Gemini returned no text (finishReason={candidate.get('finishReason')})")
    try:
        data = parse_json_response(text)
    except ValueError as exc:  # JSONDecodeError e subclasă de ValueError
        if candidate.get("finishReason") == "MAX_TOKENS":
            # un JSON tăiat la jumătate s-ar „repara" cu cifre trunchiate → mai bine fără date
            raise RuntimeError("The Gemini answer was cut off (finishReason=MAX_TOKENS)") from exc
        if "{" not in text:
            raise RuntimeError("Gemini answered without JSON") from exc
        data = repair_json_locally(text)  # librăria json-repair, fără încă o cerere Gemini
        if data is None:
            logger.info("gemini_json_invalid_repairing", extra={"error": str(exc)})
            data = repair_json(text, api_key, model, timeout)
    return {
        "data": data,
        "sources": _sources(candidate),
        "queries": (candidate.get("groundingMetadata") or {}).get("webSearchQueries") or [],
    }


def repair_json_locally(text: str) -> dict[str, Any] | None:
    """Corectează local JSON-ul stricat (ghilimele neescapate, virgule lipsă) cu librăria json-repair."""
    match = _JSON_BLOCK_RE.search(text)
    candidate = match.group(1) if match else text[text.find("{"): text.rfind("}") + 1]
    if not candidate:
        return None
    try:
        data = json_repair.loads(candidate)
    except Exception:  # un răspuns ciudat nu trebuie să oprească analiza; urmează ultima variantă
        return None
    return data if isinstance(data, dict) and data else None


def repair_json(broken: str, api_key: str, model: str, timeout: float = 90.0) -> dict[str, Any]:
    """Ultima variantă, rară: un apel fără căutare, în modul JSON strict, corectează sintaxa fără să schimbe conținutul.

    Modelul pune uneori ghilimele drepte în texte sau virgule lipsă; aici `responseMimeType`
    garantează JSON valid (în apelul cu Google Search acest mod nu e disponibil).
    """
    generation_config: dict[str, Any] = {"temperature": 0, "maxOutputTokens": 32768,
                                         "responseMimeType": "application/json"}
    if model.startswith("gemini-2.5-flash"):
        generation_config["thinkingConfig"] = {"thinkingBudget": 0}
    payload = gemini_client.generate(model, api_key, {
        "contents": [{"parts": [{"text": REPAIR_PROMPT + broken}]}],
        "generationConfig": generation_config,
    }, timeout=timeout)
    candidate = (payload.get("candidates") or [{}])[0]
    text = "".join(p.get("text", "") for p in (candidate.get("content") or {}).get("parts") or [])
    return parse_json_response(text)


def run_research(context: dict[str, Any], api_key: str, model: str) -> dict[str, Any]:
    result = grounded_call(build_prompt(context), api_key, model)
    return {**result, "data": drop_blocked(result["data"])}


def run_revenue_consensus(context: dict[str, Any], api_key: str, model: str) -> dict[str, Any]:
    """Apel țintit: consensul de venituri dinaintea fiecărei raportări (din articolele de după raportare)."""
    result = grounded_call(REVENUE_PROMPT.format(**context), api_key, model)
    return {**result, "data": drop_blocked(result["data"])}
