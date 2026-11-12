from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.services.ticker_validator import verify_ticker


class DummyFastInfoTicker:
    def __init__(self, symbol):
        self.symbol = symbol
        self.fast_info = {"exchange": "NASDAQ", "marketCap": 123}

    def get_info(self):
        return {}

    def history(self, period="1d"):
        return type("Hist", (), {"empty": True})()


class DummyInvalidTicker:
    def __init__(self, symbol):
        self.symbol = symbol
        self.fast_info = {}

    def get_info(self):
        return {}

    def history(self, period="1d"):
        return type("Hist", (), {"empty": True})()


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


def test_validator_valid(monkeypatch, db_session):
    monkeypatch.setattr("app.services.ticker_validator.yf.Ticker", DummyFastInfoTicker)
    valid, meta = verify_ticker(db_session, "AAPL")
    db_session.commit()
    assert valid is True
    assert meta.get("exchange") == "NASDAQ"


def test_validator_invalid(monkeypatch, db_session):
    monkeypatch.setattr("app.services.ticker_validator.yf.Ticker", DummyInvalidTicker)
    valid, meta = verify_ticker(db_session, "FAKE")
    db_session.commit()
    assert valid is False
