"""Comunicatul de presă cu rezultatele trimestriale (SEC 8-K, item 2.02, exhibit 99.1; 6-K la emitenții străini).

Sursa primară pentru ghidaj și pentru cifrele pe segmente (ex. venituri data center), gratuită și fără limită
practică (aceeași politică SEC ca restul aplicației). Din comunicat păstrăm doar textul narativ (fără tabele),
până la secțiunile de formă (conferința telefonică, non-GAAP, declarațiile prospective).
Emitenții străini (TSMC, ASML, ARM, Nebius) nu au item 2.02: fără un 8-K recent se iau 6-K-urile din ultimele 150 de
zile (întâi cele descrise ca rezultate / comunicat, apoi cele mai noi; cele de rutină după numele fișierului — venituri
lunare, dividende, consiliu, adunări — se sar), iar dintre ele primul al cărui exhibit 99 (sau document principal) e un
comunicat de rezultate: titlul anunță rezultatele trimestrului („TSMC Reports Third Quarter EPS", „third quarter 2026
financial results") sau textul are cel puțin 4 semnale (profit net, EPS, marjă, venituri, trimestru, ghidaj…).
TSMC descrie fiecare 6-K doar „6-K" și pune comunicatul în documentul principal, fără exhibit: indexul nu ajută (WP-07).
"""

from __future__ import annotations

import logging
import re
import warnings
from datetime import date, timedelta
from typing import Any

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

from app.services.sec_client import ARCHIVE_URL, SecClient

logger = logging.getLogger(__name__)
warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)  # inline XBRL documents are XHTML

MAX_AGE_DAYS = 150  # un comunicat mai vechi de ~2 trimestre nu mai e „ultimul"
MAX_WORDS = 1300
_STOP_RE = re.compile(r"^(conference call|webcast|non-gaap|use of non-gaap|about [A-Z]|forward[- ]looking statements|"
                      r"cautionary (note|statement)|safe harbor|investor contact|media contact)", re.IGNORECASE)
# ... sau oriunde în rând, când anunță conferința / avertismentele („Broadcom Inc. will host a conference call")
_STOP_ANY_RE = re.compile(r"will host a conference call|earnings conference call|to listen via|"
                          r"conference call and webcast", re.IGNORECASE)
_SPACE_RE = re.compile(r"\s+")
# the cover page of a 6-K (and the SEC header of any exhibit): never a title or narrative
_COVER_RE = re.compile(r"securities and exchange commission|rule 13a-16|form 20-f|form 40-f|indicate by check mark|"
                       r"commission file number|report of foreign private issuer|^form 6-k$|^washington, d\.?c", re.I)
SIX_K_KEYWORDS = re.compile(r"results|quarter|earnings|financial|press release|ex-99", re.IGNORECASE)
# routine 6-Ks, by the name of their main document (TSMC: monthly revenue, month-end notices, dividends, board)
_ROUTINE_RE = re.compile(r"revenue\d|monthly|monthend|month-end|dividend|board|agm|proxy|meeting|notice|buyback|"
                         r"repurchase|statementregard", re.IGNORECASE)
_EARNINGS_SIGNALS = [re.compile(p, re.IGNORECASE) for p in (
    r"net (?:income|profit|loss)", r"earnings per share|\beps\b", r"gross (?:margin|profit)",
    r"operating (?:income|margin|profit|loss)|ebitda", r"\brevenues?\b|net sales",
    r"\bquarter\b|\bq[1-4]\b|three (?:and (?:six|nine) )?months ended", r"guidance|outlook|\bexpects?\b")]
EARNINGS_SIGNALS_MIN = 4
# a headline announcing the quarter's results (the figures of some releases are all in tables: ARM, Nebius)
_RESULTS_TITLE_RE = re.compile(r"\b(?:results?|reports?|announces?)\b.*\b(?:quarter|q[1-4]|results|eps|earnings)\b|"
                               r"\b(?:quarter|q[1-4])\b.*\bresults\b", re.IGNORECASE)
_NOT_RESULTS_TITLE_RE = re.compile(r"dividend|general meeting|\bagm\b|annual report|monthly|revenue report",
                                   re.IGNORECASE)
SIX_K_CANDIDATES = 5  # the 6-Ks looked at (2 requests each at most)


def looks_like_results(title: str, text: str) -> bool:
    """A quarterly results release, not a monthly revenue report, a dividend notice or the financial statements: its
    headline announces the results, or its text has enough distinct earnings signals."""
    if _NOT_RESULTS_TITLE_RE.search(title):
        return False
    signals = sum(1 for signal in _EARNINGS_SIGNALS if signal.search(f"{title}\n{text[:4000]}"))
    return bool(_RESULTS_TITLE_RE.search(title)) or signals >= EARNINGS_SIGNALS_MIN


def _index_url(cik: int, accession: str) -> str:
    return ARCHIVE_URL.format(cik=cik, accession=accession.replace("-", ""), document=f"{accession}-index.htm")


