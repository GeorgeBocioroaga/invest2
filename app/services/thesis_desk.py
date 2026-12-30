"""The rows of the Portfolio & Thesis Desk (/watchlist, WP-09): every company on the watchlist, with a thesis or
with notes in the journal, with its price against the targets, the latest score, the AI verdict, the next earnings date
and its unread alerts.
Read only, no network; one query per kind of data, whatever the number of companies."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import CompanyAnalysis, InvestmentThesis, MarketAlert, ThesisJournalEntry, Ticker, WatchlistItem
from app.db.thesis_models import CLOSED_STATUSES, THESIS_STATUSES
from app.services.analysis.schema import AXES
from app.services.analysis.store import load_payload, previous_report
from app.services.latest_data import latest_analyses, latest_prices, latest_scores, latest_snapshots, next_earnings

SCORE_PARTS = ("fundamental_score", "revision_score", "quality_score", "momentum_score", "insider_score")
_ORDER = {status: place for place, status in enumerate(
    ("holding", "high_conviction", "researching", "watching", None, *CLOSED_STATUSES))}


def active_watchlist(db: Session) -> dict[str, WatchlistItem]:
    rows = db.execute(select(WatchlistItem).where(WatchlistItem.active.is_(True))).scalars()
    return {row.symbol: row for row in rows}


def theses(db: Session) -> dict[str, InvestmentThesis]:
    return {row.symbol: row for row in db.execute(select(InvestmentThesis)).scalars()}


def followed_symbols(db: Session) -> list[str]:
    """The active watchlist and the theses still open."""
    still_open = {symbol for symbol, row in theses(db).items() if row.status not in CLOSED_STATUSES}
    return sorted(set(active_watchlist(db)) | still_open)


def journal_symbols(db: Session) -> list[str]:
    """A decision is measured for as long as its note exists, also after the thesis is closed."""
    return sorted(db.execute(select(ThesisJournalEntry.symbol).distinct()).scalars())


def distance_pct(price: float | None, target: float | None) -> float | None:
    """How far the price is from the target, in percent of the target (positive = above it)."""
    return (price / target - 1) * 100 if price is not None and target else None


def latest_report(db: Session, row: CompanyAnalysis | None,
                  payload: dict[str, Any] | None = None) -> tuple[CompanyAnalysis, dict[str, Any]] | None:
    """The newest analysis with an AI report: `row` (its payload, when already read), or the one before it."""
    if row is None:
        return None
    payload = load_payload(row) or {} if payload is None else payload
    return (row, payload) if payload.get("report") else previous_report(db, row)


def _verdict(db: Session, row: CompanyAnalysis | None) -> dict[str, Any] | None:
    found = latest_report(db, row)
    if found is None:
        return None
    report_row, payload = found
    created = report_row.created_at if report_row.created_at.tzinfo else report_row.created_at.replace(tzinfo=timezone.utc)
    verdict = payload["report"].get("verdict") or {}
    return {"axes": [(axis, verdict[axis]["rating"], verdict[axis].get("level")) for axis in AXES if axis in verdict],
            "created_at": created, "age_days": max(0, (datetime.now(tz=timezone.utc) - created).days)}


def unread_by_symbol(db: Session, symbols: list[str]) -> dict[str, int]:
    return dict(db.execute(
        select(MarketAlert.symbol, func.count()).where(
            MarketAlert.symbol.in_(symbols), MarketAlert.read_at.is_(None), MarketAlert.dismissed_at.is_(None))
        .group_by(MarketAlert.symbol)).tuples().all())


def desk_rows(db: Session, status: str | None = None, symbols: list[str] | None = None) -> list[dict[str, Any]]:
    """`status`: only the theses in this state. `symbols`: these companies instead, on the desk or not."""
    watched, written = active_watchlist(db), theses(db)
    # the journal outlives the thesis: its notes must stay within reach
    wanted = symbols if symbols is not None else sorted({*watched, *written, *journal_symbols(db)})
    if status in THESIS_STATUSES:
        wanted = [s for s in wanted if s in written and written[s].status == status]
    if not wanted:
        return []
    snapshots = latest_snapshots(db, wanted)
    prices = latest_prices(db, wanted, snapshots)
    scores, analyses = latest_scores(db, wanted), latest_analyses(db, wanted)
    earnings, unread = next_earnings(db, wanted, date.today()), unread_by_symbol(db, wanted)
    names = dict(db.execute(select(Ticker.symbol, Ticker.company_name).where(Ticker.symbol.in_(wanted))).tuples().all())
    rows = []
    for symbol in wanted:
        thesis, price, score = written.get(symbol), prices.get(symbol), scores.get(symbol)
        rows.append({
            "symbol": symbol, "company_name": names.get(symbol), "in_watchlist": symbol in watched,
            "notes": watched[symbol].notes if symbol in watched else None,
            "thesis": thesis, "status": thesis.status if thesis else None,
            "conviction": thesis.conviction if thesis else None,
            "price": price.value if price else None, "price_as_of": price.as_of if price else None,
            "price_change_pct": snapshots[symbol].price_change_pct if symbol in snapshots else None,
            "entry_distance_pct": distance_pct(price.value if price else None, thesis and thesis.target_entry_price),
            "exit_distance_pct": distance_pct(price.value if price else None, thesis and thesis.target_exit_price),
            "total_score": score.total_score if score else None,
            "score_parts": {part: getattr(score, part) for part in SCORE_PARTS} if score else {},
            "verdict": _verdict(db, analyses.get(symbol)),
            "next_earnings": earnings.get(symbol), "unread_alerts": unread.get(symbol, 0),
        })
    return sorted(rows, key=lambda row: (_ORDER.get(row["status"], len(_ORDER)), row["symbol"]))
