"""Tranzacțiile insiderilor (conducere, directori, acționari cu peste 10%).

Sursa primară: formularele SEC Form 4 (XML). Yahoo Finance e doar rezervă, pentru că:
- întârzie: la AVGO, în noiembrie 2026, Yahoo avea ultima tranzacție din 10 iulie, iar SEC avea și
  formularele din septembrie;
- nu spune dacă o vânzare a fost făcută printr-un plan Rule 10b5-1 (programată cu luni înainte).
  Form 4 are din aprilie 2023 o bifă pentru asta (aff10b5One), plus note de subsol.

Ce e semnal și ce nu:
- cumpărările pe piață (cod P) sunt tipul cel mai informativ, mai ales când cumpără mai mulți insideri
  în aceeași perioadă („cumpărare în grup") sau când cumpără conducerea executivă;
- vânzările (cod S) spun mai puțin (diversificare, taxe, lichiditate), iar cele prin plan 10b5-1 și mai puțin;
- acordările (A), exercitările (M), reținerile pentru taxe (F) și donațiile (G) nu sunt decizii de piață.

Amendamentele (4/A) și formularele anuale (Form 5) nu sunt citite, ca să nu dubleze tranzacțiile.
"""

from __future__ import annotations

import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.core import i18n
from app.core.i18n import _
from app.services.analysis.form4 import (  # noqa: F401 - re-exported (builder, routes, tests)
    CODES,
    FILING_LIMIT,
    MARKET_KINDS,
    OTHER_LABEL,
    TEN_PCT_OWNER,
    _num,
    filing_rows,
    form4_filings,
    is_executive,
    parse_form4,
)
from app.services import sec_cache
from app.services.analysis.sec_edgar import ANALYSIS_SUBMISSIONS_MAX_AGE_HOURS
from app.services.sec_client import SecClient

logger = logging.getLogger(__name__)

WINDOW_DAYS = 365        # perioada analizată
RECENT_DAYS = 90         # fereastra „recent"
ROW_LIMIT = 150          # câte tranzacții se păstrează în analiză
CLUSTER_BUYERS = 3       # cumpărare în grup = cel puțin 3 insideri diferiți...
CLUSTER_DAYS = 30        # ...care cumpără pe piață în aceeași fereastră de 30 de zile
BIG_SALE_PCT = 20.0      # o vânzare de peste 20% din deținere merită semnalată

# Formularele depuse nu se mai schimbă: cache în memorie pe numărul de înregistrare (accession)
_doc_cache: dict[str, dict[str, Any]] = {}
_cache_lock = threading.Lock()
_CACHE_MAX = 5000


def _usd(value: float | None) -> str:
    if not value:
        return "$0"
    for threshold, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= threshold:
            return f"${value / threshold:.1f}{suffix}"
    return f"${value:,.0f}"


def count_label(n: Any, one: str, many: str) -> str:
    """„1 insider", „5 insiders" în limba cererii. `one` / `many` sunt cuvintele englezești („transaction",
    „transactions"), traduse prin catalog; în română se aplică și acordul numeralului: 1 insider, 5 insideri,
    20 de insideri, 105 insideri."""
    number = int(n or 0)
    word = _(one) if number == 1 else _(many)
    if i18n.get_lang() != "ro" or number == 1:
        return f"{number} {word}"
    rest = number % 100
    return f"{number} de {word}" if number >= 20 and (rest == 0 or rest >= 20) else f"{number} {word}"


def _load_document(client: SecClient, filing: dict[str, Any]) -> dict[str, Any] | None:
    """The parsed form: from memory, else from the disk cache (kept forever: data/cache/sec/form4), else downloaded,
    parsed and stored on disk, so a regeneration or a restart reads it again without asking the SEC. A form stored
    before its issuer was read (no "issuer_cik") is downloaded once more: it may be about another company's shares."""
    accession = filing["accession"]
    with _cache_lock:
        cached = _doc_cache.get(accession)
    if cached is not None:
        return cached
    disk = sec_cache.default_cache()
    doc = disk.read("form4", accession)
    if not isinstance(doc, dict) or "issuer_cik" not in doc:
        try:
            doc = parse_form4(client.get_text(filing["xml_url"]))
        except Exception as exc:
            logger.info("form4_unavailable", extra={"url": filing["xml_url"], "error": str(exc)[:200]})
            return None
        disk.write("form4", accession, doc)
    with _cache_lock:
        if len(_doc_cache) >= _CACHE_MAX:
            _doc_cache.clear()
        _doc_cache[accession] = doc
    return doc