def _recent_6ks(recent: dict[str, Any], cik: int, limit: date) -> list[dict[str, Any]]:
    """The 6-Ks filed since `limit`: the ones described as results / a press release first, then the newest."""
    forms = recent.get("form") or []
    rows = zip(forms, recent.get("filingDate") or [], recent.get("accessionNumber") or [],
               recent.get("primaryDocument") or [""] * len(forms),
               recent.get("primaryDocDescription") or [""] * len(forms))
    found = []
    for form, filed, accession, document, description in rows:
        try:
            if form != "6-K" or date.fromisoformat(filed) < limit or _ROUTINE_RE.search(document or ""):
                continue
        except ValueError:
            continue
        nodash = accession.replace("-", "")
        found.append({"form": "6-K", "filed": filed, "accession": accession, "index_url": _index_url(cik, accession),
                      "document_url": ARCHIVE_URL.format(cik=cik, accession=nodash, document=document)
                      if document else None,
                      "matched": bool(SIX_K_KEYWORDS.search(f"{description or ''} {document or ''}"))})
    ordered = sorted(found, key=lambda f: f["filed"], reverse=True)
    ordered.sort(key=lambda f: not f["matched"])  # stable: keyword matches first, each group newest first
    return ordered[:SIX_K_CANDIDATES]


def latest_earnings_filing(submissions: dict[str, Any], cik: int, today: date | None = None,
                           max_age_days: int = MAX_AGE_DAYS) -> dict[str, Any] | None:
    """Cel mai recent 8-K cu item 2.02 (Results of Operations), dacă nu e prea vechi; altfel, la un emitent străin,
    cel mai potrivit 6-K recent, cu ceilalți candidați în "candidates" (verificați la descărcare)."""
    recent = ((submissions.get("filings") or {}).get("recent")) or {}
    forms = recent.get("form") or []
    rows = zip(forms, recent.get("filingDate") or [], recent.get("accessionNumber") or [],
               recent.get("items") or [""] * len(forms))
    limit = (today or date.today()) - timedelta(days=max_age_days)
    for form, filed, accession, items in rows:
        if form != "8-K" or "2.02" not in str(items or ""):
            continue
        try:
            if date.fromisoformat(filed) < limit:
                break
        except ValueError:
            continue
        return {"form": "8-K", "filed": filed, "accession": accession, "index_url": _index_url(cik, accession)}
    candidates = _recent_6ks(recent, cik, limit)
    return {**candidates[0], "candidates": candidates} if candidates else None


def exhibit_url(index_html: str, index_url: str) -> str | None:
    """Documentul EX-99.1 (sau primul EX-99) din pagina de index a filing-ului."""
    soup = BeautifulSoup(index_html, "lxml")
    base = index_url.rsplit("/", 1)[0]
    candidates = []
    for row in soup.select("table.tableFile tr"):
        cells = row.find_all("td")
        if len(cells) < 4:
            continue
        kind = cells[3].get_text(strip=True).upper()
        link = cells[2].find("a")
        if kind.startswith("EX-99") and link and link.get("href"):
            href = link["href"].removeprefix("/ix?doc=").split("?")[0]  # documentele iXBRL au un vizualizator
            url = f"https://www.sec.gov{href}" if href.startswith("/") else f"{base}/{href}"
            candidates.append((kind != "EX-99.1", url))
    return sorted(candidates)[0][1] if candidates else None


def excerpt_release(html: str, max_words: int = MAX_WORDS) -> tuple[str, str]:
    """(titlu, extras): paragrafele narative de la început (rezultate, ghidaj, segmente), fără tabele."""
    soup = BeautifulSoup(html, "lxml")
    for node in soup(["table", "script", "style"]):
        node.decompose()
    lines = [_SPACE_RE.sub(" ", line).strip() for line in soup.get_text("\n").split("\n")]
    lines = [line for line in lines if line and not _COVER_RE.search(line)]
    title = next((line for line in lines if len(line.split()) >= 4), "")
    kept: list[str] = []
    words = 0
    for line in lines:
        count = len(line.split())
        if words >= 150 and (_STOP_RE.match(line) or _STOP_ANY_RE.search(line)):
            break
        # paragrafe narative sau puncte scurte cu cifre („Revenue of $17.4 billion")
        if count >= 8 or (count >= 3 and any(ch.isdigit() for ch in line)) or line.endswith(":"):
            kept.append(line)
            words += count
            if words >= max_words:
                break
    return title[:200], "\n".join(kept)


def _read_release(client: SecClient, filing: dict[str, Any]) -> dict[str, Any] | None:
    """The release of one filing: the EX-99.1 exhibit (a 6-K without one: its main document). The text of a 6-K must
    look like a quarterly results release (looks_like_results)."""
    six_k = filing.get("form") == "6-K"
    index_html = client.get_text(filing["index_url"])
    url = exhibit_url(index_html, filing["index_url"]) or (filing.get("document_url") if six_k else None)
    if not url:
        return None
    title, text = excerpt_release(client.get_text(url))
    if len(text.split()) < 80 or (six_k and not looks_like_results(title, text)):
        return None
    return {"form": filing.get("form") or "8-K", "filed": filing["filed"], "url": url, "title": title, "text": text,
            "words": len(text.split())}


def fetch_earnings_release(filing: dict[str, Any] | None, contact_email: str) -> dict[str, Any] | None:
    """{form, filed, url, title, text, words} pentru ultimul comunicat de rezultate, sau None."""
    if not filing or not contact_email:
        return None
    client = SecClient(contact_email)
    for candidate in filing.get("candidates") or [filing]:
        try:
            release = _read_release(client, candidate)
        except Exception as exc:
            logger.warning("earnings_release_failed", extra={"filing": candidate.get("accession"), "error": str(exc)})
            continue
        if release:
            return release
    return None
