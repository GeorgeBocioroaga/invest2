from __future__ import annotations

import os

os.environ["HF_HUB_OFFLINE"] = "1"  # before transformers is imported: a cached model otherwise still asks huggingface.co

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import configure_sqlite_connection
from app.services import finance_provider, ticker_validator


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    # the same pragmas as the app's connections (foreign keys enforced, WP-01)
    event.listen(engine, "connect", configure_sqlite_connection)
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
    from app.services.analysis import report_writer

    monkeypatch.setattr(report_writer, "loaded_model", lambda *a, **k: None)
    # nici cercetarea pe internet a modelului local (rețea + LM Studio); testele dedicate o înlocuiesc explicit
    monkeypatch.setattr(report_writer, "run_web_research", lambda **k: {
        "notes": [], "gaps": [], "sources": [], "log": [], "calls": 0, "seconds": 0, "usage": {}, "texts": []})
    from app.web.routes import analysis as analysis_routes

    monkeypatch.setattr(analysis_routes, "loaded_model", lambda *a, **k: None)
    # never the real `lms`: a report with "Local model" would start LM Studio and load the model (LOCAL_LLM_AUTOSTART)
    # on the user's GPU — it did on 24.11. test_lmstudio_control replaces lms_path / _run with a fake LM Studio.
    from app.services import lmstudio_control

    monkeypatch.setattr(lmstudio_control, "lms_path", lambda: None)
    monkeypatch.setattr(lmstudio_control, "_run", _no_real_lms)
    # nor LM Studio's API: with its server on, any request naming a model makes LM Studio load it by itself (its
    # "just in time" loading). Tests get an address where nothing listens; the ones that need answers fake them.
    from app.core.config import get_settings

    monkeypatch.setenv("LOCAL_LLM_URL", "http://127.0.0.1:9")
    get_settings.cache_clear()
    monkeypatch.setattr(report_writer, "loaded_model", lambda *a, **k: None)


def _no_real_lms(args, timeout):
    raise AssertionError(f"a test tried to run the real LM Studio command: {args}")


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
def _sec_cache_in_tmp(tmp_path, monkeypatch):
    """The SEC disk cache of a test lives in its own temporary folder, never in data/cache/sec."""
    from app.services import sec_cache

    monkeypatch.setattr(sec_cache, "_default", sec_cache.SecDiskCache(tmp_path / "sec-cache"))


@pytest.fixture(autouse=True)
def _clear_network_caches():
    finance_provider.clear_caches()
    ticker_validator._failed_lookups.clear()
    yield
    finance_provider.clear_caches()
    ticker_validator._failed_lookups.clear()


@pytest.fixture(autouse=True)
def _no_estimate_tables(monkeypatch):
    """The analysts' EPS tables come from their own Yahoo request, made whenever fundamentals are fetched: a test that
    fakes fetch_info must not reach it. Tests of the tables replace this stub or call fundamentals_extra directly."""
    monkeypatch.setattr(finance_provider, "fetch_revision_tables", lambda symbol: {"estimates": {}, "revisions": {}})


@pytest.fixture
def romanian():
    """Rulează testul cu limba română (textele traduse la afișare: grafice, semnale, etichete)."""
    from app.core import i18n

    token = i18n.set_lang("ro")
    yield
    i18n.reset_lang(token)