def fetch_insider_transactions(symbol: str, contact_email: str, now: datetime | None = None,
                               limit: int = FILING_LIMIT) -> dict[str, Any]:
    """Tranzacțiile din formularele 4 depuse în ultimele 12 luni. {"error": ...} dacă SEC nu e disponibil."""
    if not contact_email:
        return {"error": "SEC_CONTACT_EMAIL is not configured."}
    today = (now or datetime.now(tz=timezone.utc)).date()
    client = SecClient(contact_email)
    try:
        cik = client.cik_for(symbol)
        if cik is None:
            return {"error": "Symbol not found in the SEC database (foreign issuer or ETF)."}
        filings, total = form4_filings(client.submissions(cik, max_age_hours=ANALYSIS_SUBMISSIONS_MAX_AGE_HOURS), cik,
                                       today - timedelta(days=WINDOW_DAYS), limit)
    except Exception as exc:
        logger.warning("form4_list_failed", extra={"symbol": symbol, "error": str(exc)})
        return {"error": f"SEC unavailable: {str(exc)[:150]}"}

    rows: list[dict[str, Any]] = []
    failed = 0
    with ThreadPoolExecutor(max_workers=4) as pool:  # ritmul e limitat oricum la 5 cereri/s de SecClient
        for filing, doc in zip(filings, pool.map(lambda f: _load_document(client, f), filings)):
            if doc is None:
                failed += 1
                continue
            rows.extend(filing_rows(doc, filing))
    rows.sort(key=lambda r: (r["date"], r["filed"] or ""), reverse=True)
    return {
        "cik": cik,
        "transactions": rows,
        "filings": len(filings),
        "filings_in_window": total,
        "failed": failed,
        "coverage_from": filings[-1]["filed"] if filings and total > len(filings) else None,
    }


# ── Rezervă: Yahoo Finance ───────────────────────────────────────────────────

_YAHOO_CODES = (("purchase", "P"), ("sale", "S"), ("award", "A"), ("grant", "A"), ("gift", "G"),
                ("exercise", "M"), ("conversion", "M"))


def parse_yahoo_transactions(frame: Any) -> list[dict[str, Any]]:
    """yfinance `insider_transactions` în același format (fără plan 10b5-1 și fără deținerea rămasă)."""
    if frame is None or getattr(frame, "empty", True):
        return []
    rows = []
    for _, record in frame.iterrows():
        text = str(record.get("Text") or "")
        lower = text.lower()
        code = next((c for word, c in _YAHOO_CODES if word in lower), "")
        kind, label = CODES.get(code, ("other", text.split(" at price")[0].strip() or OTHER_LABEL))
        when = record.get("Start Date")
        day = when.date().isoformat() if hasattr(when, "date") else str(when or "")[:10]
        shares, value = _num(record.get("Shares")), _num(record.get("Value"))
        quoted = text.split("at price", 1)[1].split("per share")[0] if "at price" in text else ""
        prices = [float(p) for p in re.findall(r"\d+(?:\.\d+)?", quoted) if float(p) > 0]
        position = str(record.get("Position") or "").strip()
        rows.append({
            "date": day, "filed": None, "insider": str(record.get("Insider") or "—").strip(), "role": position or "—",
            "officer": "officer" in position.lower() or is_executive(position),
            "director": "director" in position.lower(), "ten_pct": "beneficial" in position.lower(),
            "executive": is_executive(position),
            "code": code, "kind": kind, "kind_label": label, "disposed": kind in ("sell", "gift", "tax"),
            "shares": shares, "value": value or None, "price": round(value / shares, 4) if value and shares else None,
            "price_low": min(prices) if prices else None, "price_high": max(prices) if prices else None,
            "planned": None, "ownership": str(record.get("Ownership") or ""),
            "holding_after": None, "pct_of_holding": None,
            "url": str(record.get("URL") or "") or None, "source": "Yahoo",
        })
    rows.sort(key=lambda r: r["date"], reverse=True)
    return rows


