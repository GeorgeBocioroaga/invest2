"""Comunicatul de presă cu rezultatele trimestriale (SEC 8-K, item 2.02, exhibit 99.1).

Sursa primară pentru ghidaj și pentru cifrele pe segmente (ex. venituri data center), gratuită și fără limită
practică (aceeași politică SEC ca restul aplicației). Din comunicat păstrăm doar textul narativ (fără tabele),
până la secțiunile de formă (conferința telefonică, non-GAAP, declarațiile prospective).
Emitenții străini (6-K, ex. TSMC, ASML) nu au item 2.02 și nu sunt acoperiți.
"""

from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from typing import Any

from bs4 import BeautifulSoup

from app.services.sec_client import ARCHIVE_URL, SecClient

logger = logging.getLogger(__name__)

MAX_AGE_DAYS = 150  # un comunicat mai vechi de ~2 trimestre nu mai e „ultimul"
MAX_WORDS = 1300
_STOP_RE = re.compile(r"^(conference call|webcast|non-gaap|use of non-gaap|about [A-Z]|forward[- ]looking statements|"
                      r"cautionary (note|statement)|safe harbor|investor contact|media contact)", re.IGNORECASE)
# ... sau oriunde în rând, când anunță conferința / avertismentele („Broadcom Inc. will host a conference call")
_STOP_ANY_RE = re.compile(r"will host a conference call|earnings conference call|to listen via|"
                          r"conference call and webcast", re.IGNORECASE)
_SPACE_RE = re.compile(r"\s+")


def latest_earnings_filing(submissions: dict[str, Any], cik: int, today: date | None = None,
                           max_age_days: int = MAX_AGE_DAYS) -> dict[str, Any] | None:
    """Cel mai recent 8-K cu item 2.02 (Results of Operations), dacă nu e prea vechi."""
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
                return None
        except ValueError:
            continue
        nodash = accession.replace("-", "")
        return {"filed": filed, "accession": accession,
                "index_url": ARCHIVE_URL.format(cik=cik, accession=nodash, document=f"{accession}-index.htm")}
    return None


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
    lines = [line for line in lines if line]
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


def fetch_earnings_release(filing: dict[str, Any] | None, contact_email: str) -> dict[str, Any] | None:
    """{filed, url, title, text, words} pentru ultimul comunicat de rezultate, sau None."""
    if not filing or not contact_email:
        return None
    client = SecClient(contact_email)
    try:
        url = exhibit_url(client.get_text(filing["index_url"]), filing["index_url"])
        if not url:
            return None
        title, text = excerpt_release(client.get_text(url))
    except Exception as exc:
        logger.warning("earnings_release_failed", extra={"filing": filing.get("accession"), "error": str(exc)})
        return None
    if len(text.split()) < 80:
        return None
    return {"filed": filing["filed"], "url": url, "title": title, "text": text, "words": len(text.split())}
