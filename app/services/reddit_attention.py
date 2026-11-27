"""Reddit attention from ApeWisdom (decision D2): the daily snapshots, which tickers are kept, and the statistics the
scoring uses.

- Ingestion (job "apewisdom", every 30 minutes): the top tickers by mentions in the past 24 hours; one row per day and
  symbol in reddit_attention, overwritten by each newer snapshot of the same day. ApeWisdom counts any upper-case word
  that is a listed symbol (IT, NOW, ALL, YOU, DTE…), so the app applies its own extraction rules: a word in the
  exclusion lists is dropped, an ambiguous word (also a common English word) is kept only for watchlist symbols.
  Symbols the app has never seen are validated with yfinance, a few per run.
- Statistics (attention_signal): the latest 24-hour count, the change against the day before, upvotes, rank, the
  daily counts of the last 7 days and the average of the 30 days before them (only the days with a snapshot: a day
  with the app stopped is not a day with zero mentions).
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import RedditAttention, Ticker, WatchlistItem
from app.services.apewisdom import fetch_mentions
from app.services.ticker_extractor import AMBIGUOUS_WORDS, CASHTAG_EXCLUSIONS, EXCLUSIONS

logger = logging.getLogger(__name__)

SYMBOL_RE = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")
# Without the text, a 1–2 letter symbol is mostly something else on Reddit (ET = Eastern Time, ES = S&P futures,
# MA = moving average, MS = Microsoft…): only these, almost always the stock, are kept (plus the watchlist)
SHORT_STOCKS = {"MU", "KO", "BB", "GE", "GM", "HD", "PG", "VZ", "WM", "BA", "NU", "UL", "BP"}
# Longer symbols ApeWisdom counts that are mostly not the stock
APEWISDOM_EXCLUSIONS = {"MAGA", "AAA", "SMC", "USA", "IPO", "CEO", "CIA", "DEI", "SMB", "AIR"}
FRESH_DAYS = 2  # a snapshot older than this no longer describes today's attention
BASELINE_DAYS = 30
BASELINE_MIN_MENTIONS = 5


def keep_symbol(symbol: str, watchlist: set[str]) -> bool:
    """Whether an ApeWisdom ticker is a stock the app should count (see the module docstring)."""
    if not SYMBOL_RE.match(symbol):
        return False
    if symbol in watchlist:
        return True
    if len(symbol.split(".")[0]) <= 2 and symbol not in SHORT_STOCKS:
        return False
    return not ({symbol} & (EXCLUSIONS | CASHTAG_EXCLUSIONS | AMBIGUOUS_WORDS | APEWISDOM_EXCLUSIONS))


def store_snapshot(db: Session, rows: list[dict[str, Any]], fetched_at: datetime,
                   watchlist: set[str]) -> dict[str, Any]:
    """Upserts today's row of every kept ticker. Returns {"stored", "skipped", "symbols"}."""
    day = fetched_at.date()
    existing = {r.symbol: r for r in db.execute(select(RedditAttention).where(RedditAttention.date == day)).scalars()}
    stored, skipped, symbols = 0, [], []
    for row in rows:
        symbol = row["ticker"]
        if not keep_symbol(symbol, watchlist):
            skipped.append(symbol)
            continue
        record = existing.get(symbol)
        if record is None:
            record = RedditAttention(date=day, symbol=symbol)
            db.add(record)
            existing[symbol] = record
        record.source = "apewisdom"
        record.name = (row.get("name") or "")[:200] or None
        record.rank = row.get("rank")
        record.mentions = int(row.get("mentions") or 0)
        record.upvotes = row.get("upvotes")
        record.mentions_24h_ago = row.get("mentions_24h_ago")
        record.rank_24h_ago = row.get("rank_24h_ago")
        record.fetched_at = fetched_at
        stored += 1
        symbols.append(symbol)
    return {"stored": stored, "skipped": skipped, "symbols": symbols}


def validate_new(db: Session, symbols: list[str], limit: int,
                 verify: Callable[[Session, str], Any] | None = None) -> int:
    """Validates (yfinance) up to `limit` symbols the app has never seen, most mentioned first."""
    if limit <= 0:
        return 0
    if verify is None:
        from app.services.ticker_validator import verify_ticker as verify
    # checked at least once (a watchlist entry may have created a row that was never validated: last_seen empty)
    known = set(db.execute(select(Ticker.symbol).where(Ticker.symbol.in_(symbols), Ticker.last_seen.is_not(None)))
                .scalars()) if symbols else set()
    checked = 0
    for symbol in symbols:
        if symbol in known:
            continue
        if checked >= limit:
            break
        try:
            verify(db, symbol)
        except Exception as exc:  # one symbol must not stop the snapshot
            logger.info("apewisdom_validate_failed", extra={"symbol": symbol, "error": str(exc)[:200]})
        checked += 1
    return checked


