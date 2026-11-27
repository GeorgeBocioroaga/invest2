"""Procesare: text Reddit → mențiuni de tickere (cu sentiment) → agregate zilnice."""

from __future__ import annotations

import html
import re
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import SocialComment, SocialPost, Ticker, TickerDailyAgg, TickerMention
from app.services.reddit_rss import html_to_text
from app.services.sentiment import backend_name, score_batch
from app.services.ticker_extractor import (
    KIND_PLAIN,
    KIND_SHOUT,
    POPULAR_ETFS,
    TickerMatch,
    extract_tickers,
)
from app.services.ticker_validator import verify_ticker

# SQLite are limită de ~999 parametri per query → chunk-uim listele IN(...)
_SQL_IN_CHUNK = 800
PROCESS_LOOKBACK = timedelta(days=7)
# Simbolurile din 2 litere fără $ sunt acceptate doar pentru companii mari
TWO_LETTER_PLAIN_MIN_MARKET_CAP = 10_000_000_000
IGNORED_AUTHORS = {"[deleted]", "AutoModerator"}


def _chunks(ids: Iterable[str], size: int = _SQL_IN_CHUNK):
    items = [i for i in ids if i]
    for i in range(0, len(items), size):
        yield items[i:i + size]


def post_quality(post: SocialPost) -> float | None:
    """Autoritatea postării 0..1 din upvotes + comentarii; None dacă sursa nu le dă (RSS)."""
    if post.score is None and post.num_comments is None:
        return None
    base = 0.4 + min((post.score or 0) / 1000.0, 0.4) + min((post.num_comments or 0) / 500.0, 0.2)
    return max(0.0, min(1.0, base))


def comment_quality(comment: SocialComment) -> float | None:
    if comment.score is None:
        return None
    return max(0.0, min(1.0, 0.3 + min(comment.score / 100.0, 0.7)))


