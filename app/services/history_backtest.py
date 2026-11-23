"""Does Reddit attention predict returns? The historical backtest on the Arctic Shift archive (ING-06, SCR-06).

The live backtest has a few capture days; the archive gives two years. Each week (the last trading day), for every
symbol named in at least MIN_MENTIONS archived post titles over the previous 7 days:
- attention  = log(1 + mentions in the last 7 days)
- abnormal   = (mentions in the last 7 days + 1) / (the weekly average of the 4 weeks before + 1)
- tone       = the mean VADER tone of those titles
and the excess return over SPY in the next 5 and 20 trading days, plus the return of the 20 trading days before
(attention follows price moves, so the evaluation controls for it). Per week: the Spearman correlation (IC) of each
measure with the forward excess return, then the mean, the t-statistic on weeks far enough apart that the return
windows do not overlap, the share of weeks with a positive IC, and the median spread between the most and the least
discussed fifth. The "hype" test: weeks with a spike (abnormal ≥ 3 on at least 10 mentions) against all the others.

Limits, shown with the result: titles only (no comments), the universe is the symbols the app knows today (so it
leans to stocks that are still around and discussed), prices adjusted, no costs. Heavy: computed by the CLI after the
import and cached in settings_kv "history_backtest"; the page only reads the cache.
"""

from __future__ import annotations

import bisect
import math
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import kv
from app.db.models import DailyPrice, RedditHistoryDaily, SubredditDailyPosts
from app.services.backtest import spearman
from app.services.evaluation import MIN_INDEPENDENT, _partial, _summary, _verdict
from app.services.ticker_extractor import INDEX_ETFS

CACHE_KEY = "history_backtest"
HORIZONS = (5, 20)          # trading days
MIN_MENTIONS = 3            # mentions in 7 days to be in a week's universe
MIN_SYMBOLS = 10            # symbols needed in a week for its IC to count
SPIKE_RATIO, SPIKE_MIN = 3.0, 10
FEATURES = ("attention", "abnormal", "tone")


def _series(db: Session) -> tuple[dict[str, dict[date, list]], dict[str, tuple[list[date], list[float]]]]:
    mentions: dict[str, dict[date, list]] = defaultdict(dict)
    for symbol, day, posts, tone in db.execute(
            select(RedditHistoryDaily.symbol, RedditHistoryDaily.date, func.sum(RedditHistoryDaily.posts),
                   func.sum(RedditHistoryDaily.sentiment_sum))
            .group_by(RedditHistoryDaily.symbol, RedditHistoryDaily.date)).all():
        mentions[symbol][day] = [int(posts or 0), float(tone or 0.0)]
    prices: dict[str, tuple[list[date], list[float]]] = {}
    rows: dict[str, list] = defaultdict(list)
    for symbol, day, close in db.execute(select(DailyPrice.symbol, DailyPrice.date, DailyPrice.close)
                                         .order_by(DailyPrice.symbol, DailyPrice.date)).all():
        rows[symbol].append((day, close))
    for symbol, pairs in rows.items():
        prices[symbol] = ([d for d, _c in pairs], [c for _d, c in pairs])
    return mentions, prices


def _window(daily: dict[date, list], end: date, days: int) -> tuple[int, float]:
    posts = tone = 0
    for i in range(days):
        row = daily.get(end - timedelta(days=i))
        if row:
            posts += row[0]
            tone += row[1]
    return posts, tone


def _return(dates: list[date], closes: list[float], day: date, offset: int) -> tuple[float | None, date | None]:
    """The return from the last close on or before `day` to the close `offset` trading days later (negative =
    before)."""
    i = bisect.bisect_right(dates, day) - 1
    j = i + offset
    if i < 0 or j < 0 or j >= len(dates):
        return None, None
    a, b = (closes[i], closes[j]) if offset > 0 else (closes[j], closes[i])
    return (b / a - 1) * 100 if a else None, dates[j]


