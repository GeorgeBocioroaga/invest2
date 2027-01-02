"""SEC Form 4 parsing, without network: the list of filings in a company's submissions, the XML of one form
(owners, share transactions, holdings, 10b5-1 plan box and footnotes) and its rows for the analysis (tranches
grouped by date and code, weighted average price, share of the holding).

The fetching (rate limit, cache of parsed forms) and the summary live in `insiders.py`."""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from datetime import date
from typing import Any

from app.services.sec_client import ARCHIVE_URL

# Codurile tranzacțiilor din Form 4 → (tip, etichetă). Etichetele se salvează în analiză în engleză și se
# traduc la afișare (app/locales/ro/analysis_labels.json).
OTHER_LABEL = "Other transaction"
CODES: dict[str, tuple[str, str]] = {
    "P": ("buy", "Open-market purchase"),
    "S": ("sell", "Open-market sale"),
    "A": ("award", "Grant / award"),
    "M": ("exercise", "Exercise / conversion"),
    "X": ("exercise", "Option exercise"),
    "O": ("exercise", "Option exercise"),
    "C": ("exercise", "Conversion"),
    "F": ("tax", "Tax withholding"),
    "G": ("gift", "Gift"),
    "D": ("other", "Disposition to issuer"),
    "W": ("other", "Inheritance"),
    "J": ("other", OTHER_LABEL),
}
TEN_PCT_OWNER = "10% owner"
MARKET_KINDS = ("buy", "sell")

FILING_LIMIT = 80        # câte formulare se citesc cel mult (5 cereri/s → ~16 s)

_PLAN_RE = re.compile(r"10b5\s*-\s*1", re.I)
_NOT_PLAN_RE = re.compile(r"\bnot\b[^.]{0,80}10b5\s*-\s*1", re.I)


