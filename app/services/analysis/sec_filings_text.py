"""The text of the newest periodic report — 10-Q, 10-K or 20-F (WP-07, F-11) — as the primary source [S2].

Deterministic (BeautifulSoup and text anchors, no model), at most MAX_WORDS words:
- management's discussion (10-Q Item 2, 10-K Item 7, 20-F Item 5): the sentences that explain a revenue or segment
  change with a figure, then the liquidity and capital expenditure outlook;
- the remaining performance obligations (RPO) or the backlog, anywhere in the report (usually a note);
- the useful life the company declares for its servers, computer and network equipment (the property and equipment
  note), e.g. "5 to 6 years"; a declared change ("from four years to five years") is the newest policy. A 10-Q seldom
  repeats the note: the lives then come from the latest 10-K / 20-F (labelled with that form and date). They complete
  capex_depreciation.SERVER_LIFE, the table re-checked by hand (with_disclosed_life).
The figures of the text count as "from the sources" in the figure check (blue, not red). A filed report never changes:
the result is stored for good in data/cache/sec/filings_text/{accession}.json (sec_cache, kind "filings_text").
"""

from __future__ import annotations

import re
import warnings
from typing import Any

from bs4 import BeautifulSoup, NavigableString, XMLParsedAsHTMLWarning

from app.services.sec_client import ARCHIVE_URL

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)  # inline XBRL documents are XHTML
FORMS = ("10-Q", "10-K", "20-F", "40-F")
ANNUAL_FORMS = ("10-K", "20-F", "40-F")
CACHE_KIND = "filings_text"
MAX_WORDS = 900
MAX_HTML_CHARS = 25_000_000  # an annual report with inlined exhibits is cut here
SENTENCE_WORDS = (8, 90)
MIN_MDA_WORDS = 300  # a shorter "MD&A" is a cross-reference table: the whole report is read instead
# the word budget of each part, filled in this order (the short, specific parts first); shown in HEADINGS order
BUDGETS = (("lives", 120), ("rpo", 170), ("liquidity", 220), ("drivers", MAX_WORDS))
LIMITS = {"lives": 6, "rpo": 3, "liquidity": 5, "drivers": 12}
HEADINGS = {"drivers": "Revenue and segment drivers (MD&A)", "liquidity": "Liquidity and capital expenditures",
            "rpo": "Remaining performance obligations / backlog", "lives": "Property and equipment useful lives"}
BREAK, TABLE = "\x01", "\x02"  # a block boundary; the start of a line made from a table row

_BLOCKS = ["p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "center"]
_HIDDEN_RE = re.compile(r"display\s*:\s*none", re.I)
_SPACE_RE = re.compile(r"[\s\u200b\ufeff]+")
_END_RE = re.compile(r"[.;:!?)\"”]$")
_BULLET_RE = re.compile(r"^[•·▪◦●■\-–—*]+\s*")
_SENTENCE_RE = re.compile(r"(?<=[.;!?])\s+(?=[A-Z(\"“$€])")
_MDA_RE = re.compile(r"^(?:(?:item\s*)?[257][.:]?\s*[|\-–—:.]?\s*)?(?:management['’]s\s+discussion\s+and\s+analysis|"
                     r"operating\s+and\s+financial\s+reviews?\s+and\s+prospects)", re.I)
_ITEM_RE = re.compile(r"^item\s*\d+[a-z]?\b", re.I)
_FIGURE_RE = re.compile(r"[$€£¥]\s?\d|\b(?:NT|US|HK)\$\s?\d|\d\s?%|\d[\d,.]*\s?(?:billion|million|percent|points?)\b",
                        re.I)
_DRIVER_RE = re.compile(r"\b(?:increase[ds]?|decrease[ds]?|grew|grow(?:th|ing)?|declin\w*|driven by|"
                        r"primarily due to|due to|attributable to|offset by)\b", re.I)
_METRIC_RE = re.compile(r"\b(?:revenues?|net sales|sales|segments?|gross margin|operating (?:income|margin)|demand|"
                        r"bookings)\b", re.I)
_LIQUIDITY_RE = re.compile(r"\b(?:capital expenditures?|purchases of property|liquidity|cash, cash equivalents|"
                           r"cash and cash equivalents|we (?:expect|anticipate|plan)|outlook|finance leases)\b", re.I)
_RPO_RE = re.compile(r"remaining performance obligations?|\bbacklog\b", re.I)

# ── useful lives ──
_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
                 "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty-five": 25, "twenty": 20, "thirty": 30,
                 "forty": 40, "fifty": 50}
