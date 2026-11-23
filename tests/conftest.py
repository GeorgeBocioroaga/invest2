from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.services import finance_provider, ticker_validator


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)
    session = factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture(autouse=True)
def _no_local_model(monkeypatch):
    """Testele nu ating LM Studio (poate rula pe aceeași mașină): fără model local, implicit."""
    from app.services.analysis import builder

    monkeypatch.setattr(builder, "loaded_model", lambda *a, **k: None)
    # nici cercetarea pe internet a modelului local (rețea + LM Studio); testele dedicate o înlocuiesc explicit
    monkeypatch.setattr(builder, "run_web_research", lambda **k: {
        "notes": [], "gaps": [], "sources": [], "log": [], "calls": 0, "seconds": 0, "usage": {}, "texts": []})
    from app.web.routes import analysis as analysis_routes

    monkeypatch.setattr(analysis_routes, "loaded_model", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _inline_analysis_runs(monkeypatch):
    """Background analysis runs execute synchronously in tests (no worker thread)."""
    from app.services.analysis import runs

    monkeypatch.setattr(runs.QUEUE, "inline", True)


@pytest.fixture(autouse=True)
def _vader_only_sentiment(monkeypatch):
    """Testele nu încarcă FinTwitBERT (torch, ~440 MB): sentiment doar VADER, determinist.
    tests/test_sentiment.py înlocuiește explicit clasificatorul."""
    from app.services import sentiment

    monkeypatch.setattr(sentiment, "active_classifier", lambda: None)


@pytest.fixture(autouse=True)
def _clear_network_caches():
    finance_provider.clear_caches()
    ticker_validator._failed_lookups.clear()
    yield
    finance_provider.clear_caches()
    ticker_validator._failed_lookups.clear()


@pytest.fixture
def romanian():
    """Rulează testul cu limba română (textele traduse la afișare: grafice, semnale, etichete)."""
    from app.core import i18n

    token = i18n.set_lang("ro")
    yield
    i18n.reset_lang(token)
