from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.db.models import Ticker, TickerDailyAgg
from app.services.fundamental_scoring import FundamentalScore, compute_fundamental_score
from app.services.ranking import compute_total_score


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


def test_fundamental_scoring_deterministic():
    metrics = {
        "pe": 15,
        "ps": 3,
        "ev_ebitda": 10,
        "gross_margin": 0.5,
        "operating_margin": 0.2,
        "net_margin": 0.15,
        "revenue_growth_yoy": 0.1,
        "debt_to_equity": 0.5,
        "fcf": None,
        "roe": 0.15,
        "roa": 0.08,
        "peg": 1.2,
    }
    result = compute_fundamental_score(metrics)
    assert result.score == pytest.approx(70.17, abs=0.1)
    assert "components" in result.explanation


def test_low_mentions_penalty(monkeypatch, db_session):
    settings = Settings(_env_file=None)

    db_session.add(Ticker(symbol="TEST", is_valid=True, market_cap=5_000_000_000))
    db_session.add(
        TickerDailyAgg(
            symbol="TEST",
            date=date.today(),
            mentions_count=2,
            unique_posts_count=1,
            avg_sentiment=None,
        )
    )
    db_session.commit()

    monkeypatch.setattr("app.services.ranking.get_ratios_and_financials", lambda db, s: {})
    monkeypatch.setattr(
        "app.services.ranking.compute_fundamental_score",
        lambda metrics: FundamentalScore(score=0.0, explanation={}),
    )

    result = compute_total_score(db_session, "TEST", settings)
    penalties = result["explanation"]["penalties"]
    assert penalties["low_mentions"] == settings.PENALTY_LOW_MENTIONS
