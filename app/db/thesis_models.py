"""The tables of the thesis desk and of the alert center (WP-09, migration 0014). Their own module, so models.py stays
under 400 lines; models.py re-exports them, which registers them on Base.metadata for init_db() and Alembic."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

THESIS_STATUSES = ("watching", "researching", "high_conviction", "holding", "passed", "exited")
CLOSED_STATUSES = ("passed", "exited")  # no longer followed: no alerts because of the thesis
ENTRY_TYPES = ("note", "buy_idea", "trim_idea", "review", "post_mortem")
ALERT_CATEGORIES = ("sec_filing", "insider", "watch_rule", "earnings", "revision", "valuation", "hype")
ALERT_SEVERITIES = ("high", "medium", "info")


class InvestmentThesis(Base):
    """Why a company is followed or held, and what would prove it wrong: one row per symbol."""

    __tablename__ = "investment_theses"

    symbol: Mapped[str] = mapped_column(String(10), ForeignKey("tickers.symbol"), primary_key=True)
    status: Mapped[str] = mapped_column(String(24), default="watching")  # THESIS_STATUSES
    conviction: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1–5
    thesis_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    bull_case: Mapped[str | None] = mapped_column(Text, nullable=True)
    bear_case: Mapped[str | None] = mapped_column(Text, nullable=True)
    invalidation_criteria: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_entry_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    target_exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    # [{"metric_key", "operator", "value", "indicator", "period"?}, …], checked by services/analysis/watch.py
    custom_rules_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ThesisJournalEntry(Base):
    """A dated note of the decision journal, with the prices of that moment: the return since then is measured
    against them, and against SPY."""

    __tablename__ = "thesis_journal_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(10), ForeignKey("tickers.symbol"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    entry_type: Mapped[str] = mapped_column(String(24), default="note")  # ENTRY_TYPES
    body: Mapped[str] = mapped_column(Text)
    price_at_entry: Mapped[float | None] = mapped_column(Float, nullable=True)
    spy_price_at_entry: Mapped[float | None] = mapped_column(Float, nullable=True)  # the last SPY close known then
    analysis_id: Mapped[int | None] = mapped_column(ForeignKey("company_analyses.id"), nullable=True)

    __table_args__ = (Index("ix_thesis_journal_symbol_created", "symbol", "created_at"),)


class MarketAlert(Base):
    """An event found by the alert engine. `event_key` names the event itself, so finding it again adds nothing.
    No foreign key on the symbol: a company analysed on request may not be in `tickers`."""

    __tablename__ = "market_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(10), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    event_key: Mapped[str] = mapped_column(String(180))
    category: Mapped[str] = mapped_column(String(24))  # ALERT_CATEGORIES
    severity: Mapped[str] = mapped_column(String(16))  # ALERT_SEVERITIES
    title: Mapped[str] = mapped_column(String(240))  # in English
    detail_json: Mapped[str | None] = mapped_column(Text, nullable=True)  # {"text", "params"}: the title, translatable
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("event_key", name="uq_market_alerts_event_key"),
        Index("ix_market_alerts_state_created", "dismissed_at", "read_at", "created_at"),
    )
