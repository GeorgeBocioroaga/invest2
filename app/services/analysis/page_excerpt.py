"""Which paragraphs of a web page the local model reads (ANL-21): the ones with figures, with the search terms and
the sector KPIs, and with recent years, plus the opening paragraph, in the page's order, within a character limit."""

from __future__ import annotations

import re

PAGE_CHARS = 5000  # what the model reads from a page

_FIGURE_RE = re.compile(r"\d[\d.,]*\s?(?:%|percent|billion|million|bn|mln|B\b|M\b)|\$\s?\d", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b20[2-3]\d\b")
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9&\-]{2,}")
_STOP = {"the", "and", "for", "with", "from", "that", "this", "its", "are", "was", "has", "have", "will", "into",
         "over", "than", "more", "about", "after", "said", "says", "also", "company", "inc", "corp", "ltd"}


def _terms(texts: list[str]) -> set[str]:
    return {w.lower() for text in texts for w in _WORD_RE.findall(text or "") if w.lower() not in _STOP}


def relevant_excerpt(text: str, terms: set[str], limit: int = PAGE_CHARS) -> str:
    """The paragraphs of a page most worth the model's time, in their original order, within `limit` characters.

    A paragraph scores for the figures it contains (amounts, percentages), for the search terms and the sector
    KPIs it mentions, and for recent years; the opening paragraph is always kept (it usually states the news).
    Shorter pages are returned unchanged."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    paragraphs = [para.strip() for para in re.split(r"\n+", text) if para.strip()]
    if len(paragraphs) <= 1:
        return text[:limit]

    def score(index: int, para: str) -> float:
        words = {w.lower() for w in _WORD_RE.findall(para)}
        value = 2.0 * len(_FIGURE_RE.findall(para)) + 3.0 * len(words & terms) + (1.0 if _YEAR_RE.search(para) else 0.0)
        return value + (100.0 if index == 0 else 0.0)

    ranked = sorted(range(len(paragraphs)), key=lambda i: score(i, paragraphs[i]), reverse=True)
    chosen, used = set(), 0
    for index in ranked:
        para = paragraphs[index]
        if used + len(para) + 2 > limit:
            if not chosen:  # a single huge paragraph: cut it
                return para[:limit]
            continue
        chosen.add(index)
        used += len(para) + 2
    parts, previous = [], -1
    for index in sorted(chosen):
        if previous >= 0 and index != previous + 1:
            parts.append("…")
        parts.append(paragraphs[index])
        previous = index
    return "\n".join(parts)