def compute(db: Session) -> dict[str, Any]:
    mentions, prices = _series(db)
    spy = prices.get("SPY")
    if not mentions or not spy:
        return {"available": False}
    spy_dates, _ = spy
    first = min(min(d) for d in mentions.values()) + timedelta(days=35)
    last = max(max(d) for d in mentions.values())
    # the last trading day of each week (from SPY's calendar)
    weeks: dict[tuple[int, int], date] = {}
    for d in spy_dates:
        if first <= d <= last:
            weeks[d.isocalendar()[:2]] = d
    week_days = sorted(weeks.values())
    ics: dict[tuple[str, int], list[tuple[date, float]]] = defaultdict(list)
    partial_ics: dict[tuple[str, int], list[tuple[date, float]]] = defaultdict(list)
    spreads: dict[int, list[tuple[date, float]]] = defaultdict(list)
    spike_returns: dict[int, list[float]] = defaultdict(list)
    other_returns: dict[int, list[float]] = defaultdict(list)
    observations = 0
    for day in week_days:
        rows = []
        for symbol, daily in mentions.items():
            if symbol in INDEX_ETFS or symbol not in prices:
                continue
            m7, tone7 = _window(daily, day, 7)
            if m7 < MIN_MENTIONS:
                continue
            before, _tone = _window(daily, day - timedelta(days=7), 28)
            dates, closes = prices[symbol]
            prior, _d = _return(dates, closes, day, -20)
            forward = {}
            for h in HORIZONS:
                ret, end_day = _return(dates, closes, day, h)
                spy_ret = None
                if end_day is not None:
                    spy_ret, _e = _return(spy[0], spy[1], day, h)
                forward[h] = ret - spy_ret if ret is not None and spy_ret is not None else None
            rows.append({"attention": math.log1p(m7), "abnormal": (m7 + 1) / (before / 4 + 1), "tone": tone7 / m7,
                         "m7": m7, "prior": prior, **{f"r{h}": forward[h] for h in HORIZONS}})
        observations += len(rows)
        for h in HORIZONS:
            usable = [r for r in rows if r[f"r{h}"] is not None]
            if len(usable) < MIN_SYMBOLS:
                continue
            returns = [r[f"r{h}"] for r in usable]
            for feature in FEATURES:
                xs = [r[feature] for r in usable]
                ic = spearman(xs, returns)
                if ic is None:
                    continue
                ics[(feature, h)].append((day, ic))
                with_prior = [r for r in usable if r["prior"] is not None]
                if len(with_prior) >= MIN_SYMBOLS:
                    x, y, z = ([r[feature] for r in with_prior], [r[f"r{h}"] for r in with_prior],
                               [r["prior"] for r in with_prior])
                    controlled = _partial(spearman(x, y), spearman(x, z), spearman(y, z))
                    if controlled is not None:
                        partial_ics[(feature, h)].append((day, controlled))
            ordered = sorted(usable, key=lambda r: r["attention"])
            fifth = max(1, len(ordered) // 5)
            spreads[h].append((day, statistics.median(r[f"r{h}"] for r in ordered[-fifth:])
                               - statistics.median(r[f"r{h}"] for r in ordered[:fifth])))
            for r in usable:
                spiking = r["abnormal"] >= SPIKE_RATIO and r["m7"] >= SPIKE_MIN
                (spike_returns if spiking else other_returns)[h].append(r[f"r{h}"])

    def independent(pairs: list[tuple[date, float]], h: int) -> list[float]:
        chosen, last_day = [], None
        for day, value in pairs:  # weeks far enough apart (h trading days ≈ h * 7 / 5 calendar days)
            if last_day is None or (day - last_day).days >= math.ceil(h * 7 / 5):
                chosen.append(value)
                last_day = day
        return chosen

    results = []
    for feature in FEATURES:
        for h in HORIZONS:
            pairs = ics.get((feature, h), [])
            indep = _summary(independent(pairs, h))
            results.append({"feature": feature, "horizon": h, "all": _summary([v for _d, v in pairs]),
                            "independent": indep, "partial": _summary([v for _d, v in partial_ics.get((feature, h), [])]),
                            "verdict": _verdict(indep)})
    spread = {h: _summary([v for _d, v in spreads.get(h, [])]) for h in HORIZONS}
    hype = {h: {"spikes": len(spike_returns[h]),
                "spike_mean": round(statistics.mean(spike_returns[h]), 2) if spike_returns[h] else None,
                "spike_median": round(statistics.median(spike_returns[h]), 2) if spike_returns[h] else None,
                "other_mean": round(statistics.mean(other_returns[h]), 2) if other_returns[h] else None,
                "other_median": round(statistics.median(other_returns[h]), 2) if other_returns[h] else None}
            for h in HORIZONS}
    subreddits = db.execute(select(SubredditDailyPosts.subreddit, func.sum(SubredditDailyPosts.posts))
                            .group_by(SubredditDailyPosts.subreddit)).all()
    return {
        "available": True,
        "generated_at": datetime.now(tz=timezone.utc).isoformat(timespec="minutes"),
        "start": week_days[0].isoformat() if week_days else None,
        "end": week_days[-1].isoformat() if week_days else None,
        "weeks": len(week_days),
        "observations": observations,
        "symbols": sum(1 for s in mentions if s in prices and s not in INDEX_ETFS),
        "subreddits": {name: int(n or 0) for name, n in subreddits},
        "posts": sum(int(n or 0) for _name, n in subreddits),
        "results": results,
        "spread": spread,
        "hype": hype,
        "min_independent": MIN_INDEPENDENT,
    }


def run_and_store(db: Session) -> dict[str, Any]:
    result = compute(db)
    kv.set_json(db, CACHE_KEY, result)
    db.commit()
    if not result.get("available"):
        return {"summary": "no data (run the import and the prices first)"}
    attention20 = next(r for r in result["results"] if r["feature"] == "attention" and r["horizon"] == 20)
    return {"summary": f"{result['weeks']} weeks, {result['observations']} observations, attention IC (20 d) "
                       f"{attention20['all']['mean']} (t {attention20['independent']['t']}, {attention20['verdict']})"}


def cached(db: Session) -> dict[str, Any] | None:
    return kv.get_json(db, CACHE_KEY)
