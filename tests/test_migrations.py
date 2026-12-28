"""Alembic migrations on throwaway database files (never data/app.db): the whole chain from an empty database, 0013,
and 0012 on a database kept up to date by init_db() alone (as the real one is), orphan rows included."""

from __future__ import annotations

import sqlite3
from datetime import date

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.core.config import BASE_DIR, get_settings
from app.db import session as db_session_mod
from app.db.base import Base
from app.services import db_upgrade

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


FACTOR_COLUMNS = {"revision_score", "quality_score", "insider_score"}


def _factor_columns(path) -> list[set[str]]:
    engine = create_engine(f"sqlite:///{path}")
    try:
        return [FACTOR_COLUMNS & {c["name"] for c in inspect(engine).get_columns(table)}
                for table in ("score_snapshots", "signal_outcomes")]
    finally:
        engine.dispose()


def test_0013_adds_the_factor_columns_and_takes_them_back(alembic_db):
    path, config = alembic_db
    command.upgrade(config, "0012_integrity_indexes_watermark")
    assert _factor_columns(path) == [set(), set()]
    indexes = _indexes(path)
    raw = sqlite3.connect(path)
    raw.executescript("""
        INSERT INTO tickers (symbol, first_seen, is_valid) VALUES ('MU', '2026-11-01', 1);
        INSERT INTO score_snapshots (symbol, as_of_ts, total_score, momentum_score) VALUES ('MU', '2026-11-01', 71, 64);
        INSERT INTO signal_outcomes (symbol, as_of_date, as_of_ts, total_score, status)
            VALUES ('MU', '2026-11-01', '2026-11-01', 71, 'pending');
    """)
    raw.commit()
    raw.close()

    command.upgrade(config, "head")
    assert _factor_columns(path) == [FACTOR_COLUMNS, FACTOR_COLUMNS]
    raw = sqlite3.connect(path)
    raw.execute("UPDATE score_snapshots SET quality_score = 55")
    raw.commit()
    raw.close()

    command.downgrade(config, "0012_integrity_indexes_watermark")
    assert _factor_columns(path) == [set(), set()]
    raw = sqlite3.connect(path)
    assert raw.execute("SELECT symbol, total_score, momentum_score FROM score_snapshots").fetchall() == [("MU", 71, 64)]
    assert raw.execute("SELECT symbol, status FROM signal_outcomes").fetchall() == [("MU", "pending")]
    with pytest.raises(sqlite3.IntegrityError):  # the unique (symbol, date) survives the table rebuild
        raw.execute("INSERT INTO signal_outcomes (symbol, as_of_date, as_of_ts, status) "
                    "VALUES ('MU', '2026-11-01', '2026-11-01', 'pending')")
    raw.close()
    assert _indexes(path) == indexes
    command.upgrade(config, "head")
    assert _factor_columns(path) == [FACTOR_COLUMNS, FACTOR_COLUMNS]


def test_0013_on_a_database_where_init_db_already_added_the_columns(alembic_db):
    path, config = alembic_db
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    engine.dispose()
    assert _factor_columns(path) == [FACTOR_COLUMNS, FACTOR_COLUMNS]
    command.stamp(config, "0012_integrity_indexes_watermark")
    command.upgrade(config, "head")
    assert _factor_columns(path) == [FACTOR_COLUMNS, FACTOR_COLUMNS]


DESK_TABLES = {"investment_theses", "thesis_journal_entries", "market_alerts"}


def _desk_schema(path) -> dict[str, tuple]:
    """Columns (name, required), indexes, unique constraints and foreign keys of the 0014 tables."""
    engine = create_engine(f"sqlite:///{path}")
    try:
        inspector = inspect(engine)
        return {table: (sorted((c["name"], str(c["type"]), c["nullable"]) for c in inspector.get_columns(table)),
                        sorted((ix["name"], tuple(ix["column_names"])) for ix in inspector.get_indexes(table)),
                        sorted(u["name"] for u in inspector.get_unique_constraints(table)),
                        sorted(f["referred_table"] for f in inspector.get_foreign_keys(table)))
                for table in DESK_TABLES & set(inspector.get_table_names())}
    finally:
        engine.dispose()


