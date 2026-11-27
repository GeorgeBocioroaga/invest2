"""Alembic migrations on throwaway database files (never data/app.db): the whole chain from an empty database, and
0012 on a database kept up to date by init_db() alone (as the real one is), orphan rows included."""

from __future__ import annotations

import sqlite3

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.core.config import BASE_DIR, get_settings
from app.db.base import Base

NEW_INDEXES = {"ix_social_posts_created", "ix_social_comments_created", "ix_score_snapshots_ts", "ix_daily_prices_date"}


@pytest.fixture()
def alembic_db(tmp_path, monkeypatch):
    path = tmp_path / "migrate.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path}")
    get_settings.cache_clear()
    config = Config()  # no ini file: alembic must not reconfigure the test run's logging
    config.set_main_option("script_location", str(BASE_DIR / "alembic"))
    yield path, config
    get_settings.cache_clear()


def _indexes(path) -> set[str]:
    engine = create_engine(f"sqlite:///{path}")
    try:
        inspector = inspect(engine)
        return {ix["name"] for t in inspector.get_table_names() for ix in inspector.get_indexes(t)}
    finally:
        engine.dispose()


def test_upgrade_from_empty_and_downgrade_0012(alembic_db):
    path, config = alembic_db
    command.upgrade(config, "head")
    assert NEW_INDEXES <= _indexes(path)
    assert _has_watermark(path)
    command.downgrade(config, "0011_add_momentum_score")
    assert not NEW_INDEXES & _indexes(path) and not _has_watermark(path)
    command.upgrade(config, "head")  # and back
    assert NEW_INDEXES <= _indexes(path) and _has_watermark(path)


def _has_watermark(path) -> bool:
    engine = create_engine(f"sqlite:///{path}")
    try:
        inspector = inspect(engine)
        return all("processed_at" in {c["name"] for c in inspector.get_columns(t)}
                   for t in ("social_posts", "social_comments"))
    finally:
        engine.dispose()


def test_0012_cleans_orphans_on_a_database_built_by_init_db(alembic_db):
    path, config = alembic_db
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)  # the tables as init_db() made them (indexes included)
    engine.dispose()
    command.stamp(config, "0011_add_momentum_score")
    raw = sqlite3.connect(path)  # foreign keys off, as SQLite defaults: orphans can be written
    raw.executescript("""
        INSERT INTO tickers (symbol, first_seen, is_valid) VALUES ('MU', '2026-11-01', 1);
        INSERT INTO social_posts (source_id, source, title, url, permalink, fetched_at)
            VALUES ('t3_ok', 'reddit', 't', 'u', 'p', '2026-11-01');
        INSERT INTO social_comments (source_id, post_source_id, body) VALUES ('t1_orphan', 't3_gone', 'x');
        INSERT INTO ticker_mentions (symbol, post_source_id, comment_source_id, source, source_type)
            VALUES ('MU', 't3_ok', 't1_orphan', 'reddit', 'comment');
        INSERT INTO ticker_mentions (symbol, post_source_id, source, source_type)
            VALUES ('GONE', 't3_ok', 'reddit', 'post');
        INSERT INTO score_snapshots (symbol, as_of_ts, total_score) VALUES ('GONE', '2026-11-01', 1);
        INSERT INTO watchlist_items (symbol, added_at, active) VALUES ('NEWCO', '2026-11-01', 1);
        INSERT INTO analysis_runs (symbol, status, options_json, created_at, analysis_id)
            VALUES ('MU', 'done', '{}', '2026-11-01', 999);
        DROP INDEX ix_score_snapshots_ts;
    """)
    raw.commit()
    assert raw.execute("PRAGMA foreign_key_check").fetchall()

    command.upgrade(config, "head")

    assert raw.execute("PRAGMA foreign_key_check").fetchall() == []
    assert raw.execute("SELECT count(*) FROM social_comments").fetchone()[0] == 0
    assert raw.execute("SELECT count(*) FROM ticker_mentions").fetchone()[0] == 0  # both orphaned
    assert raw.execute("SELECT count(*) FROM score_snapshots").fetchone()[0] == 0
    # the user's watchlist entry is kept: its symbol gets a not-yet-validated tickers row
    assert raw.execute("SELECT symbol FROM watchlist_items").fetchall() == [("NEWCO",)]
    assert raw.execute("SELECT is_valid, last_seen FROM tickers WHERE symbol = 'NEWCO'").fetchone() == (0, None)
    assert raw.execute("SELECT analysis_id FROM analysis_runs").fetchone() == (None,)
    raw.close()
    assert NEW_INDEXES <= _indexes(path)
