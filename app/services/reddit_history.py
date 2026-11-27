"""The historical import from the Arctic Shift archive (ING-06): two years of post titles from the configured
subreddits, the tickers extracted with the app's own rules (cashtags, the exclusion and ambiguous-word lists), kept
only as daily aggregates per subreddit and symbol (reddit_history_daily) plus the daily post totals
(subreddit_daily_posts). Daily closing prices for the symbols that were discussed come from yfinance (daily_prices).

The import is resumable: after every few pages it commits the aggregates and remembers, per subreddit, the time it
reached (settings_kv "arctic_import:<subreddit>"); started again with the same range, it continues from there.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.db import kv
from app.db.models import DailyPrice, RedditHistoryDaily, SubredditDailyPosts, Ticker
from app.services.arctic_shift import PAGE_LIMIT, ArcticShift
from app.services.sentiment import analyze_sentiment
from app.services.ticker_extractor import KIND_CASHTAG, KIND_EXCHANGE, KIND_PLAIN, extract_tickers

logger = logging.getLogger(__name__)

COUNTED_KINDS = (KIND_CASHTAG, KIND_EXCHANGE, KIND_PLAIN)  # "shouted" titles (all caps) are too ambiguous
FLUSH_EVERY_PAGES = 20


def _epoch(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp())


def valid_symbols(db: Session) -> set[str]:
    return set(db.execute(select(Ticker.symbol).where(Ticker.is_valid.is_(True))).scalars())


def title_symbols(title: str, valid: set[str]) -> set[str]:
    return {m.symbol for m in extract_tickers(title or "") if m.kind in COUNTED_KINDS and m.symbol in valid}


def _flush(db: Session, subreddit: str, mentions: dict, totals: dict) -> None:
    if mentions:
        rows = [{"date": d, "subreddit": subreddit, "symbol": s, "posts": v[0], "score_sum": v[1], "sentiment_sum": v[2]}
                for (d, s), v in mentions.items()]
        for i in range(0, len(rows), 500):
            stmt = insert(RedditHistoryDaily).values(rows[i:i + 500])
            db.execute(stmt.on_conflict_do_update(
                index_elements=["date", "subreddit", "symbol"],
                set_={"posts": RedditHistoryDaily.posts + stmt.excluded.posts,
                      "score_sum": RedditHistoryDaily.score_sum + stmt.excluded.score_sum,
                      "sentiment_sum": RedditHistoryDaily.sentiment_sum + stmt.excluded.sentiment_sum}))
    if totals:
        stmt = insert(SubredditDailyPosts).values([{"date": d, "subreddit": subreddit, "posts": n} for d, n in totals.items()])
        db.execute(stmt.on_conflict_do_update(index_elements=["date", "subreddit"],
                                              set_={"posts": SubredditDailyPosts.posts + stmt.excluded.posts}))
    mentions.clear()
    totals.clear()


def import_subreddit(db: Session, api: ArcticShift, subreddit: str, start: date, end: date, valid: set[str],
                     progress: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """Imports [start, end] (inclusive) for one subreddit; continues a previous run of the same range."""
    key = f"arctic_import:{subreddit}"
    state = kv.get_json(db, key) or {}
    stop = _epoch(end + timedelta(days=1))
    if state.get("start") == start.isoformat() and state.get("end") == end.isoformat():
        after, posts_done = int(state.get("done_until") or _epoch(start)), int(state.get("posts") or 0)
        if state.get("finished"):
            return {"subreddit": subreddit, "posts": posts_done, "skipped": "already imported"}
    else:
        after, posts_done = _epoch(start), 0
    mentions: dict[tuple[date, str], list] = defaultdict(lambda: [0, 0, 0.0])
    totals: dict[date, int] = defaultdict(int)
    boundary: set[str] = set()  # ids at the last second already counted (the next page may start with them)
    pages = 0
    while after < stop:
        page = api.posts_page(subreddit, after, stop)
        fresh = [p for p in page if p["id"] not in boundary]
        for post in fresh:
            created = int(post["created_utc"])
            day = datetime.fromtimestamp(created, tz=timezone.utc).date()
            totals[day] += 1
            for symbol in title_symbols(str(post.get("title") or ""), valid):
                agg = mentions[(day, symbol)]
                agg[0] += 1
                agg[1] += int(post.get("score") or 0)
                agg[2] += analyze_sentiment(post.get("title") or "").compound
        posts_done += len(fresh)
        pages += 1
        if not page:
            break
        last = int(page[-1]["created_utc"])
        boundary = {p["id"] for p in page if int(p["created_utc"]) == last}
        after = last if fresh else last + 1  # a page of nothing new: step past that second
        finished = len(page) < PAGE_LIMIT
        if pages % FLUSH_EVERY_PAGES == 0 or finished:
            _flush(db, subreddit, mentions, totals)
            kv.set_json(db, key, {"start": start.isoformat(), "end": end.isoformat(), "done_until": after,
                                  "posts": posts_done, "finished": finished})
            db.commit()
            if progress:
                progress({"subreddit": subreddit, "reached": datetime.fromtimestamp(after, tz=timezone.utc).date().isoformat(),
                          "posts": posts_done, "requests": api.requests})
        if finished:
            break
    _flush(db, subreddit, mentions, totals)
    kv.set_json(db, key, {"start": start.isoformat(), "end": end.isoformat(), "done_until": stop,
                          "posts": posts_done, "finished": True})
    db.commit()
    return {"subreddit": subreddit, "posts": posts_done, "requests": api.requests}


def discussed_symbols(db: Session, min_posts: int = 20) -> list[str]:
    """Symbols named in at least `min_posts` archived posts (the backtest universe), most discussed first."""
    rows = db.execute(select(RedditHistoryDaily.symbol, func.sum(RedditHistoryDaily.posts).label("n"))
                      .group_by(RedditHistoryDaily.symbol).having(func.sum(RedditHistoryDaily.posts) >= min_posts)
                      .order_by(func.sum(RedditHistoryDaily.posts).desc())).all()
    return [symbol for symbol, _n in rows]


def _block(frame: Any, symbol: str) -> Any:
    """One symbol's columns of a yfinance download (two column levels, or one for a single symbol)."""
    columns = getattr(frame, "columns", None)
    if columns is not None and getattr(columns, "nlevels", 1) > 1 and symbol in columns.get_level_values(0):
        return frame[symbol]
    return frame


