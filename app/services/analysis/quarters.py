"""Trimestre fiscale: aliniază datele din surse diferite pe aceeași cheie (FY, Q).

yfinance raportează sfârșitul trimestrului normalizat la final de lună (2026-07-31),
SEC dă data exactă (2026-08-02 pentru un an fiscal de 52/53 săptămâni). Ambele
trebuie să ajungă la același „Q3 FY26".
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True, order=True)
class FiscalQuarter:
    fiscal_year: int
    quarter: int

    @property
    def label(self) -> str:
        return f"Q{self.quarter} FY{self.fiscal_year % 100:02d}"

    @property
    def key(self) -> str:
        return f"{self.fiscal_year}Q{self.quarter}"

    def shift(self, quarters: int) -> "FiscalQuarter":
        index = self.fiscal_year * 4 + (self.quarter - 1) + quarters
        return FiscalQuarter(index // 4, index % 4 + 1)

    @classmethod
    def from_key(cls, key: str) -> "FiscalQuarter":
        year, quarter = key.split("Q")
        return cls(int(year), int(quarter))


def _nearest_month_end(day: date) -> date:
    """Sfârșiturile de trimestru de 52/53 săptămâni (ex. 2 aug) → luna anterioară dacă ziua ≤ 7."""
    if day.day <= 7:
        prev = day.replace(day=1) - timedelta(days=1)
        return prev
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def fiscal_quarter(period_end: date, fy_end_month: int) -> FiscalQuarter:
    """Trimestrul fiscal care se încheie la `period_end`, pentru un an fiscal terminat în `fy_end_month`."""
    end = _nearest_month_end(period_end)
    months_after_fy_end = (end.month - fy_end_month - 1) % 12  # 0..11
    quarter = months_after_fy_end // 3 + 1
    fiscal_year = end.year if end.month <= fy_end_month else end.year + 1
    return FiscalQuarter(fiscal_year, quarter)


def quarter_end_date(fq: FiscalQuarter, fy_end_month: int) -> date:
    """Ultima zi a lunii în care se încheie trimestrul fiscal (aproximare pentru afișare)."""
    month = (fy_end_month - 1 + 3 * fq.quarter) % 12 + 1
    year = fq.fiscal_year if month <= fy_end_month else fq.fiscal_year - 1
    return date(year, month, calendar.monthrange(year, month)[1])


def fy_end_month_from_epoch(value: object, default: int = 12) -> int:
    """`lastFiscalYearEnd` din yfinance (epoch) → luna de final de an fiscal."""
    from datetime import datetime, timezone

    if isinstance(value, (int, float)) and value > 0:
        end = _nearest_month_end(datetime.fromtimestamp(value, tz=timezone.utc).date())
        return end.month
    return default
