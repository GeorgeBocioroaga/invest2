"""Căutare pe internet fără cheie API, pentru modelul local: web, știri și citirea unei pagini.

- search_web / search_news: librăria `ddgs` (metacăutare: Bing, DuckDuckGo, Yahoo etc., fără cont);
  la știri, dacă ddgs eșuează, Google News RSS (doar titluri).
- read_page: descarcă pagina cu un User-Agent onest și extrage textul principal cu `trafilatura`.
  Multe site-uri (Reuters, Bloomberg, relațiile cu investitorii) refuză cereri automate — e normal.

Rezultatele: reclamele sunt eliminate, iar sursele preferate (domeniile profilului de sector) urcă primele.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
import threading
import time
from datetime import datetime
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse

import httpx

from app.services.rss_news import GOOGLE_NEWS_URL, parse_google_news

logger = logging.getLogger(__name__)

USER_AGENT = "invest2/1.0 (personal research app)"
MAX_PAGE_BYTES = 3_000_000
MAX_REDIRECTS = 5
REDIRECT_CODES = (301, 302, 303, 307, 308)
_AD_HOSTS = ("bing.com/aclick", "duckduckgo.com/y.js", "googleadservices.com", "doubleclick.net")
_MIN_INTERVAL = 1.0  # secunde între căutări (motoarele limitează cererile prea dese)
# fragmentele de la motor încep des cu data: „Oct 12, 2026 · Data center revenue…"
_SNIPPET_DATE_RE = re.compile(r"^((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.? \d{1,2}, \d{4})"
                              r"\s*[·—–-]\s*")
_lock = threading.Lock()
_last_search = 0.0


def _throttle() -> None:
    global _last_search
    with _lock:
        wait = _MIN_INTERVAL - (time.monotonic() - _last_search)
        if wait > 0:
            time.sleep(wait)
        _last_search = time.monotonic()


def domain_of(url: str) -> str:
    host = (urlparse(url or "").hostname or "").lower()
    return host.removeprefix("www.")


def snippet_date(snippet: str) -> tuple[str | None, str]:
    """(data ISO, fragmentul fără dată) — data ajută modelul să aleagă informația cea mai recentă."""
    match = _SNIPPET_DATE_RE.match(snippet or "")
    if not match:
        return None, snippet
    text = match.group(1).replace("Sept", "Sep").replace(".", "")
    for fmt in ("%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat(), snippet[match.end():]
        except ValueError:
            continue
    return None, snippet


def is_preferred(domain: str, preferred: tuple[str, ...]) -> bool:
    return _preferred(domain, preferred)


def _preferred(domain: str, preferred: tuple[str, ...]) -> bool:
    return any(domain == d or domain.endswith("." + d) for d in preferred)


def rank_results(rows: list[dict[str, Any]], preferred: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """Fără reclame și duplicate; sursele preferate primele, în ordinea motorului."""
    seen: set[str] = set()
    clean = []
    for row in rows:
        url = row.get("url") or ""
        if not url.startswith(("http://", "https://")) or any(ad in url for ad in _AD_HOSTS):
            continue
        key = url.split("#")[0].rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        clean.append(row)
    return sorted(clean, key=lambda r: not _preferred(r.get("domain") or "", preferred))


def search_web(query: str, max_results: int = 6, preferred: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    from ddgs import DDGS  # import local: librăria e opțională pentru restul aplicației

    _throttle()
    try:
        rows = DDGS(timeout=15).text(query, region="us-en", max_results=max_results + 4) or []
    except Exception as exc:
        words = query.split()
        if "no results" not in str(exc).lower() or len(words) <= 5:
            raise
        # interogările lungi nu găsesc uneori nimic: o reîncercăm cu primele 5 cuvinte
        _throttle()
        rows = DDGS(timeout=15).text(" ".join(words[:5]), region="us-en", max_results=max_results + 4) or []
    results = []
    for r in rows:
        date, snippet = snippet_date((r.get("body") or "").strip())
        results.append({"title": (r.get("title") or "").strip(), "url": r.get("href") or "", "snippet": snippet,
                        "domain": domain_of(r.get("href") or ""), "date": date})
    return rank_results(results, preferred)[:max_results]


def search_news(query: str, days: int = 30, max_results: int = 6,
                preferred: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    timelimit = "d" if days <= 1 else "w" if days <= 7 else "m" if days <= 31 else "y"
    try:
        from ddgs import DDGS

        _throttle()
        rows = DDGS(timeout=15).news(query, region="us-en", timelimit=timelimit, max_results=max_results + 4) or []
        results = [{"title": (r.get("title") or "").strip(), "url": r.get("url") or "",
                    "snippet": (r.get("body") or "").strip(), "domain": domain_of(r.get("url") or ""),
                    "source": r.get("source"), "date": str(r.get("date") or "")[:10] or None}
                   for r in rows]
    except Exception as exc:  # motorul a refuzat / limită de cereri → titluri din Google News
        logger.info("ddgs_news_failed", extra={"query": query, "error": str(exc)})
        results = _google_news(query, days)
    return rank_results(results, preferred)[:max_results]


def _google_news(query: str, days: int) -> list[dict[str, Any]]:

    url = GOOGLE_NEWS_URL.format(query=quote_plus(f"{query} when:{days}d"))
    response = httpx.get(url, headers={"User-Agent": USER_AGENT}, timeout=15, follow_redirects=True)
    response.raise_for_status()
    return [{"title": item["title"], "url": item["url"], "snippet": "", "domain": item.get("domain") or "news.google.com",
             "source": item.get("source"), "date": item["published"].date().isoformat() if item.get("published") else None}
            for item in parse_google_news(response.text)]


class PageError(RuntimeError):
    """A page that cannot be read. `transient` = a network failure (timeout, dropped connection), worth retrying
    later; otherwise the site refused or has no readable text (the page cache remembers those for a day)."""

    def __init__(self, message: str, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


def blocked_address(value: str) -> bool:
    """True for any address that is not public internet: loopback, private, link-local (cloud metadata), reserved,
    multicast, unspecified; IPv6 forms that embed an IPv4 address (::ffff:127.0.0.1, 6to4, Teredo) are judged by the
    IPv4 address inside."""
    address = ipaddress.ip_address(value.split("%", 1)[0])
    if address.version == 6:
        embedded = address.ipv4_mapped or address.sixtofour or (address.teredo[1] if address.teredo else None)
        if embedded is not None:
            address = embedded
    return (not address.is_global or address.is_private or address.is_loopback or address.is_link_local
            or address.is_reserved or address.is_multicast or address.is_unspecified)


def _check_public_url(url: str) -> None:
    """Only http(s) to public addresses: the model cannot ask for pages on the local network (e.g. localhost:1234).
    Every address the name resolves to is checked."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise PageError("only http(s) addresses")
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise PageError("the domain does not exist", transient=True) from exc  # also when offline
    except ValueError as exc:  # a malformed port or host
        raise PageError("not a valid address") from exc
    for info in infos:
        if blocked_address(info[4][0]):
            raise PageError("address on the local network")


