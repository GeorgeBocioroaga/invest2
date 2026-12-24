"""Brings the database schema to the latest Alembic migration (python -m app.cli db-upgrade; WP-07B, defect D-06).

init_db() keeps the tables, nullable columns and indexes up to date at startup but never writes alembic_version, so a
database can hold the current schema while Alembic believes it is several migrations behind. Migrations 0007 and later
check what already exists, so running them on such a database is safe.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import inspect
from sqlalchemy.engine import Engine
from sqlalchemy.engine.url import make_url

from app.core.config import BASE_DIR, get_settings
from app.db.session import make_engine
from app.services.backup import backup_database, database_path

logger = logging.getLogger(__name__)

BACKUP_NAME = "app_before_upgrade_%Y-%m-%d_%H%M%S_%f.db"  # not app_auto_*: the daily rotation leaves it alone
# The last migration that creates its tables without looking; what init_db() makes is at least this new
FIRST_SAFE_BASE = "0006_add_company_analyses"
FIRST_SAFE_BASE_TABLE = "company_analyses"


class UpgradeError(RuntimeError):
    """The upgrade was refused before anything changed; the message says what to do."""


@dataclass(frozen=True)
class UpgradeResult:
    backup: Path | None
    before: str | None
    after: str | None
    foreign_key_violations: int


def _current_version(engine: Engine) -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def _backup(engine: Engine, folder: Path) -> Path:
    result = backup_database(engine, folder, keep=0, name=datetime.now().strftime(BACKUP_NAME))
    return folder / result["file"]


def _database_file(url: str) -> Path:
    path = database_path(url)
    if path is None:
        raise UpgradeError("DATABASE_URL is not a SQLite file")
    # SQLite resolves a relative path against the current folder: elsewhere it would be another (new) database
    if Path(make_url(url).database).resolve() != path.resolve():
        raise UpgradeError(f"DATABASE_URL is relative to the project folder: run the command from {BASE_DIR}")
    return path


def upgrade_database(backup: bool = True) -> UpgradeResult:
    """Copies the database at DATABASE_URL to BACKUP_DIR, then runs the missing migrations. A failed copy stops it."""
    settings = get_settings()  # alembic/env.py reads the same DATABASE_URL
    path = _database_file(settings.DATABASE_URL)
    exists = path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    config = Config()  # without alembic.ini: its logging section would replace the app's
    config.set_main_option("script_location", str(BASE_DIR / "alembic"))
    engine = make_engine(settings.DATABASE_URL)
    try:
        before = _current_version(engine)
        tables = set(inspect(engine).get_table_names()) - {"alembic_version"}
        made_by_init_db = before is None and FIRST_SAFE_BASE_TABLE in tables
        if before is None and tables and not made_by_init_db:
            raise UpgradeError("the database has tables but no schema version, and is older than migration 0006: "
                               "start the app once (it adds what is missing), stop it, then run this again")
        copy = _backup(engine, BASE_DIR / settings.BACKUP_DIR) if backup and exists else None
        if made_by_init_db:
            command.stamp(config, FIRST_SAFE_BASE)
        command.upgrade(config, "head")
        after = _current_version(engine)
        with engine.connect() as conn:
            violations = len(conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall())
    finally:
        engine.dispose()
    logger.info("db_upgraded", extra={"before": before, "after": after, "backup": copy.name if copy else None})
    return UpgradeResult(copy, before, after, violations)