class _SymbolGate:
    """Decide dacă un simbol extras e acceptat, cu cache pe durata unei rulări."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._verified: dict[str, bool] = {}
        self._known: dict[str, bool] = {}
        self._undecided: set[str] = set()

    def undecided(self, symbol: str) -> bool:
        """The lookup failed (network) rather than said "not a ticker": the text is read again on the next run."""
        return symbol in self._undecided

    def _known_good(self, symbol: str) -> bool:
        if symbol not in self._known:
            ticker = self.db.get(Ticker, symbol)
            self._known[symbol] = bool(ticker and ticker.is_valid and ticker.company_name)
        return self._known[symbol]

    def _plain_plausible(self, symbol: str) -> bool:
        """Potrivirile fără $ trebuie să fie plauzibile, nu doar valide pe bursă."""
        ticker = self.db.get(Ticker, symbol)
        if ticker is None:
            return False
        if ticker.market_cap is None:  # ETF / fond: doar cele populare
            return symbol in POPULAR_ETFS
        if len(symbol) == 2:
            return ticker.market_cap >= TWO_LETTER_PLAIN_MIN_MARKET_CAP
        return True

    def accept(self, match: TickerMatch) -> bool:
        if match.kind == KIND_SHOUT:
            # Majuscule în fraze „strigate": doar tickere deja confirmate, fără rețea
            return self._known_good(match.symbol) and self._plain_plausible(match.symbol)
        if match.symbol not in self._verified:
            valid, meta = verify_ticker(self.db, match.symbol)
            self._verified[match.symbol] = valid
            reason = str(meta.get("reason") or "")
            if not valid and (reason.startswith("error:") or (meta.get("cached_failure") and not reason)):
                self._undecided.add(match.symbol)
            if not meta.get("cached"):
                self.db.commit()  # nu ținem lock-ul de scriere SQLite peste apeluri de rețea
            if valid:
                self._known[match.symbol] = True
        if not self._verified[match.symbol]:
            return False
        return match.kind != KIND_PLAIN or self._plain_plausible(match.symbol)


def _existing_mention_keys(db: Session, source_type: str, ids: set[str]) -> set[tuple[str, str]]:
    """(id sursă, simbol) deja procesate — postările după post_source_id, comentariile după comment_source_id."""
    column = TickerMention.post_source_id if source_type == "post" else TickerMention.comment_source_id
    keys: set[tuple[str, str]] = set()
    for chunk in _chunks(ids):
        rows = db.execute(
            select(column, TickerMention.symbol)
            .where(column.in_(chunk), TickerMention.source_type == source_type)
        ).all()
        keys.update((source_id, symbol) for source_id, symbol in rows)
    return keys


def process_posts(db: Session, settings: Settings, reprocess: bool = False) -> dict:
    """Extracts tickers + sentiment from the posts and comments of the last 7 days not read yet (processed_at empty;
    every one in the window with reprocess=True), WP-03 (F-12):
    - a text is marked read (processed_at) when every symbol in it was decided, also with no ticker at all; one
      whose lookup failed on the network stays unread and is read again on the next run;
    - the sentiment of all the run's new mentions is scored in one batch (sentiment.score_batch);
    - the marks are written with the mentions, in the final commit (the validation commits along the way)."""
    now = datetime.now(tz=timezone.utc)
    since = now - PROCESS_LOOKBACK
    post_query = select(SocialPost).where(SocialPost.created_utc >= since)
    comment_query = select(SocialComment).where(SocialComment.created_utc >= since)
    if not reprocess:
        post_query = post_query.where(SocialPost.processed_at.is_(None))
        comment_query = comment_query.where(SocialComment.processed_at.is_(None))
    posts = db.execute(post_query).scalars().all()
    comments = db.execute(comment_query).scalars().all()

    gate = _SymbolGate(db)
    exclusions = settings.ticker_exclusions_set
    seen_post = _existing_mention_keys(db, "post", {p.source_id for p in posts})
    seen_comment = _existing_mention_keys(db, "comment", {c.source_id for c in comments})
    pending: list[tuple[dict, str, str, int]] = []  # (mention fields, text, symbol, accepted symbols in the text)
    done: list[SocialPost | SocialComment] = []

    for post in posts:
        text = f"{post.title}\n{post.body or ''}".strip()
        matches = [m for m in extract_tickers(text, exclusions) if (post.source_id, m.symbol) not in seen_post]
        accepted = [m for m in matches if gate.accept(m)]
        quality = post_quality(post)
        for match in accepted:
            pending.append(({"symbol": match.symbol, "post_source_id": post.source_id, "comment_source_id": None,
                             "created_utc": post.created_utc, "source": post.source, "subreddit": post.subreddit,
                             "quality_score": quality, "source_type": "post"}, text, match.symbol, len(accepted)))
            seen_post.add((post.source_id, match.symbol))
        if not any(gate.undecided(m.symbol) for m in matches):
            done.append(post)

    # Subreddit-ul și sursa vin de la postarea părinte
    parent: dict[str, tuple[str | None, str]] = {}
    for chunk in _chunks({c.post_source_id for c in comments}):
        rows = db.execute(
            select(SocialPost.source_id, SocialPost.subreddit, SocialPost.source).where(SocialPost.source_id.in_(chunk))
        ).all()
        parent.update({sid: (sub, src) for sid, sub, src in rows})

    for comment in comments:
        matches = [m for m in extract_tickers(comment.body, exclusions)
                   if (comment.source_id, m.symbol) not in seen_comment] if comment.body else []
        accepted = [m for m in matches if gate.accept(m)]
        subreddit, source = parent.get(comment.post_source_id, (None, "reddit"))
        quality = comment_quality(comment)
        for match in accepted:
            pending.append(({"symbol": match.symbol, "post_source_id": comment.post_source_id,
                             "comment_source_id": comment.source_id, "created_utc": comment.created_utc,
                             "source": source, "subreddit": subreddit, "quality_score": quality,
                             "source_type": "comment"}, comment.body, match.symbol, len(accepted)))
            seen_comment.add((comment.source_id, match.symbol))
        if not any(gate.undecided(m.symbol) for m in matches):
            done.append(comment)

    scores = score_batch([(text, symbol, n) for _fields, text, symbol, n in pending])
    for (fields, _text, _symbol, _n), sentiment in zip(pending, scores):
        db.add(TickerMention(**fields, sentiment_compound=sentiment.compound))
    for row in done:
        row.processed_at = now
    db.commit()
    return {"posts_processed": len(posts), "comments_processed": len(comments), "mentions_added": len(pending),
            "left_for_next_run": len(posts) + len(comments) - len(done), "sentiment": backend_name()}


# Postările salvate înainte de 2026-11-12 au corpul în HTML brut din RSS (<div class="md">, „submitted by")
_RAW_HTML_RE = re.compile(r"<(?:div|p|br|table|a)\b|<!-- SC_OFF -->|&#32;", re.IGNORECASE)


def _plain(text: str | None) -> str:
    if text and _RAW_HTML_RE.search(text):
        return html_to_text(text)
    return text or ""


def rescore_sentiment(db: Session, days: int | None = None) -> dict:
    """Recalculează sentimentul mențiunilor existente cu metoda curentă (SENTIMENT_MODEL).

    Textul vechi cu HTML brut se curăță doar pentru calcul; postările din DB rămân neschimbate.
    Agregatele zilnice se refac pentru ultimele 7 zile (ca la procesarea obișnuită).
    """
    started = time.monotonic()
    query = select(TickerMention)
    if days:
        query = query.where(TickerMention.created_utc >= datetime.now(tz=timezone.utc) - timedelta(days=days))
    mentions = db.execute(query).scalars().all()

    posts: dict[str, SocialPost] = {}
    for chunk in _chunks({m.post_source_id for m in mentions}):
        posts.update({p.source_id: p for p in db.execute(
            select(SocialPost).where(SocialPost.source_id.in_(chunk))).scalars()})
    comments: dict[str, SocialComment] = {}
    for chunk in _chunks({m.comment_source_id for m in mentions if m.comment_source_id}):
        comments.update({c.source_id: c for c in db.execute(
            select(SocialComment).where(SocialComment.source_id.in_(chunk))).scalars()})

    def source_key(m: TickerMention) -> tuple[str, str]:
        return (m.source_type, m.comment_source_id or m.post_source_id)

    # câte tickere au fost acceptate în același text — decide dacă sentimentul se ia doar din frazele tickerului
    symbols_per_text = Counter(source_key(m) for m in mentions)
    texts: dict[tuple[str, str], str | None] = {}
    scored: list[tuple[TickerMention, str, int]] = []
    skipped = 0
    for m in mentions:
        key = source_key(m)
        if key not in texts:
            if m.source_type == "comment":
                comment = comments.get(m.comment_source_id or "")
                texts[key] = _plain(comment.body) if comment else None
            else:
                post = posts.get(m.post_source_id)
                texts[key] = f"{html.unescape(post.title)}\n{_plain(post.body)}".strip() if post else None
        if not texts[key]:
            skipped += 1
            continue
        scored.append((m, texts[key], symbols_per_text[key]))
    changed = 0
    results = score_batch([(text, m.symbol, n) for m, text, n in scored])  # one model pass for all (WP-03)
    for (m, _text, _n), result in zip(scored, results):
        if m.sentiment_compound is None or abs(result.compound - m.sentiment_compound) > 1e-4:
            changed += 1
        m.sentiment_compound = result.compound
    db.commit()
    return {"mentions": len(mentions), "changed": changed, "skipped_no_text": skipped,
            "sentiment": backend_name(), "seconds": round(time.monotonic() - started, 1),
            "aggregations": compute_daily_aggs(db)}


def _load_author_maps(db: Session, post_ids: set[str], comment_ids: set[str]) -> tuple[dict, dict]:
    post_author: dict[str, str | None] = {}
    for chunk in _chunks(post_ids):
        rows = db.execute(select(SocialPost.source_id, SocialPost.author).where(SocialPost.source_id.in_(chunk))).all()
        post_author.update(dict(rows))
    comment_author: dict[str, str | None] = {}
    for chunk in _chunks(comment_ids):
        rows = db.execute(select(SocialComment.source_id, SocialComment.author).where(SocialComment.source_id.in_(chunk))).all()
        comment_author.update(dict(rows))
    return post_author, comment_author


def linear_slope(values: list[float]) -> float | None:
    n = len(values)
    if n < 2:
        return None
    x_mean = (n - 1) / 2
    y_mean = sum(values) / n
    den = sum((i - x_mean) ** 2 for i in range(n))
    return sum((i - x_mean) * (values[i] - y_mean) for i in range(n)) / den if den else None


def compute_daily_aggs(db: Session) -> dict:
    """Agregă mențiunile pe (simbol, zi) și calculează trend_24h / trend_7d."""
    now = datetime.now(tz=timezone.utc)
    mentions = db.execute(
        select(TickerMention).where(TickerMention.created_utc >= now - timedelta(days=7))
    ).scalars().all()

    by_symbol_date: dict[tuple[str, date], list[TickerMention]] = defaultdict(list)
    for m in mentions:
        if m.created_utc:
            by_symbol_date[(m.symbol, m.created_utc.date())].append(m)

    post_author, comment_author = _load_author_maps(
        db,
        {m.post_source_id for m in mentions if m.post_source_id},
        {m.comment_source_id for m in mentions if m.comment_source_id},
    )

    # the rows of the window in one query, not one db.get per (symbol, day) (WP-03, F-12)
    first_day = (now - timedelta(days=7)).date()
    existing = {(a.symbol, a.date): a for a in db.execute(
        select(TickerDailyAgg).where(TickerDailyAgg.date >= first_day)).scalars()}
    updated = 0
    for (symbol, day), items in by_symbol_date.items():
        authors = set()
        for m in items:
            author = comment_author.get(m.comment_source_id) if m.comment_source_id else post_author.get(m.post_source_id)
            if author and author not in IGNORED_AUTHORS:
                authors.add(author)

        sentiments = [m.sentiment_compound for m in items if m.sentiment_compound is not None]
        avg_sentiment = sum(sentiments) / len(sentiments) if sentiments else None
        qualities = [m.quality_score for m in items if m.quality_score is not None]
        avg_quality = sum(qualities) / len(qualities) if qualities else None
        wt_pairs = [(m.sentiment_compound, m.quality_score) for m in items
                    if m.sentiment_compound is not None and m.quality_score is not None]
        wt_sum = sum(q for _, q in wt_pairs)
        wt_sentiment = (sum(s * q for s, q in wt_pairs) / wt_sum) if wt_sum > 0 else avg_sentiment

        agg = existing.get((symbol, day))
        if agg is None:
            agg = TickerDailyAgg(symbol=symbol, date=day)
            db.add(agg)
            existing[(symbol, day)] = agg
        agg.mentions_count = len(items)
        agg.unique_posts_count = len({m.post_source_id for m in items if m.post_source_id})
        agg.unique_authors_count = len(authors) if authors else None
        agg.avg_sentiment = avg_sentiment
        agg.wt_sentiment = wt_sentiment
        agg.avg_quality = avg_quality
        updated += 1
    db.flush()

    # Trenduri pe ultimele 7 zile calendaristice (zilele fără mențiuni = 0)
    today = now.date()
    days = [today - timedelta(days=i) for i in range(6, -1, -1)]
    counts_24h = dict(db.execute(
        select(TickerMention.symbol, func.count())
        .where(TickerMention.created_utc >= now - timedelta(hours=24))
        .group_by(TickerMention.symbol)
    ).all())
    per_symbol: dict[str, dict[date, TickerDailyAgg]] = defaultdict(dict)
    for (symbol, day), agg in existing.items():
        if day >= days[0]:
            per_symbol[symbol][day] = agg
    for symbol in {s for s, _ in by_symbol_date}:
        by_day = per_symbol.get(symbol)
        if not by_day:
            continue
        series = [float(by_day[d].mentions_count) if d in by_day else 0.0 for d in days]
        avg_daily = sum(series) / len(series)
        latest = by_day[max(by_day)]
        latest.trend_24h = (counts_24h.get(symbol, 0) / avg_daily) if avg_daily > 0 else None
        latest.trend_7d = linear_slope(series)

    db.commit()
    return {"daily_aggs_updated": updated}
