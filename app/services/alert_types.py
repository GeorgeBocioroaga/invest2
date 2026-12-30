"""What the alert engine passes around (WP-09): the facts known about a company and the events found in them."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from app.db.models import EarningsEvent, FundamentalsSnapshot, InvestmentThesis, ScoreSnapshot
from app.db.thesis_models import CLOSED_STATUSES
from app.services.analysis import watch
from app.services.latest_data import PricePoint
from app.services.verified_overlay import OverlayDict

STALE_DAYS = 14  # a price, score, estimate table or sum over the last days older than this says nothing about today
REPORTED_DAYS = 100  # a margin or a ratio changes with the quarterly report
MARKET_METRICS = ("price_usd", "pe_forward", "ev_ebitda", "eps_rev_30d_pct", "eps_consensus_0y", "eps_consensus_1y",
                  "insider_discretionary_sell_90d_usd")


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

    def is_current(self, metric: str | None, period: str | None = None) -> bool:
        """Whether the number behind a threshold is new enough for an alert today. `period`: the fiscal year of an EPS
        revision (None or "latest": the first one of the table, which watch.metric_value reads)."""
        day = self._day_of(metric, period)
        limit = STALE_DAYS if metric in MARKET_METRICS else REPORTED_DAYS
        return day is not None and day >= self.today - timedelta(days=limit)

    def _day_of(self, metric: str | None, period: str | None) -> date | None:
        """The day of that number: never the day of a snapshot that did not bring it."""
        if not isinstance(self.verified, OverlayDict):  # nothing says what was renewed: only a dated price can be newer
            price_day = self.price.as_of if self.price and metric == "price_usd" else None
            if price_day and (self.analysed_on is None or price_day >= self.analysed_on):
                return price_day
            return self.analysed_on if watch.metric_value(metric, self.verified)[0] is not None else None
        if metric == "eps_rev_30d_pct":
            if period in (None, "latest"):
                period = next(iter(watch.fiscal_years(self.verified.get("eps_estimate_revisions") or {})), None)
            return self.verified.period_dates.get(period, self.analysed_on)
        return self.verified.metric_dates.get(metric, self.analysed_on)
