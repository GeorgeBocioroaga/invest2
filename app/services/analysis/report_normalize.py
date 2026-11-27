"""The model's report answer → the app's report structure (keys, ratings, items), whatever shape it came in.

Models answer with English keys (summary, catalysts, strengths…), sometimes nested, renamed or in Romanian;
normalize_report maps every variant to the canonical v3 report (schema.py: English keys), canonical ratings and
bounded lists, and strips the [cite: …] markers Gemini adds.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from app.services.analysis.schema import AXES, RATINGS  # noqa: E402,F401 - the canonical axes and rating words


_CITE_RE = re.compile(r"\s*\[cite:[^\]]*\]", re.IGNORECASE)


def strip_citations(text: str) -> str:
    """Gemini with Google Search sometimes leaves grounding markers ("[cite: S1, 7]") inside the texts; the sources
    are already listed in "evidence", so the markers are removed."""
    return _CITE_RE.sub("", text or "").strip()


def _text(value: Any, limit: int = 600) -> str:
    if isinstance(value, (dict, list)):
        return ""
    text = strip_citations(str(value if value is not None else ""))
    # schema instructions (<...>) copied by the model are not content
    if text.startswith("<") and text.endswith(">"):
        return ""
    return text[:limit]


def _plain(value: Any) -> str:
    """Text fără diacritice, cu litere mici (pentru potriviri tolerante)."""
    decomposed = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


def _canon_key(key: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _plain(key)).strip("_")


def canonicalize(node: Any) -> Any:
    """Chei fără diacritice, litere mici, cu „_" (ex. „Încredere în date" → „incredere_in_date")."""
    if isinstance(node, dict):
        return {_canon_key(k): canonicalize(v) for k, v in node.items()}
    if isinstance(node, list):
        return [canonicalize(v) for v in node]
    return node


_SECTION_KEYS = {
    "verdict": ("verdict", "verdict_rapid", "concluzie_rapida", "quick_verdict"),
    "summary": ("summary", "executive_summary", "rezumat", "rezumat_executiv", "sinteza",
                "rezumat_executiv_verdict_rapid"),
    "fundamentals": ("fundamentals", "fundamental_analysis", "fundamentale", "indicatori_fundamentali",
                     "interpretarea_indicatorilor_fundamentali", "interpretare_fundamentale", "analiza_fundamentala"),
    "sector": ("sector", "sector_analysis", "analiza_sector", "analiza_de_sector", "teme_sector", "analiza_sectoriala"),
    "catalysts": ("catalysts", "recent_catalysts", "catalizatori", "catalizatori_recenti", "context_si_catalizatori",
                  "contextul_pietei_si_catalizatori_recenti", "context", "events", "evenimente"),
    "strengths": ("strengths", "bull_case", "puncte_forte", "puncte_tari", "avantaje"),
    "risks": ("risks", "bear_case", "riscuri", "analiza_riscurilor", "zone_vulnerabile"),
    "watch": ("watch", "what_to_watch", "watchlist", "de_urmarit", "puncte_de_urmarit",
              "de_urmarit_in_urmatoarele_trimestre", "concluzie_pentru_investitori"),
    "discrepancies": ("discrepancies", "discrepante", "discrepante_date"),
    "sources": ("sources", "references", "surse", "referinte"),
}
_FIELD_ALIASES = {
    "text": ("text", "observation", "description", "event", "descriere", "observatie", "punct", "detaliu", "continut",
             "eveniment"),
    "evidence": ("evidence", "source_field", "dovada", "dovezi", "sursa_date", "camp", "campuri"),
    "title": ("title", "name", "titlu", "nume", "titlul", "factor"),
    "detail": ("detail", "description", "explanation", "detaliu", "descriere", "explicatie", "detalii", "text"),
    "signal": ("signal", "early_signal", "early_warning", "semnal", "semnal_timpuriu", "semnal_de_urmarit",
               "indicator_de_urmarit", "watch"),
    "date": ("date", "data"),
    "effect": ("effect", "impact", "efect", "efect_probabil"),
    "source": ("source", "reference", "ref", "sursa", "surse", "sursa_n", "referinta"),
    "indicator": ("indicator", "metric", "metrica", "ce"),
    "threshold": ("threshold", "level", "target", "prag", "pragul", "tinta", "nivel"),
    "when": ("when", "timing", "period", "cand", "termen", "momentul", "perioada"),
    "n": ("n", "nr", "number", "numar", "id"),
    "publication": ("publication", "publisher", "outlet", "publicatie", "sursa"),
    "theme": ("theme", "topic", "tema", "titlu", "subiect"),
    "finding": ("finding", "answer", "text", "constatare", "raspuns", "detaliu", "descriere", "observatie"),
}
_RATING_KEYS = ("rating", "label", "value", "grade", "calificativ", "valoare", "eticheta", "nivel", "verdict", "scor")
_MOTIV_KEYS = ("reason", "rationale", "justification", "explanation", "motiv", "motivare", "justificare", "motivatie",
               "descriere", "explicatie")
