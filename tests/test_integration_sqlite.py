from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.db.models import SocialPost, TickerDailyAgg, TickerMention
from app.services.aggregations import compute_daily_aggs, process_posts


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, class_=Session)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def test_process_and_aggregations(monkeypatch, db_session):
    settings = Settings(_env_file=None)

    db_session.add(
        SocialPost(
            source_id="post1",
            source="reddit_public_json",
            subreddit="test",
            title="$TSLA to the moon",
            body="",
            author=None,
            created_utc=datetime.now(tz=timezone.utc),
            score=10,
            num_comments=2,
            url="https://example.com",
            permalink="https://reddit.com/r/test",
        )
    )
    db_session.commit()

    monkeypatch.setattr("app.services.aggregations.verify_ticker", lambda db, s: (True, {}))

    stats = process_posts(db_session, settings)
    assert stats["mentions_added"] >= 1

    agg_stats = compute_daily_aggs(db_session)
    assert agg_stats["daily_aggs_updated"] >= 1

    mentions = db_session.execute(select(TickerMention)).scalars().all()
    assert mentions

    aggs = db_session.execute(select(TickerDailyAgg)).scalars().all()
    assert aggs