# ── Sumar și semnale ─────────────────────────────────────────────────────────

def _window(rows: list[dict[str, Any]], since: str) -> dict[str, Any]:
    selected = [r for r in rows if r["date"] >= since]
    buys = [r for r in selected if r["kind"] == "buy"]
    sells = [r for r in selected if r["kind"] == "sell"]
    buy_value = sum(r["value"] or 0 for r in buys)
    sell_value = sum(r["value"] or 0 for r in sells)
    known = [r for r in sells if r["planned"] is not None]  # Yahoo nu spune dacă vânzarea e prin plan
    planned_value = sum(r["value"] or 0 for r in known if r["planned"])
    unplanned = [r for r in known if not r["planned"]]
    return {
        "buys": len(buys), "buyers": len({r["insider"] for r in buys}),
        "buy_value": round(buy_value, 2), "buy_shares": sum(r["shares"] or 0 for r in buys),
        "sells": len(sells), "sellers": len({r["insider"] for r in sells}),
        "sell_value": round(sell_value, 2), "sell_shares": sum(r["shares"] or 0 for r in sells),
        "planned_sell_value": round(planned_value, 2) if known else None,
        "planned_sell_pct": round(planned_value / sell_value * 100, 1) if known and sell_value else None,
        "discretionary_sells": len(unplanned) if known else None,
        "discretionary_sellers": len({r["insider"] for r in unplanned}) if known else None,
        "discretionary_sell_value": round(sum(r["value"] or 0 for r in unplanned), 2) if known else None,
        "net_value": round(buy_value - sell_value, 2),
    }


def find_cluster(rows: list[dict[str, Any]], since: str) -> dict[str, Any] | None:
    """Cea mai recentă cumpărare în grup: ≥ CLUSTER_BUYERS insideri distincți în CLUSTER_DAYS zile."""
    buys = sorted((r for r in rows if r["kind"] == "buy" and r["date"] >= since), key=lambda r: r["date"])
    latest = None
    for i, first in enumerate(buys):
        end = (date.fromisoformat(first["date"]) + timedelta(days=CLUSTER_DAYS)).isoformat()
        group = [r for r in buys[i:] if r["date"] <= end]
        insiders = sorted({r["insider"] for r in group})
        if len(insiders) >= CLUSTER_BUYERS:
            latest = {"start": first["date"], "end": group[-1]["date"], "insiders": insiders,
                      "value": round(sum(r["value"] or 0 for r in group), 2)}
    return latest


def build_insider_view(sec: dict[str, Any] | None, yahoo_rows: list[dict[str, Any]],
                       now: datetime | None = None) -> dict[str, Any]:
    """Tranzacțiile din ultimele 12 luni + sumarul pe 90 de zile / 12 luni. SEC are prioritate."""
    today = (now or datetime.now(tz=timezone.utc)).date()
    use_sec = bool(sec) and not sec.get("error") and sec.get("transactions") is not None
    rows = sec["transactions"] if use_sec else (yahoo_rows or [])
    since_year = (today - timedelta(days=WINDOW_DAYS)).isoformat()
    since_recent = (today - timedelta(days=RECENT_DAYS)).isoformat()
    rows = [r for r in rows if r.get("date") and r["date"] >= since_year]
    market = [r for r in rows if r["kind"] in MARKET_KINDS]
    summary = {
        "recent": _window(rows, since_recent),
        "year": _window(rows, since_year),
        "cluster": find_cluster(rows, since_year),
        "last_buy": next((r for r in rows if r["kind"] == "buy"), None),
        "last_sell": next((r for r in rows if r["kind"] == "sell"), None),
        "executive_buys": [r for r in rows if r["kind"] == "buy" and r["executive"]][:5],
        "big_sales": [r for r in rows if r["kind"] == "sell" and r["date"] >= since_recent
                      and (r["pct_of_holding"] or 0) >= BIG_SALE_PCT and (r["officer"] or r["director"])][:5],
        "plan_known": any(r["planned"] is not None for r in market),
    }
    return {
        "source": "SEC Form 4" if use_sec else "Yahoo Finance",
        "fallback_reason": None if use_sec else (sec or {}).get("error"),
        "as_of": today.isoformat(),
        "window_days": WINDOW_DAYS,
        "recent_days": RECENT_DAYS,
        "filings": sec.get("filings") if use_sec else None,
        "filings_in_window": sec.get("filings_in_window") if use_sec else None,
        "coverage_from": sec.get("coverage_from") if use_sec else None,
        "transactions": rows[:ROW_LIMIT],
        "total_transactions": len(rows),
        "summary": summary,
    }