def _num(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(result) or math.isinf(result) else result


def is_executive(title: str | None) -> bool:
    """CEO, CFO, COO, alți „Chief ... Officer" sau președintele companiei (nu vicepreședinții)."""
    text = (title or "").lower()
    if "vice president" in text or re.search(r"\b(vp|svp|evp)\b", text):
        return False
    return bool(re.search(r"\b(ceo|cfo|coo|chief|president)\b", text))


# ── SEC: lista formularelor și parsarea XML ──────────────────────────────────

def form4_filings(submissions: dict[str, Any], cik: int, since: date,
                  limit: int = FILING_LIMIT) -> tuple[list[dict[str, Any]], int]:
    """Formularele 4 depuse de la `since` (cele mai noi primele) și câte sunt în total în fereastră."""
    recent = ((submissions.get("filings") or {}).get("recent")) or {}
    rows = zip(recent.get("form") or [], recent.get("filingDate") or [], recent.get("accessionNumber") or [],
               recent.get("primaryDocument") or [])
    found = []
    for form, filed, accession, document in rows:
        if form != "4" or str(filed) < since.isoformat():
            continue
        folder = ARCHIVE_URL.format(cik=cik, accession=accession.replace("-", ""), document="")
        found.append({
            "accession": accession,
            "filed": filed,
            "xml_url": folder + document.rsplit("/", 1)[-1],  # documentul brut, fără prefixul de afișare xsl…/
            "url": folder + document,                          # pagina formatată, pentru oameni
            "cik": int(cik),                                   # compania în al cărei index e formularul
        })
    return found[:limit], len(found)


def _value(node: ET.Element | None, path: str) -> str | None:
    if node is None:
        return None
    element = node.find(path)
    if element is None or element.text is None:
        return None
    return element.text.strip() or None


def _flag(text: str | None) -> bool:
    return (text or "").strip().lower() in ("1", "true")


def parse_form4(xml_text: str) -> dict[str, Any]:
    """Un formular 4: ale cui acțiuni sunt (emitentul), cine raportează, tranzacțiile (tabelul non-derivate) și
    deținerile rămase."""
    root = ET.fromstring(xml_text)
    issuer_cik = _value(root, "issuer/issuerCik")
    owners = []
    for owner in root.findall("reportingOwner"):
        relation = owner.find("reportingOwnerRelationship")
        owners.append({
            "name": _value(owner, "reportingOwnerId/rptOwnerName") or "—",
            "director": _flag(_value(relation, "isDirector")),
            "officer": _flag(_value(relation, "isOfficer")),
            "ten_pct": _flag(_value(relation, "isTenPercentOwner")),
            "title": _value(relation, "officerTitle"),
            "other": _value(relation, "otherText"),
        })
    plan_notes = set()
    for note in root.iter("footnote"):
        text = " ".join("".join(note.itertext()).split())
        if _PLAN_RE.search(text) and not _NOT_PLAN_RE.search(text):
            plan_notes.add(note.get("id"))

    def ownership(node: ET.Element) -> tuple[str, str]:
        """(D/I, natura deținerii). Trusturile apar toate ca „See Footnote": le deosebește nota de subsol."""
        nature_node = node.find("ownershipNature")
        notes = sorted(e.get("id") or "" for e in nature_node.iter("footnoteId")) if nature_node is not None else []
        nature = _value(node, "ownershipNature/natureOfOwnership/value") or ""
        return ((_value(node, "ownershipNature/directOrIndirectOwnership/value") or "").upper(),
                f"{nature}|{','.join(notes)}" if notes else nature)

    transactions = []
    for tx in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
        direct, nature = ownership(tx)
        notes = {element.get("id") for element in tx.iter("footnoteId")}
        transactions.append({
            "date": (_value(tx, "transactionDate/value") or "")[:10],
            "code": (_value(tx, "transactionCoding/transactionCode") or "").upper(),
            "shares": _num(_value(tx, "transactionAmounts/transactionShares/value")),
            "price": _num(_value(tx, "transactionAmounts/transactionPricePerShare/value")),
            "disposed": (_value(tx, "transactionAmounts/transactionAcquiredDisposedCode/value") or "").upper() == "D",
            "after": _num(_value(tx, "postTransactionAmounts/sharesOwnedFollowingTransaction/value")),
            "ownership": direct,
            "nature": nature,
            "plan_note": bool(notes & plan_notes),
        })
    holdings = []
    for holding in root.findall("nonDerivativeTable/nonDerivativeHolding"):
        direct, nature = ownership(holding)
        holdings.append({"after": _num(_value(holding, "postTransactionAmounts/sharesOwnedFollowingTransaction/value")),
                         "ownership": direct, "nature": nature})
    return {
        "issuer_cik": int(issuer_cik) if issuer_cik and issuer_cik.isdigit() else None,
        "issuer_symbol": (_value(root, "issuer/issuerTradingSymbol") or "").upper() or None,
        "owners": owners,
        "plan_box": _flag(_value(root, "aff10b5One")),
        "has_plan_notes": bool(plan_notes),
        "transactions": transactions,
        "holdings": holdings,
    }


def _role(owner: dict[str, Any]) -> str:
    if owner.get("officer"):
        title = owner.get("title") or "Officer"
        return f"{title}, director" if owner.get("director") else title
    if owner.get("director"):
        return "Director"
    if owner.get("ten_pct"):
        return TEN_PCT_OWNER
    return owner.get("other") or "—"


def _pct_of_holding(shares: float, after: float | None, disposed: bool) -> float | None:
    """Cât reprezintă tranzacția din deținerea de dinainte (aproximativ, la nivel de formular)."""
    if after is None or shares <= 0:
        return None
    before = after + shares if disposed else after - shares
    return round(shares / before * 100, 2) if before > 0 else None


def _issuer_mark(doc: dict[str, Any], filing: dict[str, Any]) -> dict[str, Any] | None:
    """What the rows say about whose shares they are: checked by CIK, or the ticker the form names when one of the two
    CIKs is not known. None for the shares of another company: its index also lists the forms it files as an owner."""
    company, issuer = filing.get("cik"), doc.get("issuer_cik")
    if company is None or issuer is None:
        return {"issuer_symbol": doc.get("issuer_symbol")}
    return {"cik_verified": True} if int(issuer) == int(company) else None


def filing_rows(doc: dict[str, Any], filing: dict[str, Any]) -> list[dict[str, Any]]:
    """Tranzacțiile unui formular, grupate pe (dată, cod): vânzările făcute în zeci de tranșe devin un rând,
    cu prețul mediu ponderat, intervalul de preț și valoarea totală. Niciun rând pentru acțiunile altei companii."""
    issuer_mark = _issuer_mark(doc, filing)
    if issuer_mark is None:
        return []
    owners = doc.get("owners") or [{"name": "—"}]
    main = owners[0]
    name = " / ".join(o["name"] for o in owners[:2]) + (" …" if len(owners) > 2 else "")

    # Deținerea totală după formular: ultima valoare raportată pe fiecare linie (directă, fiecare trust)
    lines: dict[tuple[str, str], float] = {}
    for item in [*doc.get("transactions", []), *doc.get("holdings", [])]:
        if item.get("after") is not None:
            lines[(item.get("ownership") or "", item.get("nature") or "")] = item["after"]
    holding_after = sum(lines.values()) if lines else None

    groups: dict[tuple[str, str, bool], dict[str, Any]] = {}
    for tx in doc.get("transactions", []):
        if not tx["date"] or not tx["code"] or not tx["shares"]:
            continue
        key = (tx["date"], tx["code"], tx["disposed"])
        kind, label = CODES.get(tx["code"], ("other", OTHER_LABEL))  # codul rămâne în câmpul „code"
        group = groups.get(key)
        if group is None:
            group = groups[key] = {
                "date": tx["date"], "filed": filing.get("filed"), "insider": name, "role": _role(main),
                "officer": bool(main.get("officer")), "director": bool(main.get("director")),
                "ten_pct": bool(main.get("ten_pct")),
                "executive": bool(main.get("officer")) and is_executive(main.get("title")),
                "code": tx["code"], "kind": kind, "kind_label": label, "disposed": tx["disposed"],
                "shares": 0.0, "value": 0.0, "price": None, "price_low": None, "price_high": None,
                "planned": False, "ownership": set(), "_priced": 0.0,
                "url": filing.get("url"), "source": "SEC", **issuer_mark,
            }
        group["shares"] += tx["shares"]
        group["ownership"].add(tx["ownership"] or "?")
        if tx["price"]:
            group["value"] += tx["shares"] * tx["price"]
            group["_priced"] += tx["shares"]
            group["price_low"] = min(filter(None, (group["price_low"], tx["price"])))
            group["price_high"] = max(filter(None, (group["price_high"], tx["price"])))
        # cu note de subsol despre 10b5-1, ele spun exact ce tranzacție e în plan; altfel contează bifa formularului
        planned = tx["plan_note"] if doc.get("has_plan_notes") else doc.get("plan_box")
        if kind in MARKET_KINDS and planned:
            group["planned"] = True

    rows = []
    for group in groups.values():
        priced = group.pop("_priced")
        group["price"] = round(group["value"] / priced, 4) if priced else None
        group["value"] = round(group["value"], 2) if priced else None
        group["ownership"] = "/".join(sorted(group["ownership"]))
        group["holding_after"] = holding_after
        group["pct_of_holding"] = _pct_of_holding(group["shares"], holding_after, group["disposed"])
        rows.append(group)
    return rows