_N = r"(\d{1,2}(?:\.\d)?|" + "|".join(_NUMBER_WORDS) + r")"
_LIFE_RE = re.compile(rf"\b{_N}(?:\s*(?:to|-|–|—|through|and)\s*{_N})?[\s-]*years?\b", re.I)
_CHANGE_RE = re.compile(rf"\bfrom\s+{_N}(?:[\s-]*years?)?\s+to\s+{_N}[\s-]*years?\b", re.I)
_ASSET_RE = re.compile(r"\b(?:servers?|computer (?:and network )?equipment|computer hardware|network(?:ing)? equipment|"
                       r"(?:information )?technology (?:equipment|assets)|technical infrastructure|"
                       r"data cent(?:er|re)s?(?: buildings)?)", re.I)
# "servers and network equipment", "computer equipment and servers": one asset group
_ASSET_GROUP_RE = re.compile(rf"{_ASSET_RE.pattern}(?:\s*(?:,\s*and|,|and|&)\s*{_ASSET_RE.pattern})*", re.I)
_SERVER_RE = re.compile(r"server|computer|network|information technology|technical infrastructure", re.I)
_YEAR_RE = re.compile(r"\b(20\d\d)\b")
_LIFE_CONTEXT_RE = re.compile(r"useful li(?:fe|ves)|depreciat|estimated li(?:fe|ves)", re.I)


def latest_periodic_filing(submissions: dict[str, Any], cik: int,
                           wanted: tuple[str, ...] = FORMS) -> dict[str, Any] | None:
    """The newest report of `wanted` (10-Q / 10-K / 20-F / 40-F) in the filing index (newest first), with the URL of
    its main document."""
    recent = ((submissions.get("filings") or {}).get("recent")) or {}
    forms = recent.get("form") or []
    rows = zip(forms, recent.get("filingDate") or [], recent.get("accessionNumber") or [],
               recent.get("primaryDocument") or [""] * len(forms), recent.get("reportDate") or [""] * len(forms))
    for form, filed, accession, document, period in rows:
        if form in wanted and document:
            return {"form": form, "filed": filed, "period": period or None, "accession": accession,
                    "url": ARCHIVE_URL.format(cik=cik, accession=accession.replace("-", ""), document=document)}
    return None


def document_lines(html: str) -> list[str]:
    """The visible text, one line per block; a table row becomes one line "TABLE cell | cell" (inline XBRL tags do
    not split a sentence; the hidden XBRL header is dropped)."""
    soup = BeautifulSoup(html[:MAX_HTML_CHARS], "lxml")
    for node in soup.find_all(style=_HIDDEN_RE):
        node.decompose()
    for node in soup.find_all(["script", "style", "head", "ix:header"]):
        node.decompose()
    for table in reversed(soup.find_all("table")):  # inner tables first
        rows = []
        for tr in table.find_all("tr"):
            cells = [_SPACE_RE.sub(" ", c.get_text(" ", strip=True).replace(BREAK, " ").replace(TABLE, ""))
                     for c in tr.find_all(["td", "th"])]
            cells = [c for c in cells if c and c not in ("$", "%", "(", ")", "€")]
            if cells:
                rows.append(TABLE + " | ".join(cells))
        table.replace_with(NavigableString(BREAK + BREAK.join(rows) + BREAK))
    for tag in soup.find_all(_BLOCKS):
        tag.insert_before(BREAK)
        tag.insert_after(BREAK)
    merged: list[str] = []
    for part in soup.get_text("").split(BREAK):
        line = _SPACE_RE.sub(" ", part).strip()
        if not line or line == TABLE:
            continue
        # a paragraph laid out one block per printed line (TSMC's 20-F): the lowercase start continues the sentence
        if merged and line[0].islower() and not merged[-1].startswith(TABLE) and not _END_RE.search(merged[-1]):
            merged[-1] = f"{merged[-1]} {line}"
        else:
            merged.append(line)
    return merged