def insider_signals(summary: dict[str, Any]) -> list[dict[str, str]]:
    """Observațiile de afișat, în ordinea importanței (tone: pos / neg / neutral). Descriptive, nu recomandări.
    Se calculează la afișare, deci textele sunt în limba cererii."""
    recent, year = summary.get("recent") or {}, summary.get("year") or {}
    if not year:
        return []
    signals = []
    cluster, last_buy = summary.get("cluster"), summary.get("last_buy")
    described = None  # cumpărarea deja numită explicit (ca să nu apară de două ori)
    if cluster:
        signals.append({"tone": "pos", "text": _(
            "Cluster buy: %(count)s insiders bought on the open market between %(start)s and %(end)s (%(value)s) "
            "— the strongest kind of insider signal.",
            count=len(cluster["insiders"]), start=cluster["start"], end=cluster["end"], value=_usd(cluster["value"]))})
    elif recent.get("buys"):
        signals.append({"tone": "pos", "text": _(
            "Open-market purchases in the last 90 days: %(transactions)s, %(insiders)s, %(value)s.",
            transactions=count_label(recent["buys"], "transaction", "transactions"),
            insiders=count_label(recent["buyers"], "insider", "insiders"), value=_usd(recent["buy_value"]))})
    elif last_buy:
        described = last_buy
        signals.append({"tone": "neutral", "text": _(
            "Last open-market purchase: %(date)s, %(insider)s (%(value)s).",
            date=last_buy["date"], insider=last_buy["insider"], value=_usd(last_buy["value"]))})
    else:
        signals.append({"tone": "neutral", "text": _(
            "No open-market purchases in the last 12 months — common at large companies, where management "
            "receives shares as compensation.")})
    executive = next(iter(summary.get("executive_buys") or []), None)
    if executive and executive != described:
        signals.append({"tone": "pos", "text": _(
            "%(insider)s (%(role)s) bought on the open market on %(date)s: %(value)s.",
            insider=executive["insider"], role=_(executive["role"]), date=executive["date"],
            value=_usd(executive["value"]))})
    if year.get("sells"):
        params = {"value": _usd(year["sell_value"]), "insiders": count_label(year["sellers"], "insider", "insiders")}
        if year.get("planned_sell_pct") is not None:
            text = _("Open-market sales in the last 12 months: %(value)s (%(insiders)s), of which %(pct)s%% "
                     "through pre-scheduled 10b5-1 plans.", pct=f"{year['planned_sell_pct']:.0f}", **params)
        else:
            text = _("Open-market sales in the last 12 months: %(value)s (%(insiders)s).", **params)
        signals.append({"tone": "neutral", "text": text})
    if recent.get("discretionary_sell_value"):
        signals.append({"tone": "neg", "text": _(
            "Sales without a 10b5-1 plan (discretionary decisions) in the last 90 days: %(value)s, %(insiders)s.",
            value=_usd(recent["discretionary_sell_value"]),
            insiders=count_label(recent["discretionary_sellers"], "insider", "insiders"))})
    for sale in (summary.get("big_sales") or [])[:3]:
        params = {"insider": sale["insider"], "role": _(sale["role"]), "pct": f"{sale['pct_of_holding']:.0f}",
                  "date": sale["date"]}
        if sale.get("planned"):
            text = _("%(insider)s (%(role)s) sold ≈%(pct)s%% of their holding on %(date)s (10b5-1 plan).", **params)
        else:
            text = _("%(insider)s (%(role)s) sold ≈%(pct)s%% of their holding on %(date)s.", **params)
        signals.append({"tone": "neg", "text": text})
    return signals
