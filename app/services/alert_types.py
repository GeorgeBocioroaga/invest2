"""What the alert engine passes around (WP-09): the facts known about a company and the events found in them."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from app.db.models import EarningsEvent, FundamentalsSnapshot, InvestmentThesis, ScoreSnapshot
from app.db.thesis_models import CLOSED_STATUSES
from app.services.latest_data import PricePoint

STALE_DAYS = 14  # a price, score or estimate table older than this says nothing about today
REPORTED_DAYS = 100  # a margin or a ratio changes with the quarterly report
# what a daily snapshot renews in the verified data (verified_overlay.py); the rest is as old as the analysis
SNAPSHOT_METRICS = ("pe_forward", "ev_ebitda", "eps_rev_30d_pct", "gross_margin_ttm_pct", "operating_margin_ttm_pct",
                    "revenue_growth_yoy_pct", "current_ratio")
MARKET_METRICS = ("price_usd", "pe_forward", "ev_ebitda", "eps_rev_30d_pct", "eps_consensus_0y", "eps_consensus_1y")


@dataclass(frozen=True)
class AlertDraft:
    symbol: str
    event_key: str
    category: str
    severity: str
    text: str  # in English, a key of the translation catalog
    params: dict[str, Any] = field(default_factory=dict)
    url: str | None = None


@dataclass(frozen=True)
class SymbolContext:
    """Everything the database knows about one company on the day of the check."""
    symbol: str
    today: date
    thesis: InvestmentThesis | None = None
    report: dict[str, Any] | None = None  # the newest AI report, and the id of its analysis
    report_id: int | None = None
    verified: dict[str, Any] = field(default_factory=dict)  # with the newer daily numbers (verified_overlay.py)
    analysed_on: date | None = None  # the day of the analysis `verified` comes from
    snapshot: FundamentalsSnapshot | None = None
    price: PricePoint | None = None
    score: ScoreSnapshot | None = None
    earnings: tuple[EarningsEvent, ...] = ()

    @property
    def open_thesis(self) -> InvestmentThesis | None:
        return self.thesis if self.thesis is not None and self.thesis.status not in CLOSED_STATUSES else None

    def is_recent(self, day: date | None) -> bool:
        return day is not None and day >= self.today - timedelta(days=STALE_DAYS)

    def is_current(self, metric: Any) -> bool:
        """Whether the number behind a threshold is new enough for an alert today."""
        source = None
        if metric == "price_usd":
            source = self.price.as_of if self.price else None
        elif metric in SNAPSHOT_METRICS:
            source = self.snapshot.as_of_date if self.snapshot else None
        days = [day for day in (source, self.analysed_on) if day is not None]
        limit = STALE_DAYS if metric in MARKET_METRICS else REPORTED_DAYS
        return bool(days) and max(days) >= self.today - timedelta(days=limit)