def test_0014_creates_the_tables_of_the_models_and_takes_them_back(alembic_db, tmp_path):
    path, config = alembic_db
    command.upgrade(config, "0013_multifactor_v2")
    before = _indexes(path)
    assert _desk_schema(path) == {}
    command.upgrade(config, "0014_thesis_and_alerts")
    created = _desk_schema(path)
    assert set(created) == DESK_TABLES and created["market_alerts"][2] == ["uq_market_alerts_event_key"]
    engine = create_engine(f"sqlite:///{tmp_path / 'models.db'}")
    Base.metadata.create_all(engine)
    engine.dispose()
    assert created == _desk_schema(tmp_path / "models.db")  # the migration and init_db() make the same schema
    command.downgrade(config, "0013_multifactor_v2")
    assert _desk_schema(path) == {} and _indexes(path) == before
    command.upgrade(config, "head")
    assert _desk_schema(path) == created


def test_0014_on_a_database_where_init_db_already_made_the_tables(alembic_db):
    path, config = alembic_db
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    engine.dispose()
    raw = sqlite3.connect(path)
    raw.executescript("""
        INSERT INTO market_alerts (symbol, created_at, event_key, category, severity, title)
            VALUES ('MU', '2026-12-01', 'sec:MU:1', 'sec_filing', 'high', 't');
        DROP INDEX ix_market_alerts_state_created;
    """)
    raw.commit()
    made = _desk_schema(path)
    command.stamp(config, "0013_multifactor_v2")
    command.upgrade(config, "head")
    assert raw.execute("SELECT count(*) FROM market_alerts").fetchone() == (1,)  # nothing is lost
    raw.close()
    assert _desk_schema(path) != made and "ix_market_alerts_state_created" in _indexes(path)  # the index is back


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


# ── python -m app.cli db-upgrade (WP-07B, defect D-06) ───────────────────────

HEAD = "0014_thesis_and_alerts"


def _version(path) -> str | None:
    raw = sqlite3.connect(path)
    try:
        return raw.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    finally:
        raw.close()


def _init_db_on(path, monkeypatch) -> None:
    """The app's own init_db(), pointed at the throwaway file."""
    engine = db_session_mod.make_engine(f"sqlite:///{path}")
    monkeypatch.setattr(db_session_mod, "engine", engine)
    monkeypatch.setattr(db_session_mod, "settings", get_settings())
    db_session_mod.init_db()
    engine.dispose()


@pytest.fixture()
def real_state_db(alembic_db, tmp_path, monkeypatch):
    """The state data/app.db was found in: alembic_version = 0006, the rest of the schema added by init_db()."""
    path, config = alembic_db
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))  # never data/backups
    get_settings.cache_clear()
    command.upgrade(config, "0006_add_company_analyses")
    _init_db_on(path, monkeypatch)
    raw = sqlite3.connect(path)
    raw.execute("INSERT INTO tickers (symbol, first_seen, is_valid) VALUES ('MU', '2026-11-01', 1)")
    raw.execute("INSERT INTO company_analyses (symbol, created_at, status, payload_json) "
                "VALUES ('MU', '2026-11-01', 'ok', '{\"symbol\": \"MU\"}')")
    raw.commit()
    raw.close()
    assert _version(path) == "0006_add_company_analyses"
    return path, tmp_path / "backups"


def _run_cli(monkeypatch, *args: str) -> None:
    from app import cli

    def refuse(*a, **k):
        raise AssertionError("db-upgrade must back up before anything else touches the database")

    monkeypatch.setattr(cli, "init_db", refuse)
    monkeypatch.setattr("sys.argv", ["app.cli", *args])
    cli.main()