def mda_lines(lines: list[str]) -> list[str]:
    """The lines of management's discussion: of the headings found (the table of contents has one too), the one
    followed by the most narrative words before the next "Item" heading."""
    best = (0, 0, 0)
    for start, line in enumerate(lines):
        plain = line.lstrip(TABLE)
        if len(plain) > 200 or not _MDA_RE.match(plain):
            continue
        end = next((j for j in range(start + 1, len(lines))
                    if len(lines[j]) < 200 and _ITEM_RE.match(lines[j].lstrip(TABLE))), len(lines))
        words = sum(len(x.split()) for x in lines[start + 1:end] if not x.startswith(TABLE))
        if words > best[0]:
            best = (words, start + 1, end)
    return lines[best[1]:best[2]] if best[0] >= MIN_MDA_WORDS else []


def _sentences(lines: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for line in lines:
        if line.startswith(TABLE):
            continue
        for sentence in _SENTENCE_RE.split(line):
            sentence = _BULLET_RE.sub("", sentence.strip())
            if SENTENCE_WORDS[0] <= len(sentence.split()) <= SENTENCE_WORDS[1] and sentence not in seen:
                seen.add(sentence)
                result.append(sentence)
    return result


def _years(word: str) -> float | None:
    word = word.lower()
    value = float(_NUMBER_WORDS[word]) if word in _NUMBER_WORDS else float(word)
    return value if 1 <= value <= 50 else None


def _asset_for(segment: str, start: int, end: int, assets: list[re.Match], lives: list[re.Match]) -> re.Match | None:
    """The asset a life belongs to: "6 years for servers" (only the asset right after "for"), otherwise the nearest
    asset before it, within 150 characters and with no other life in between."""
    if re.match(r"\s*(?:for|on)\b", segment[end:], re.I):
        return next((a for a in assets if 0 <= a.start() - end <= 50), None)
    before = [a for a in assets if a.end() <= start and start - a.end() <= 150
              and not any(a.end() <= life.start() and life.end() <= start for life in lives)]
    return before[-1] if before else None


def lives_in(segment: str, table: bool = False) -> list[dict[str, Any]]:
    """The useful lives declared in one sentence (it must speak of useful life or depreciation) or one table row."""
    if not table and not _LIFE_CONTEXT_RE.search(segment):
        return []
    assets = list(_ASSET_GROUP_RE.finditer(segment))
    if not assets:
        return []
    found, taken = [], []
    for change in _CHANGE_RE.finditer(segment):
        asset = _asset_for(segment, change.start(), change.start(), assets, [])
        old, new = _years(change.group(1)), _years(change.group(2))
        taken.append((change.start(), change.end()))
        years = _YEAR_RE.findall(segment[:change.start()])  # "Effective January 1, 2025, we changed..."
        if asset and old and new:
            found.append((asset, new, new, (old, int(years[-1]) if years else None)))
    lives = [m for m in _LIFE_RE.finditer(segment) if not any(s <= m.start() < e for s, e in taken)]
    for life in lives:
        asset = _asset_for(segment, life.start(), life.end(), assets, lives)
        low = _years(life.group(1))
        high = _years(life.group(2)) if life.group(2) else low
        if asset and low and high and low <= high:
            found.append((asset, low, high, None))
    entries = []
    for asset, low, high, change in found:
        entry = {"category": "servers" if _SERVER_RE.search(asset.group(0)) else "data_centers",
                 "asset": _SPACE_RE.sub(" ", asset.group(0)).lower(), "low": low, "high": high,
                 "text": segment.lstrip(TABLE)[:300]}
        if change is not None:
            entry["changed_from"], entry["effective_year"] = change
        entries.append(entry)
    return entries


def useful_lives(lines: list[str], filing: dict[str, Any] | None = None) -> dict[str, Any]:
    """{server_life_years, entries, form, filed}: the server life is the newest declared change (by the year written
    before it, then the order in the report), else the longest life given; form and filed name the report."""
    entries: list[dict[str, Any]] = []
    for line in lines:
        segments = [line] if line.startswith(TABLE) else _SENTENCE_RE.split(line)
        for segment in segments:
            for entry in lives_in(segment, table=line.startswith(TABLE)):
                key = (entry["category"], entry["asset"], entry["low"], entry["high"])
                if all((e["category"], e["asset"], e["low"], e["high"]) != key for e in entries):
                    entries.append(entry)
    servers = [e for e in entries if e["category"] == "servers"]
    changes = [(e.get("effective_year") or 0, i, e["high"]) for i, e in enumerate(servers) if "changed_from" in e]
    life = max(changes)[2] if changes else max((e["high"] for e in servers), default=None)
    return {"server_life_years": life, "entries": entries[:LIMITS["lives"]],
            "form": (filing or {}).get("form"), "filed": (filing or {}).get("filed")}


def _fill(parts: dict[str, list[str]], budget: int) -> dict[str, list[str]]:
    kept: dict[str, list[str]] = {}
    for name, cap in BUDGETS:
        room = min(cap, budget)
        for line in parts.get(name, [])[:LIMITS[name]]:
            words = len(line.split()) + 1  # with its "- "
            if words <= room:
                kept.setdefault(name, []).append(line)
                room, budget = room - words, budget - words
    return kept


def compose(filing: dict[str, Any], parts: dict[str, list[str]], lives: dict[str, Any]) -> dict[str, Any]:
    """The [S2] extract: the header, then each part under its heading, within MAX_WORDS."""
    life_lines = [f"{e['asset']}: {e['low']:g}" + (f" to {e['high']:g}" if e["high"] != e["low"] else "") + " years"
                  + (f" (changed from {e['changed_from']:g} years)" if "changed_from" in e else "")
                  for e in lives.get("entries") or []]
    if life_lines and lives.get("form") and lives.get("form") != filing.get("form"):
        life_lines[0] += f" [from the {lives['form']} filed {lives.get('filed')}]"
    header = f"{filing['form']} for the period ended {filing.get('period') or '?'}, filed {filing['filed']}"
    kept = _fill({**parts, "lives": life_lines}, MAX_WORDS - len(header.split()) - 6 * len(HEADINGS))
    blocks = [header] + [f"{HEADINGS[name]}:\n" + "\n".join(f"- {line}" for line in kept[name])
                         for name in HEADINGS if kept.get(name)]
    text = "\n".join(blocks)
    return {**{k: filing.get(k) for k in ("form", "filed", "period", "accession", "url")},
            "text": text, "words": len(text.split()), "found": bool(kept), "parts": parts,
            "rpo": (parts.get("rpo") or [])[:LIMITS["rpo"]], "useful_life": lives}


def extract_filing_text(html: str, filing: dict[str, Any]) -> dict[str, Any]:
    lines = document_lines(html)
    mda = mda_lines(lines)
    discussion = _sentences(mda or lines)
    drivers = [s for s in discussion if _FIGURE_RE.search(s) and _DRIVER_RE.search(s) and _METRIC_RE.search(s)]
    if mda and not drivers:  # a heading that was not the discussion (an integrated annual report: ASML)
        discussion = _sentences(lines)
        drivers = [s for s in discussion if _FIGURE_RE.search(s) and _DRIVER_RE.search(s) and _METRIC_RE.search(s)]
    liquidity = [s for s in discussion if s not in drivers and _FIGURE_RE.search(s) and _LIQUIDITY_RE.search(s)]
    rpo = [s for s in _sentences(lines) if _RPO_RE.search(s) and _FIGURE_RE.search(s)]
    parts = {"drivers": drivers[:LIMITS["drivers"]], "liquidity": liquidity[:LIMITS["liquidity"]],
             "rpo": rpo[:LIMITS["rpo"]]}
    return {**compose(filing, parts, useful_lives(lines, filing)), "mda_found": bool(mda)}


def _cached_extract(filing: dict[str, Any], client: Any) -> dict[str, Any] | None:
    result = client.cache.get_or_fetch(CACHE_KIND, filing["accession"],
                                       lambda: extract_filing_text(client.get_text(filing["url"]), filing))
    return result if isinstance(result, dict) else None


def fetch_latest_mda_and_notes(submissions: dict[str, Any], cik: int, client: Any) -> dict[str, Any] | None:
    """The [S2] extract of the newest periodic report (each report cached for good per accession), or None when the
    index has no such report or nothing could be extracted. A 10-Q without the useful-life note takes the lives of the
    latest annual report. `client` = SecClient (get_text, cache)."""
    filing = latest_periodic_filing(submissions, cik)
    if filing is None:
        return None
    result = _cached_extract(filing, client)
    if result and not (result.get("useful_life") or {}).get("server_life_years") and filing["form"] not in ANNUAL_FORMS:
        annual_filing = latest_periodic_filing(submissions, cik, ANNUAL_FORMS)
        annual = _cached_extract(annual_filing, client) if annual_filing else None
        lives = (annual or {}).get("useful_life") or {}
        if lives.get("server_life_years"):
            result = {**compose(filing, result.get("parts") or {}, lives), "mda_found": result.get("mda_found")}
    return result if result and result.get("found") else None
