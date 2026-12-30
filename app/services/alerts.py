"""The alert engine (WP-09): looks at the companies the user follows, runs the detectors (alert_detectors.py) and keeps
each new event once. Deterministic, no AI. Runs as the job "alerts" (python -m app.cli alerts).

Network: only the SEC's filing index of each company, through the disk cache, and only with SEC_CONTACT_EMAIL; prices,
estimates, earnings dates and Form 4 filings are the ones the other jobs brought.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from collections.abc import Collection
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.core import i18n
from app.core.config import Settings
from app.db.models import CompanyAnalysis, EarningsEvent, MarketAlert
from app.db.thesis_models import ALERT_CATEGORIES, ALERT_SEVERITIES
from app.services import alert_detectors as detectors
from app.services import insider_scoring, sec_cache
from app.services.alert_types import AlertDraft, SymbolContext
from app.services.analysis.store import load_payload
from app.services.latest_data import latest_analyses, latest_prices, latest_scores, latest_snapshots
from app.services.sec_client import SecClient
from app.services.thesis_desk import followed_symbols, latest_report, theses
from app.services.verified_overlay import overlay

logger = logging.getLogger(__name__)

ANALYSIS_DAYS = 90  # a company analysed this recently is followed too
SUBMISSIONS_MAX_AGE_HOURS = 1.0  # a filing index on disk is reused this long
MAX_SEC_FAILURES = 3  # in a row, before the rest of the run reads only the disk
TITLE_MAX = 240


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


def today() -> date:
    return _now().date()


# ── What is known about the companies (database only) ────────────────────────

def tracked_symbols(db: Session, now: datetime | None = None) -> list[str]:
    """The active watchlist, the theses not passed or exited, and the companies analysed in the last 90 days."""
    since = (now or _now()) - timedelta(days=ANALYSIS_DAYS)
    analysed = db.execute(select(CompanyAnalysis.symbol).where(CompanyAnalysis.created_at >= since).distinct()).scalars()
    return sorted(set(followed_symbols(db)) | set(analysed))


def load_contexts(db: Session, symbols: Collection[str], day: date) -> list[SymbolContext]:
    snapshots, written = latest_snapshots(db, symbols), theses(db)
    prices, scores = latest_prices(db, symbols, snapshots), latest_scores(db, symbols)
    analyses = latest_analyses(db, symbols)
    events: dict[str, list[EarningsEvent]] = {}
    if symbols:
        for event in db.execute(select(EarningsEvent).where(
                EarningsEvent.symbol.in_(symbols),
                EarningsEvent.earnings_date >= day - timedelta(days=detectors.EARNINGS_REPORTED_DAYS),
                EarningsEvent.earnings_date <= day + timedelta(days=detectors.EARNINGS_AHEAD_DAYS))).scalars():
            events.setdefault(event.symbol, []).append(event)
    contexts = []
    for symbol in symbols:
        row = analyses.get(symbol)
        payload = load_payload(row) or {}
        report_row, report_payload = latest_report(db, row, payload) or (None, {})
        analysed_on = row.created_at.date() if row else None
        verified = overlay(payload.get("verified_data"), snapshots.get(symbol), prices.get(symbol), analysed_on)
        contexts.append(SymbolContext(
            symbol=symbol, today=day, thesis=written.get(symbol), report=report_payload.get("report"),
            report_id=report_row.id if report_row else None, verified=verified, analysed_on=analysed_on,
            snapshot=snapshots.get(symbol), price=prices.get(symbol), score=scores.get(symbol), earnings=tuple(events.get(symbol, ()))))
    return contexts


def live_verified_overlay(db: Session, symbol: str) -> dict[str, Any]:
    """The verified data of the symbol's last analysis with the newest daily numbers over it."""
    return load_contexts(db, [symbol], today())[0].verified


def _latest_sale(event_key: str, detail_json: str | None) -> str:
    """The day the newest sale the alert counted was filed; the date in its key when the detail does not have it."""
    try:
        return str(json.loads(detail_json or "{}")["params"]["latest_date"])
    except (ValueError, KeyError, TypeError):
        return event_key.rsplit(":", 1)[-1]


def covered_sales(db: Session, symbols: Collection[str]) -> dict[str, str]:
    """For each symbol, the newest insider sale (by filing) its alerts on the total already counted, the dismissed ones
    too."""
    rows = db.execute(select(MarketAlert.symbol, MarketAlert.event_key, MarketAlert.detail_json).where(
        MarketAlert.symbol.in_(symbols), MarketAlert.event_key.like("insider:sales:%"))).all()
    covered: dict[str, str] = {}
    for symbol, key, detail in rows:
        covered[symbol] = max(covered.get(symbol, ""), _latest_sale(key, detail))
    return covered


# ── The SEC filing index ─────────────────────────────────────────────────────

class _FilingIndex:
    """The submissions of a company: from the SEC (reusing a copy up to an hour old), or only from the disk."""

    def __init__(self, contact_email: str, cached_only: bool) -> None:
        self._client = SecClient(contact_email) if contact_email and not cached_only else None
        self._failures = 0

    def read(self, symbol: str) -> tuple[int, dict[str, Any]] | None:
        if self._client is not None:
            try:
                cik = self._client.cik_for(symbol)
                found = (cik, self._client.submissions(cik, max_age_hours=SUBMISSIONS_MAX_AGE_HOURS)) if cik else None
                self._failures = 0
                return found
            except Exception as exc:
                logger.warning("alert_filings_failed", extra={"symbol": symbol, "error": str(exc)[:200]})
                self._failures += 1
                if self._failures >= MAX_SEC_FAILURES:
                    self._client = None
        cik = insider_scoring.cached_cik(symbol)
        stored = sec_cache.default_cache().read("submissions", f"CIK{cik:010d}") if cik else None
        return (cik, stored) if stored else None


