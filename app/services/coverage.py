"""How complete the collected data is (ING-04): per day, the Reddit posts and mentions collected and the score
snapshots taken, the days without any (gaps) and how old the newest data is.

The Reddit trend needs posts every day, and /performance needs a score snapshot every day: a gap in either means
the trend or the backtest rests on less than it seems. Read from the database only (no network).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import RedditAttention, ScoreSnapshot, SocialPost, TickerMention

STALE_HOURS = 48  # newest Reddit post older than this: the ranking rests on old data


def _per_day(db: Session, column, since: date) -> dict[str, int]:
    day = func.date(column)
    rows = db.execute(select(day, func.count()).where(column >= datetime.combine(since, datetime.min.time()))
                      .group_by(day)).all()
    return {str(d): int(n) for d, n in rows if d}


def gaps(days: list[str], counts: dict[str, int]) -> list[dict[str, Any]]:
    """Runs of consecutive days without data: [{"start", "end", "days"}], oldest first."""
    result: list[dict[str, Any]] = []
    for day in days:
        if counts.get(day):
            continue
        if result and result[-1]["next"] == day:
            result[-1].update(end=day, days=result[-1]["days"] + 1)
        else:
            result.append({"start": day, "end": day, "days": 1})
        result[-1]["next"] = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    for run in result:
        run.pop("next", None)
    return result


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def latest_post_age_hours(db: Session, now: datetime | None = None) -> float | None:
    """Hours since the newest Reddit data: the newest post the app read, or the newest ApeWisdom snapshot."""
    newest = [d for d in (_aware(db.scalar(select(func.max(SocialPost.created_utc)))),
                          _aware(db.scalar(select(func.max(RedditAttention.fetched_at))))) if d is not None]
    if not newest:
        return None
    return ((now or datetime.now(tz=timezone.utc)) - max(newest)).total_seconds() / 3600


def daily_coverage(db: Session, days: int = 30, today: date | None = None) -> dict[str, Any]:
    today = today or datetime.now(tz=timezone.utc).date()
    since = today - timedelta(days=days - 1)
    calendar = [(since + timedelta(days=i)).isoformat() for i in range(days)]
    posts = _per_day(db, SocialPost.created_utc, since)
    mentions = _per_day(db, TickerMention.created_utc, since)
    scores = _per_day(db, ScoreSnapshot.as_of_ts, since)
    ape = {d.isoformat(): int(n) for d, n in db.execute(
        select(RedditAttention.date, func.count()).where(RedditAttention.date >= since)
        .group_by(RedditAttention.date)).all()}
    newest_post = _aware(db.scalar(select(func.max(SocialPost.created_utc))))
    newest_score = _aware(db.scalar(select(func.max(ScoreSnapshot.as_of_ts))))
    return {
        "days": [{"date": d, "posts": posts.get(d, 0), "mentions": mentions.get(d, 0), "scores": scores.get(d, 0),
                  "ape": ape.get(d, 0)} for d in calendar],
        "gaps": {"posts": gaps(calendar, posts), "scores": gaps(calendar, scores), "ape": gaps(calendar, ape)},
        "covered": {"posts": sum(1 for d in calendar if posts.get(d)),
                    "scores": sum(1 for d in calendar if scores.get(d)),
                    "ape": sum(1 for d in calendar if ape.get(d))},
        "span": days,
        "newest_post": newest_post,
        "newest_score": newest_score,
        "max_posts": max(posts.values(), default=0),
    }
