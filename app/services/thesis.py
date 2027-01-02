"""Investment theses and the decision journal (WP-09): checking and saving what the user writes, and measuring each
journal entry against the price of its day and against SPY. Database only: the prices come from the daily jobs."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.i18n import _
from app.db.models import InvestmentThesis, ThesisJournalEntry, Ticker
from app.db.thesis_models import CLOSED_STATUSES, ENTRY_TYPES, THESIS_STATUSES  # noqa: F401 - re-exported
from app.services.latest_data import PricePoint, latest_analyses, latest_closes, latest_prices
from app.services.reddit_attention import SYMBOL_RE
from app.services.thesis_desk import desk_rows  # noqa: F401 - re-exported: the read side of the desk
from app.services.thesis_rules import RULE_METRICS, load_rules  # noqa: F401 - re-exported
from app.services.thesis_rules import finite_number, rule_id, validate_rule

BENCHMARK = "SPY"
MAX_BENCHMARK_LAG_DAYS = 5  # calendar days: a long weekend
MAX_TEXT = 20_000
MAX_RULES = 30
TEXT_FIELDS = ("thesis_summary", "bull_case", "bear_case", "invalidation_criteria")


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


# ── Validation (ValueError with a message for the page) ──────────────────────

def clean_symbol(symbol: str) -> str:
    cleaned = (symbol or "").strip().upper()
    if not SYMBOL_RE.match(cleaned):
        raise ValueError(_("Invalid symbol"))
    return cleaned


def _price(value: Any) -> float | None:
    message = _("A price must be a positive number (use a point for decimals)")
    number = finite_number(value, message)
    if number is not None and number <= 0:
        raise ValueError(message)
    return number


def _conviction(value: Any) -> int | None:
    message = _("Conviction must be a whole number from 1 to 5")
    number = finite_number(value, message)
    if number is not None and number not in (1, 2, 3, 4, 5):
        raise ValueError(message)
    return int(number) if number is not None else None


def _text(value: Any) -> str | None:
    text = str(value or "").replace("\r\n", "\n").strip()  # a browser sends a line end as two characters
    if len(text) > MAX_TEXT:
        raise ValueError(_("A text can have at most %(max)s characters", max=MAX_TEXT))
    return text or None


def ensure_ticker(db: Session, symbol: str) -> bool:
    """A row that names a symbol references `tickers` (foreign keys are enforced): one the app has never seen gets a
    row marked not valid and never checked (last_seen empty), which the next validation fills in. True when added."""
    if db.get(Ticker, symbol) is not None:
        return False
    db.add(Ticker(symbol=symbol, is_valid=False))
    db.flush()
    return True


# ── The thesis ───────────────────────────────────────────────────────────────

def _thesis_row(db: Session, symbol: str) -> InvestmentThesis:
    row = db.get(InvestmentThesis, symbol)
    if row is None:
        ensure_ticker(db, symbol)
        row = InvestmentThesis(symbol=symbol, status=THESIS_STATUSES[0], updated_at=_now())
        db.add(row)
    return row


def save_thesis(db: Session, symbol: str, *, status: str = THESIS_STATUSES[0], conviction: Any = None,
                target_entry_price: Any = None, target_exit_price: Any = None, **texts: Any) -> InvestmentThesis:
    """Creates or replaces the thesis (its rules stay). Everything is checked before anything is written."""
    symbol = clean_symbol(symbol)
    if status not in THESIS_STATUSES:
        raise ValueError(_("Unknown thesis status"))
    if unknown := set(texts) - set(TEXT_FIELDS):
        raise TypeError(f"unknown thesis fields: {sorted(unknown)}")
    values = {"status": status, "conviction": _conviction(conviction), "target_entry_price": _price(target_entry_price),
              "target_exit_price": _price(target_exit_price), **{name: _text(texts.get(name)) for name in TEXT_FIELDS}}
    row = _thesis_row(db, symbol)
    for name, value in values.items():
        setattr(row, name, value)
    row.updated_at = _now()
    db.flush()
    return row


def delete_thesis(db: Session, symbol: str) -> bool:
    """Removes the thesis and its rules; the journal is history and stays."""
    row = db.get(InvestmentThesis, clean_symbol(symbol))
    if row is None:
        return False
    db.delete(row)
    db.flush()
    return True


def save_rules(db: Session, symbol: str, rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Replaces the rules of the symbol (the thesis is created if there is none). A repeated rule is kept once."""
    symbol = clean_symbol(symbol)
    unique = list({rule_id(rule): rule for rule in map(validate_rule, rules)}.values())
    if len(unique) > MAX_RULES:
        raise ValueError(_("A thesis can have at most %(max)s rules", max=MAX_RULES))
    row = _thesis_row(db, symbol)
    row.custom_rules_json = json.dumps(unique, ensure_ascii=False) if unique else None
    row.updated_at = _now()
    db.flush()
    return unique