# ── The run ──────────────────────────────────────────────────────────────────

def detect(ctx: SymbolContext, filings: _FilingIndex, now: datetime,
           covered_sales_until: str | None = None) -> tuple[list[AlertDraft], int]:
    """(events, detectors that failed): one that fails is logged and the others still run."""
    def sec() -> list[AlertDraft]:
        found = filings.read(ctx.symbol)
        return detectors.sec_filings(ctx.symbol, *found, ctx.today) if found else []

    def insider() -> list[AlertDraft]:
        view = insider_scoring.cached_insider_view(ctx.symbol, now)
        return detectors.insider_events(ctx.symbol, view, ctx.today, covered_sales_until=covered_sales_until)

    checks = {"sec_filing": sec, "insider": insider,
              **{name: (lambda check=check: check(ctx)) for name, check in detectors.FROM_CONTEXT.items()}}
    drafts, failed = [], 0
    for name, check in checks.items():
        try:
            drafts += check()
        except Exception:
            logger.exception("alert_detector_failed", extra={"symbol": ctx.symbol, "detector": name})
            failed += 1
    return drafts, failed


def store_alerts(db: Session, drafts: list[AlertDraft], now: datetime | None = None) -> list[AlertDraft]:
    """Adds the events not seen before and returns them; the unique event_key decides, in the database."""
    fresh = []
    for draft in drafts:
        added = db.execute(insert(MarketAlert).values(
            symbol=draft.symbol, created_at=now or _now(), event_key=draft.event_key, category=draft.category,
            severity=draft.severity, title=i18n.gettext(draft.text, "en", **draft.params)[:TITLE_MAX], url=draft.url,
            detail_json=json.dumps({"text": draft.text, "params": draft.params}, ensure_ascii=False),
        ).on_conflict_do_nothing(index_elements=["event_key"]))
        if added.rowcount:
            fresh.append(draft)
    return fresh


def run_alerts(db: Session, settings: Settings, cached_only: bool = False, now: datetime | None = None) -> dict[str, Any]:
    now = now or _now()
    symbols = tracked_symbols(db, now)
    contexts, covered = load_contexts(db, symbols, now.date()), covered_sales(db, symbols)
    db.commit()  # no transaction stays open during the requests to the SEC
    filings = _FilingIndex(settings.SEC_CONTACT_EMAIL, cached_only)
    drafts, failed = [], 0
    for ctx in contexts:
        found, errors = detect(ctx, filings, now, covered.get(ctx.symbol))
        drafts += found
        failed += errors
    fresh = store_alerts(db, drafts, now)
    db.commit()
    return {"symbols": len(contexts), "events": len(drafts), "created": len(fresh),
            "by_category": dict(Counter(draft.category for draft in fresh)), "failed_checks": failed}


# ── Reading and marking (the pages) ──────────────────────────────────────────

def _unread() -> tuple:
    return MarketAlert.dismissed_at.is_(None), MarketAlert.read_at.is_(None)


def unread_count(db: Session) -> int:
    return int(db.scalar(select(func.count()).select_from(MarketAlert).where(*_unread())) or 0)


def alert_title(alert: MarketAlert) -> str:
    """The title in the language of the request; the stored English one when it cannot be rebuilt."""
    try:
        detail = json.loads(alert.detail_json or "{}")
        params = {name: i18n.translate(value) if name == "indicator" else value
                  for name, value in detail["params"].items()}
        return i18n.gettext(detail["text"], **params)
    except (ValueError, KeyError, TypeError, AttributeError):
        return alert.title


def list_alerts(db: Session, *, severity: str | None = None, category: str | None = None, symbol: str | None = None,
                unread: bool = False, limit: int = 200) -> tuple[list[MarketAlert], int]:
    """(the newest alerts not dismissed that match, how many match). An unknown severity or category is ignored."""
    where = [*_unread()] if unread else [MarketAlert.dismissed_at.is_(None)]
    if severity in ALERT_SEVERITIES:
        where.append(MarketAlert.severity == severity)
    if category in ALERT_CATEGORIES:
        where.append(MarketAlert.category == category)
    if symbol:
        where.append(MarketAlert.symbol == symbol)
    total = db.scalar(select(func.count()).select_from(MarketAlert).where(*where)) or 0
    rows = db.execute(select(MarketAlert).where(*where)
                      .order_by(MarketAlert.created_at.desc(), MarketAlert.id.desc()).limit(limit)).scalars().all()
    return list(rows), int(total)


def mark_read(db: Session, alert_id: int) -> MarketAlert | None:
    alert = db.get(MarketAlert, alert_id)
    if alert is not None and alert.read_at is None:
        alert.read_at = _now()
        db.flush()
    return alert


def dismiss(db: Session, alert_id: int) -> MarketAlert | None:
    alert = db.get(MarketAlert, alert_id)
    if alert is not None and alert.dismissed_at is None:
        alert.dismissed_at = _now()
        db.flush()
    return alert


def mark_all_read(db: Session) -> int:
    return db.execute(update(MarketAlert).where(*_unread()).values(read_at=_now())
                      .execution_options(synchronize_session="fetch")).rowcount
