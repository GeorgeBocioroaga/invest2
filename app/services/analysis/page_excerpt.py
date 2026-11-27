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


# ── Pages already read (WP-06): what stays of them in the research conversation ──
COMPACT_CHARS = 600  # what is left of a page read in an earlier turn
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def compact_page(content: str, limit: int = COMPACT_CHARS) -> str:
    """A read_page result the model has already used: its header line, a note, and the first sentences with
    figures (at most 3, within `limit` characters)."""
    header, _, text = content.partition("\n")
    kept: list[str] = []
    for sentence in _SENTENCE_SPLIT.split(text):
        if any(ch.isdigit() for ch in sentence) and len(" ".join(kept + [sentence])) <= limit - len(header) - 80:
            kept.append(sentence.strip())
        if len(kept) >= 3:
            break
    note = "[already read: key lines kept; the full text is saved with the sources]"
    return "\n".join(x for x in (header, note, " ".join(kept)) if x)


def compact_old_pages(messages: list[dict[str, Any]], pages: list[int], keep_from: int) -> int:
    """The pages read before message `keep_from` (the latest turn) → compact_page; `pages` = the indexes of the
    read_page results not compacted yet (updated in place). Returns how many were compacted."""
    done = [i for i in pages if i < keep_from]
    for index in done:
        messages[index] = {**messages[index], "content": compact_page(messages[index]["content"])}
        pages.remove(index)
    return len(done)