def ingest_apewisdom(db: Session, settings: Settings, fetch: Callable[..., list[dict[str, Any]]] = fetch_mentions,
                     now: datetime | None = None) -> dict[str, Any]:
    """The job: fetch, filter, store, validate the new symbols. Returns stats for /admin/status."""
    if not settings.APEWISDOM_ENABLED:
        return {"status": "disabled"}
    now = now or datetime.now(tz=timezone.utc)
    rows = fetch(settings.APEWISDOM_FILTER, settings.APEWISDOM_PAGES)
    watchlist = set(db.execute(select(WatchlistItem.symbol).where(WatchlistItem.active.is_(True))).scalars())
    stats = store_snapshot(db, rows, now, watchlist)
    db.commit()
    validated = validate_new(db, stats["symbols"], settings.APEWISDOM_VALIDATE_PER_RUN)
    db.commit()
    return {"fetched": len(rows), "stored": stats["stored"], "skipped": len(stats["skipped"]),
            "skipped_examples": stats["skipped"][:15], "validated": validated}


def attention_signal(db: Session, symbol: str, today: date | None = None) -> dict[str, Any] | None:
    """The ticker's ApeWisdom statistics, or None without a snapshot in the last FRESH_DAYS days."""
    today = today or datetime.now(tz=timezone.utc).date()
    start = today - timedelta(days=6 + BASELINE_DAYS)  # the 7 recent days (today included) + the 30 before
    rows = db.execute(select(RedditAttention).where(RedditAttention.symbol == symbol, RedditAttention.date >= start,
                                                    RedditAttention.date <= today)
                      .order_by(RedditAttention.date)).scalars().all()
    if not rows or rows[-1].date < today - timedelta(days=FRESH_DAYS):
        return None
    latest = rows[-1]
    recent = [r for r in rows if r.date > today - timedelta(days=7)]
    previous = [r.mentions for r in recent if r.date < latest.date]  # the days before the latest snapshot
    baseline = [r.mentions for r in rows if r.date <= today - timedelta(days=7)]
    recent_avg = sum(r.mentions for r in recent) / len(recent)
    daily_avg_prev = (sum(previous) / len(previous)) if previous else latest.mentions_24h_ago
    change = None
    if latest.mentions_24h_ago:
        change = round((latest.mentions / latest.mentions_24h_ago - 1) * 100, 1)
    vs_30d = baseline_daily = None
    if baseline and sum(baseline) >= BASELINE_MIN_MENTIONS:
        baseline_daily = sum(baseline) / len(baseline)
        vs_30d = round(recent_avg / baseline_daily, 2) if baseline_daily else None
    return {
        "as_of": latest.date.isoformat(),
        "fetched_at": latest.fetched_at.isoformat() if latest.fetched_at else None,
        "mentions_24h": latest.mentions,
        "mentions_24h_ago": latest.mentions_24h_ago,
        "change_24h_pct": change,
        "upvotes": latest.upvotes,
        "rank": latest.rank,
        "rank_24h_ago": latest.rank_24h_ago,
        "days": len(recent),
        "history": previous[-7:],
        "mentions_7d_est": round(recent_avg * 7),
        "daily_avg_prev": round(daily_avg_prev, 2) if daily_avg_prev is not None else None,
        "mentions_vs_30d": vs_30d,
        "baseline_daily_30d": round(baseline_daily, 2) if baseline_daily is not None else None,
        "baseline_days": len(baseline),
    }


def recent_symbols(db: Session, top_rank: int, today: date | None = None) -> list[str]:
    """Symbols ranked within `top_rank` in a snapshot of the last FRESH_DAYS days (candidates for the ranking)."""
    today = today or datetime.now(tz=timezone.utc).date()
    return list(db.execute(select(RedditAttention.symbol).distinct()
                           .where(RedditAttention.date >= today - timedelta(days=FRESH_DAYS),
                                  RedditAttention.rank <= top_rank)).scalars())
