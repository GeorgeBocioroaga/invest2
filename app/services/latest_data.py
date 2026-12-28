"""The newest stored row of each symbol, for many symbols at once: one query per kind of data, whatever their number.
Database only; the thesis desk and the alert engine read through it."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.db.models import CompanyAnalysis, DailyPrice, EarningsEvent, FundamentalsSnapshot, ScoreSnapshot, Ticker


@dataclass(frozen=True)
class PricePoint:
    value: float
    as_of: date | None  # None: the ticker's own field, which keeps no date


def _newest(db: Session, model: Any, symbols: Collection[str], *order: Any) -> dict[str, Any]:
    if not symbols:
        return {}
    place = func.row_number().over(partition_by=model.symbol, order_by=order).label("place")
    ranked = select(model.id, place).where(model.symbol.in_(symbols)).subquery()
    rows = db.execute(select(model).join(ranked, model.id == ranked.c.id).where(ranked.c.place == 1)).scalars()
    return {row.symbol: row for row in rows}


def latest_snapshots(db: Session, symbols: Collection[str]) -> dict[str, FundamentalsSnapshot]:
    return _newest(db, FundamentalsSnapshot, symbols, FundamentalsSnapshot.as_of_date.desc(),
                   FundamentalsSnapshot.id.desc())


def latest_scores(db: Session, symbols: Collection[str]) -> dict[str, ScoreSnapshot]:
    return _newest(db, ScoreSnapshot, symbols, ScoreSnapshot.as_of_ts.desc(), ScoreSnapshot.id.desc())


def latest_analyses(db: Session, symbols: Collection[str]) -> dict[str, CompanyAnalysis]:
    return _newest(db, CompanyAnalysis, symbols, CompanyAnalysis.created_at.desc(), CompanyAnalysis.id.desc())


def latest_closes(db: Session, symbols: Collection[str], until: date | None = None) -> dict[str, PricePoint]:
    """The last daily close of each symbol; `until`: the last one known on that day."""
    if not symbols:
        return {}
    where = [DailyPrice.symbol.in_(symbols), DailyPrice.close > 0]
    if until is not None:
        where.append(DailyPrice.date <= until)
    last = select(DailyPrice.symbol, func.max(DailyPrice.date).label("day")).where(*where).group_by(
        DailyPrice.symbol).subquery()
    rows = db.execute(select(DailyPrice.symbol, DailyPrice.close, DailyPrice.date).join(
        last, and_(DailyPrice.symbol == last.c.symbol, DailyPrice.date == last.c.day))).all()
    return {symbol: PricePoint(float(close), day) for symbol, close, day in rows}


def latest_prices(db: Session, symbols: Collection[str],
                  snapshots: dict[str, FundamentalsSnapshot] | None = None) -> dict[str, PricePoint]:
    """The last known price: the newer of the fundamentals snapshot and the daily close (the snapshot on the same day:
    it is read during the session), else the undated one of the ticker."""
    if not symbols:
        return {}
    snapshots = latest_snapshots(db, symbols) if snapshots is None else snapshots
    undated = db.execute(select(Ticker.symbol, Ticker.current_price)
                         .where(Ticker.symbol.in_(symbols), Ticker.current_price > 0)).all()
    prices = {symbol: PricePoint(float(price), None) for symbol, price in undated}
    prices.update(latest_closes(db, symbols))
    for symbol, snapshot in snapshots.items():
        known = prices.get(symbol)
        if snapshot.current_price and snapshot.current_price > 0 and (
                known is None or known.as_of is None or known.as_of <= snapshot.as_of_date):
            prices[symbol] = PricePoint(float(snapshot.current_price), snapshot.as_of_date)
    return prices


def next_earnings(db: Session, symbols: Collection[str], today: date) -> dict[str, date]:
    if not symbols:
        return {}
    return dict(db.execute(select(EarningsEvent.symbol, func.min(EarningsEvent.earnings_date))
                           .where(EarningsEvent.symbol.in_(symbols), EarningsEvent.earnings_date >= today)
                           .group_by(EarningsEvent.symbol)).tuples().all())