RESCALE_TOLERANCE = 0.005  # >0.5% jump on overlapping adjusted closes signals a split or dividend rescale


def import_prices(db: Session, symbols: list[str], start: date, end: date, batch: int = 40,
                  download: Callable[..., Any] | None = None, *, include_spy: bool = True,
                  _check_rescale: bool = True) -> dict[str, int]:
    """Daily adjusted closes from yfinance (one download per batch of symbols) into daily_prices; SPY included.

    When an incremental update (`start` later than a symbol's stored history) sees an adjusted-close shift larger
    than RESCALE_TOLERANCE on the overlapping days (split or dividend rescale), that symbol's stored history is
    reloaded on the new adjusted basis so returns never cross a split boundary."""
    if download is None:
        import yfinance as yf

        download = yf.download
    wanted = list(dict.fromkeys((["SPY"] if include_spy else []) + list(symbols)))
    stored, missing = 0, 0
    rescaled: dict[str, date] = {}
    for i in range(0, len(wanted), batch):
        chunk = wanted[i:i + batch]
        earliest_by_symbol: dict[str, date] = {}
        existing_closes: dict[str, dict[date, float]] = defaultdict(dict)
        if _check_rescale:
            for sym, first_day in db.execute(
                select(DailyPrice.symbol, func.min(DailyPrice.date))
                .where(DailyPrice.symbol.in_(chunk))
                .group_by(DailyPrice.symbol)
            ).all():
                if first_day is not None:
                    earliest_by_symbol[sym] = first_day
            for sym, day, close in db.execute(
                select(DailyPrice.symbol, DailyPrice.date, DailyPrice.close)
                .where(DailyPrice.symbol.in_(chunk), DailyPrice.date >= start)
            ).all():
                if close:
                    existing_closes[sym][day] = float(close)
        frame = download(" ".join(chunk), start=start.isoformat(), end=(end + timedelta(days=1)).isoformat(),
                         group_by="ticker", auto_adjust=True, progress=False, threads=True)
        for symbol in chunk:
            try:
                series = _block(frame, symbol)["Close"].dropna()
            except (KeyError, TypeError, AttributeError):
                missing += 1
                continue
            if hasattr(series, "columns"):
                series = series.iloc[:, 0]
            rows = [{"symbol": symbol, "date": ts.date(), "close": round(float(v), 4)} for ts, v in series.items()]
            if not rows:
                missing += 1
                continue
            if _check_rescale and symbol in earliest_by_symbol and earliest_by_symbol[symbol] < min(r["date"] for r in rows):
                old_map = existing_closes.get(symbol) or {}
                for row in rows:
                    old = old_map.get(row["date"])
                    if old and abs(row["close"] - old) / abs(old) > RESCALE_TOLERANCE:
                        rescaled[symbol] = earliest_by_symbol[symbol]
                        break
            stmt = insert(DailyPrice).values(rows)
            db.execute(stmt.on_conflict_do_update(index_elements=["symbol", "date"], set_={"close": stmt.excluded.close}))
            stored += len(rows)
        db.commit()
    if _check_rescale and rescaled:
        logger.info("daily_prices_rescaled", extra={"symbols": sorted(rescaled)})
        extra = import_prices(db, sorted(rescaled), min(rescaled.values()), end, batch=batch, download=download,
                              include_spy=False, _check_rescale=False)
        stored += extra["rows"]
    return {"symbols": len(wanted), "rows": stored, "missing": missing, "rescaled": len(rescaled)}