_AXIS_KEYS = {"valuation": ("valuation", "evaluare"), "momentum": ("momentum",),
              "confidence": ("confidence", "data_confidence", "incredere", "incredere_in_date", "incredere_date",
                             "calitatea_datelor")}

# Accepted stems for each rating (no diacritics), in RATINGS order — English and Romanian (some models answer so)
RATING_STEMS = {
    "valuation": (("cheap", "undervalued", "ieftin", "subevaluat"),
                  ("fair", "reasonabl", "corect", "rezonabil", "echilibrat"),
                  ("expensive", "overvalued", "rich", "scump", "supraevaluat")),
    "momentum": (("positive", "pozitiv"), ("neutral", "mixed", "neutru", "mixt"), ("negative", "negativ")),
    "confidence": (("high", "ridicat", "mare"), ("medium", "moderate", "medi", "moderat"),
                   ("low", "scazut", "redus", "mic")),
}


def match_rating(axis: str, text: Any) -> int | None:
    """Indexul calificativului (0, 1, 2) găsit în text, sau None dacă lipsește ori e ambiguu."""
    plain = _plain(text)
    hits = {i for i, stems in enumerate(RATING_STEMS[axis]) if any(re.search(rf"\b{s}", plain) for s in stems)}
    return hits.pop() if len(hits) == 1 else None


def _pick(node: dict[str, Any], keys: tuple[str, ...]) -> Any:
    return next((node[k] for k in keys if node.get(k) not in (None, "", [], {})), None)


def _unwrap(data: Any) -> dict[str, Any]:
    """Modelul pune uneori totul sub o cheie-titlu („Analiză NVIDIA…") — o dezambalăm."""
    known = {k for keys in _SECTION_KEYS.values() for k in keys}
    while isinstance(data, dict) and len(data) == 1 and not (set(data) & known):
        inner = next(iter(data.values()))
        if not isinstance(inner, dict):
            break
        data = inner
    return data if isinstance(data, dict) else {}


def _verdict_entry(axis: str, verdict: dict[str, Any], summary: str) -> dict[str, Any]:
    entry = _pick(verdict, _AXIS_KEYS[axis])
    if isinstance(entry, dict):
        rating_raw = _pick(entry, _RATING_KEYS) or ""
        motiv = _text(_pick(entry, _MOTIV_KEYS), 300)
    else:  # ex. "evaluare": "ieftină" + "evaluare_descriere": "..."
        rating_raw = entry or ""
        motiv = _text(_pick(verdict, tuple(f"{a}_{m}" for a in _AXIS_KEYS[axis] for m in _MOTIV_KEYS)), 300)
        if not motiv and isinstance(entry, str) and len(entry) > 20:
            motiv = _text(entry, 300)  # „scumpă — P/E peste competitori"
    level, inferred = match_rating(axis, rating_raw), False
    if level is None:
        # no rating: inferred from the reason, then (valuation only) from the summary — only when unambiguous
        for source in (motiv, summary if axis == "valuation" else ""):
            level = match_rating(axis, source)
            if level is not None:
                inferred = True
                break
    rating = RATINGS[axis][level] if level is not None else (_text(rating_raw, 30).lower() or "—")
    return {"rating": rating, "reason": motiv, "level": level, "inferred": inferred}