def _fetch(url: str, timeout: float) -> tuple[str, bytes, str | None, str]:
    """Downloads a page, following at most MAX_REDIRECTS redirects one hop at a time: each address is checked
    before it is requested (httpx's own redirect following would request a local address first and let the app
    check it only afterwards). Returns (final url, body up to MAX_PAGE_BYTES, encoding, content type)."""
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,*/*"}
    current = url
    with httpx.Client(headers=headers, timeout=timeout, follow_redirects=False) as client:
        for _hop in range(MAX_REDIRECTS + 1):
            _check_public_url(current)
            with client.stream("GET", current) as response:
                if response.status_code in REDIRECT_CODES:
                    location = response.headers.get("location")
                    if not location:
                        raise PageError(f"the site answered {response.status_code} without a new address")
                    current = urljoin(current, location)
                    continue
                if response.status_code != 200:
                    raise PageError(f"the site answered {response.status_code} (it may block automated requests)")
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    chunks.append(chunk)
                    size += len(chunk)
                    if size > MAX_PAGE_BYTES:
                        break
                return current, b"".join(chunks), response.encoding, response.headers.get("content-type") or ""
    raise PageError(f"too many redirects (more than {MAX_REDIRECTS})")


PDF_PAGES = 30  # an investor presentation or an 8-K exhibit: the first pages hold the figures


def pdf_text(raw: bytes) -> tuple[str, str]:
    """(title, text) of a PDF with pypdf, when it is installed (optional dependency, WP-06)."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise PageError("the page is a PDF and pypdf is not installed (pip install pypdf)") from exc
    import io

    try:
        reader = PdfReader(io.BytesIO(raw))
        text = "\n".join((page.extract_text() or "") for page in list(reader.pages)[:PDF_PAGES])
        title = str(getattr(reader.metadata, "title", None) or "") if reader.metadata else ""
    except Exception as exc:  # a truncated or encrypted file
        raise PageError(f"the PDF could not be read: {str(exc)[:120]}") from exc
    return title, text


def read_page(url: str, max_chars: int = 5000, timeout: float = 20.0) -> dict[str, Any]:
    """{url, title, text, chars} or raises PageError (blocked, no text, address not allowed). A PDF (investor
    presentation, 8-K exhibit) is read with pypdf when it is installed."""
    import trafilatura

    try:
        final_url, raw, encoding, content_type = _fetch(url, timeout)
    except httpx.HTTPError as exc:
        raise PageError(f"the page could not be downloaded: {exc}", transient=True) from exc
    if "application/pdf" in content_type.lower() or raw[:5] == b"%PDF-":
        title, text = pdf_text(raw)
        if len(text.strip()) < 200:
            raise PageError("the PDF has no readable text (probably scanned images)")
        return {"url": final_url, "title": title or domain_of(url), "date": None, "text": text[:max_chars],
                "chars": len(text)}
    html = raw.decode(encoding or "utf-8", errors="replace")
    text = trafilatura.extract(html, include_comments=False, include_tables=True, favor_precision=True) or ""
    if len(text.strip()) < 200:
        raise PageError("the page has no readable text (probably JavaScript or a paywall)")
    metadata = trafilatura.extract_metadata(html)
    title = (metadata.title if metadata and metadata.title else "") or domain_of(url)
    date = metadata.date if metadata and metadata.date else None
    return {"url": final_url, "title": title, "date": date, "text": text[:max_chars], "chars": len(text)}
