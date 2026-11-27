"""The primary SEC sources of the report (WP-07), in one place for their ids, titles and prompt lines:

- [S1] the earnings release: an 8-K with item 2.02, or the 6-K of a foreign issuer (earnings_release.py);
- [S2] the text of the newest 10-Q / 10-K / 20-F: management's discussion, backlog, asset lives (sec_filings_text.py).

Used by the report prompts and source list (report.py) and by the local model's web research (web_research.py).
"""

from __future__ import annotations

from typing import Any

Source = dict[str, Any] | None


def release_title(release: dict[str, Any]) -> str:
    return f"Earnings release (SEC {release.get('form') or '8-K'}, {release['filed']})"


def filing_title(filing: dict[str, Any]) -> str:
    return f"{filing['form']} (SEC, period {filing.get('period') or '?'}, filed {filing['filed']})"


def primary_ids(release: Source, filing: Source) -> list[str]:
    return (["S1"] if release else []) + (["S2"] if filing else [])


def ids_hint(release: Source, filing: Source) -> str:
    """The part of the prompt that names the SEC ids a catalyst may cite."""
    hint = '"S1" (the release), ' if release else ""
    return hint + (f'"S2" (the {filing["form"]}), ' if filing else "")


def primary_links(release: Source, filing: Source) -> list[dict[str, Any]]:
    """The links shown first under the report."""
    links = []
    if release:
        links.append({"title": f"[S1] {release_title(release)}: {release.get('title') or ''}", "uri": release["url"]})
    if filing:
        links.append({"title": f"[S2] {filing_title(filing)}: management's discussion and notes", "uri": filing["url"]})
    return links


def book_entries(release: Source, filing: Source) -> list[dict[str, Any]]:
    """The arguments of web_research.SourceBook.add for the known SEC sources (read in full: kind "comunicat")."""
    entries = []
    if release:
        entries.append({"kind": "comunicat", "title": f"{release_title(release)}: {release.get('title') or ''}",
                        "url": release["url"], "domain": "sec.gov", "date_": release["filed"],
                        "text": release["text"], "source": "SEC", "source_id": "S1"})
    if filing:
        entries.append({"kind": "comunicat", "title": filing_title(filing), "url": filing["url"], "domain": "sec.gov",
                        "date_": filing["filed"], "text": filing["text"], "source": "SEC", "source_id": "S2"})
    return entries


def research_lines(release: Source, filing: Source, chars: int) -> str:
    """What the web research already has from the SEC (the model must not search for it again)."""
    lines = [f"- [S1] ✓ The earnings release of {release['filed']} (SEC {release.get('form') or '8-K'}, primary "
             f"source — its guidance and segment figures take priority):\n{release['text'][:chars]}" if release
             else "- The SEC earnings release is not available (look for the guidance on the web)."]
    if filing:
        lines.append(f"- [S2] ✓ The {filing['form']} filed {filing['filed']} (SEC, management's discussion and notes: "
                     f"segment drivers, backlog, asset lives):\n{filing['text'][:chars]}")
    return "\n".join(lines)