def test_db_upgrade_backs_up_then_reaches_head(real_state_db, monkeypatch, capsys):
    path, backups = real_state_db
    _run_cli(monkeypatch, "db-upgrade")
    out = capsys.readouterr().out
    assert "0006_add_company_analyses" in out and HEAD in out
    assert _version(path) == HEAD and NEW_INDEXES <= _indexes(path) and _has_watermark(path)
    assert _factor_columns(path) == [FACTOR_COLUMNS, FACTOR_COLUMNS]
    [copy] = backups.glob("*.db")
    assert copy.name in out
    assert _version(copy) == "0006_add_company_analyses"  # taken before the migrations
    for database in (path, copy):
        raw = sqlite3.connect(database)
        assert raw.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert raw.execute("PRAGMA foreign_key_check").fetchall() == []
        assert raw.execute("SELECT symbol, payload_json FROM company_analyses").fetchall() == [
            ("MU", '{"symbol": "MU"}')]
        raw.close()


def test_db_upgrade_again_changes_nothing_and_still_backs_up(real_state_db):
    path, backups = real_state_db
    first, second = db_upgrade.upgrade_database(), db_upgrade.upgrade_database()
    assert (first.before, first.after) == ("0006_add_company_analyses", HEAD)
    assert (second.before, second.after) == (HEAD, HEAD) and second.foreign_key_violations == 0
    assert first.backup != second.backup and len(list(backups.glob("*.db"))) == 2


def test_db_upgrade_ignores_todays_automatic_copy(real_state_db):
    path, backups = real_state_db
    backups.mkdir()
    stale = backups / f"app_auto_{date.today().isoformat()}.db"
    stale.write_bytes(b"this morning's copy")
    result = db_upgrade.upgrade_database()
    assert result.backup != stale and _version(result.backup) == "0006_add_company_analyses"
    assert stale.read_bytes() == b"this morning's copy"


def test_db_upgrade_without_a_backup_when_asked(real_state_db, monkeypatch):
    path, backups = real_state_db
    _run_cli(monkeypatch, "db-upgrade", "--no-backup")
    assert _version(path) == HEAD and not backups.exists()


def test_db_upgrade_stops_when_the_backup_fails(real_state_db, monkeypatch):
    path, _backups = real_state_db

    def full_disk(*a, **k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(db_upgrade, "backup_database", full_disk)
    with pytest.raises(OSError):
        db_upgrade.upgrade_database()
    assert _version(path) == "0006_add_company_analyses"


def test_db_upgrade_on_a_database_made_only_by_init_db(alembic_db, tmp_path, monkeypatch):
    """A fresh installation: the app created every table at its first start and never wrote alembic_version."""
    path, _config = alembic_db
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    get_settings.cache_clear()
    _init_db_on(path, monkeypatch)
    result = db_upgrade.upgrade_database()
    assert (result.before, result.after) == (None, HEAD) and _version(path) == HEAD


def test_db_upgrade_creates_a_missing_database(alembic_db, tmp_path, monkeypatch):
    path, _config = alembic_db
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    get_settings.cache_clear()
    result = db_upgrade.upgrade_database()
    assert (result.before, result.after, result.backup) == (None, HEAD, None) and path.exists()


def test_db_upgrade_refuses_an_old_database_without_a_version(alembic_db, tmp_path, monkeypatch):
    path, _config = alembic_db
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    get_settings.cache_clear()
    raw = sqlite3.connect(path)
    raw.execute("CREATE TABLE social_posts (source_id TEXT PRIMARY KEY)")
    raw.commit()
    with pytest.raises(db_upgrade.UpgradeError, match="start the app once"):
        db_upgrade.upgrade_database()
    assert raw.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall() == [("social_posts",)]
    raw.close()


def test_db_upgrade_refuses_a_relative_url_from_another_folder(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./data/app.db")
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    try:
        with pytest.raises(db_upgrade.UpgradeError, match="run the command from"):
            db_upgrade.upgrade_database()
    finally:
        get_settings.cache_clear()
    assert list((tmp_path / "data").iterdir()) == []