def _items(value: Any, keys: tuple[str, ...], limit: int) -> list[dict[str, str]]:
    result = []
    main = "text" if "text" in keys else keys[0]
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict):
            row = {k: _text(_pick(item, _FIELD_ALIASES.get(k, (k,)))) for k in keys}
            if any(row.values()):
                result.append(row)
        elif isinstance(item, str) and _text(item):  # listă de texte simple
            result.append({k: (_text(item) if k == main else "") for k in keys})
        if len(result) >= limit:
            break
    return result


_PREDICATE_KEYS = ("metric_key", "operator", "value", "unit", "period")


def _predicate(node: Any) -> dict[str, Any] | None:
    """The structured predicate of a "watch" item (ADR-5), kept only when the app can evaluate it."""
    from app.services.analysis.watch import METRIC_KEYS, OPERATORS

    if not isinstance(node, dict):
        return None
    predicate = {k: node.get(k) for k in _PREDICATE_KEYS}
    try:
        predicate["value"] = float(predicate["value"]) if predicate["value"] is not None else None
    except (TypeError, ValueError):
        predicate["value"] = None
    if predicate["metric_key"] not in METRIC_KEYS or predicate["operator"] not in OPERATORS:
        return None
    predicate["unit"], predicate["period"] = _text(predicate["unit"], 10), _text(predicate["period"], 20) or "latest"
    return predicate


def _watch(value: Any) -> list[dict[str, Any]]:
    """indicator / threshold / when, plus the predicate when the model wrote a valid one."""
    rows = []
    for item in value if isinstance(value, list) else []:
        row = _items([item], ("indicator", "threshold", "when"), 1)
        if not row:
            continue
        predicate = _predicate(canonicalize(item).get("predicate")) if isinstance(item, dict) else None
        rows.append({**row[0], **({"predicate": predicate} if predicate else {})})
        if len(rows) >= 4:
            break
    return rows


def normalize_report(data: Any) -> dict[str, Any]:
    """The model's answer (any shape) → the canonical v3 report (schema.REPORT_KEYS)."""
    data = _unwrap(canonicalize(data if isinstance(data, dict) else {}))
    section = {name: _pick(data, keys) for name, keys in _SECTION_KEYS.items()}
    summary = _text(section["summary"], 1200)
    verdict_node = section["verdict"] if isinstance(section["verdict"], dict) else data
    verdict = {axis: _verdict_entry(axis, verdict_node, summary) for axis in AXES}
    discrepancies = section["discrepancies"] if isinstance(section["discrepancies"], list) else []
    return {
        "verdict": verdict,
        "summary": summary,
        "fundamentals": _items(section["fundamentals"], ("text", "evidence"), 6),
        "sector": _items(section["sector"], ("theme", "finding", "evidence"), 8),
        "catalysts": _items(section["catalysts"], ("date", "text", "effect", "source"), 5),
        "strengths": _items(section["strengths"], ("title", "detail", "evidence"), 3),
        "risks": _items(section["risks"], ("title", "detail", "evidence", "signal"), 3),
        "watch": _watch(section["watch"]),
        "discrepancies": [t for d in discrepancies if isinstance(d, str) and (t := _text(d, 300))][:5],
        "sources": _items(section["sources"], ("n", "title", "publication", "date"), 15),
    }


def report_is_usable(report: dict[str, Any]) -> bool:
    """The minimum to show it: ratings on at least 2 axes and content in the main sections."""
    rated = sum(1 for v in report["verdict"].values() if v["level"] is not None)
    return rated >= 2 and bool(report["fundamentals"]) and bool(report["strengths"] or report["risks"])