# ── The decision journal ─────────────────────────────────────────────────────

def _benchmark(db: Session, price: PricePoint | None) -> PricePoint | None:
    """The last SPY close up to the day the stock's price is from, at most MAX_BENCHMARK_LAG_DAYS calendar days older. It
    can be from an earlier day (a weekend, a holiday, prices not refreshed yet), and then the excess leaves out what SPY
    did in between. None when the price has no date or the close is older than that."""
    if price is None or price.as_of is None:
        return None
    spy = latest_closes(db, [BENCHMARK], price.as_of).get(BENCHMARK)
    if spy is None or spy.as_of is None or abs((price.as_of - spy.as_of).days) > MAX_BENCHMARK_LAG_DAYS:
        return None
    return spy


def add_journal_entry(db: Session, symbol: str, entry_type: str, body: str,
                      price_at_entry: Any = None) -> ThesisJournalEntry:
    """Saves a note with the prices of the moment (the last ones in the database) and the latest analysis. A price
    typed by hand can be from any day, so no SPY price goes with it."""
    symbol = clean_symbol(symbol)
    if entry_type not in ENTRY_TYPES:
        raise ValueError(_("Unknown journal entry type"))
    text = _text(body)
    if text is None:
        raise ValueError(_("Write something in the note"))
    price, known = _price(price_at_entry), None
    typed = price is not None
    ensure_ticker(db, symbol)
    if not typed and (known := latest_prices(db, [symbol]).get(symbol)):
        price = known.value
    spy, analysis = None if typed else _benchmark(db, known), latest_analyses(db, [symbol]).get(symbol)
    entry = ThesisJournalEntry(symbol=symbol, created_at=_now(), entry_type=entry_type, body=text, price_at_entry=price,
                               spy_price_at_entry=spy.value if spy else None,
                               analysis_id=analysis.id if analysis else None)
    db.add(entry)
    db.flush()
    return entry


def delete_journal_entry(db: Session, symbol: str, entry_id: int) -> bool:
    entry = db.get(ThesisJournalEntry, entry_id)
    if entry is None or entry.symbol != clean_symbol(symbol):
        return False
    db.delete(entry)
    db.flush()
    return True


def _since(now: PricePoint | None, then: float | None) -> float | None:
    return (now.value / then - 1) * 100 if now is not None and then else None


def journal_entries(db: Session, symbol: str) -> list[dict[str, Any]]:
    """The notes, newest first, each with `return_pct` since it was written and `excess_pct` over SPY (None when a
    price is missing)."""
    rows = db.execute(select(ThesisJournalEntry).where(ThesisJournalEntry.symbol == symbol)
                      .order_by(ThesisJournalEntry.created_at.desc(), ThesisJournalEntry.id.desc())).scalars().all()
    if not rows:
        return []
    price = latest_prices(db, [symbol]).get(symbol)
    spy = _benchmark(db, price)
    result = []
    for row in rows:
        gain, market = _since(price, row.price_at_entry), _since(spy, row.spy_price_at_entry)
        result.append({"id": row.id, "created_at": row.created_at, "entry_type": row.entry_type, "body": row.body,
                       "price_at_entry": row.price_at_entry, "spy_price_at_entry": row.spy_price_at_entry,
                       "analysis_id": row.analysis_id, "current_price": price.value if price else None,
                       "return_pct": gain, "spy_return_pct": market,
                       "excess_pct": gain - market if gain is not None and market is not None else None})
    return result
