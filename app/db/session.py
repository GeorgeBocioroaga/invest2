from __future__ import annotations

import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import BASE_DIR, get_settings
from app.db.base import Base

logger = logging.getLogger(__name__)

settings = get_settings()

BUSY_TIMEOUT_MS = 30_000
CACHE_SIZE_KIB = 64_000


def configure_sqlite_connection(dbapi_conn, _conn_record) -> None:
    """Every new SQLite connection (WP-01, F-04): WAL; foreign keys enforced (SQLite ignores them otherwise); a
    writer waits up to 30 s for another one instead of failing at once; a 64 MB page cache; temp tables in RAM."""
    dbapi_conn.execute("PRAGMA journal_mode=WAL")
    dbapi_conn.execute("PRAGMA synchronous=NORMAL")
    dbapi_conn.execute("PRAGMA foreign_keys=ON")
    dbapi_conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    dbapi_conn.execute(f"PRAGMA cache_size=-{CACHE_SIZE_KIB}")
    dbapi_conn.execute("PRAGMA temp_store=MEMORY")


@event.listens_for(Session, "before_flush")
def defer_foreign_keys(session: Session, _flush_context, _instances) -> None:
    """Foreign keys are checked at COMMIT for ORM flushes, not per INSERT: the models declare no relationship(),
    so the unit of work does not order a parent row (a ticker, a post) before its children added in the same flush.
    A transaction that commits orphans still fails. SQLite clears the flag at each COMMIT / ROLLBACK and after every
    statement run outside a transaction, so it is set again right before each flush's statements."""
    bind = session.get_bind()
    if bind.dialect.name == "sqlite":
        session.connection().exec_driver_sql("PRAGMA defer_foreign_keys=ON")


def make_engine(url: str, **kwargs) -> Engine:
    """The app's engine for `url`; SQLite connections get configure_sqlite_connection (tests build theirs here)."""
    if not url.startswith("sqlite"):
        return create_engine(url, future=True, pool_pre_ping=True, **kwargs)
    # timeout = how long a writer waits for another writer's lock (job vs. web request)
    connect_args = {"check_same_thread": False, "timeout": BUSY_TIMEOUT_MS / 1000, **kwargs.pop("connect_args", {})}
    built = create_engine(url, future=True, pool_pre_ping=True, connect_args=connect_args, **kwargs)
    event.listen(built, "connect", configure_sqlite_connection)
    return built


engine = make_engine(settings.DATABASE_URL)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)


@contextmanager
def begin_immediate(db: Session) -> Iterator[Session]:
    """A write transaction taken up front: on SQLite `BEGIN IMMEDIATE` waits (busy_timeout) for the write lock
    before the first read, so a read-then-write section cannot fail with SQLITE_BUSY when another writer got there
    in between (SQLite does not wait when a read transaction is upgraded). Commits on exit, rolls back on error.
    No-op on other databases, or when the session already holds a write transaction."""
    conn = db.connection()
    if conn.dialect.name == "sqlite":
        raw = conn.connection.driver_connection
        if not raw.in_transaction:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _ensure_sqlite_dir() -> None:
    url = make_url(settings.DATABASE_URL)
    if not url.drivername.startswith("sqlite"):
        return
    if not url.database:
        return
    db_path = Path(url.database)
    if not db_path.is_absolute():
        db_path = BASE_DIR / db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)


def add_missing_columns(bind) -> list[str]:
    """SQLite: adds the nullable columns the models have and an existing table lacks (create_all only creates
    missing tables). Additive only; anything else stays with the Alembic migrations (`alembic upgrade head`)."""
    if not str(bind.url).startswith("sqlite"):
        return []
    from sqlalchemy import inspect

    inspector = inspect(bind)
    existing_tables = set(inspector.get_table_names())
    added = []
    with bind.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in existing_tables:
                continue
            present = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in present or not column.nullable or column.primary_key or column.server_default:
                    continue
                type_sql = column.type.compile(dialect=bind.dialect)
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {type_sql}'))
                added.append(f"{table.name}.{column.name}")
    if added:
        logger.info("db_columns_added", extra={"columns": added})
    return added


def add_missing_indexes(bind) -> list[str]:
    """Creates the indexes the models declare on tables that already exist (create_all skips an existing table
    together with its indexes). Additive only, like add_missing_columns."""
    from sqlalchemy import inspect

    inspector = inspect(bind)
    existing_tables = set(inspector.get_table_names())
    added = []
    with bind.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in existing_tables:
                continue
            present = {ix["name"] for ix in inspector.get_indexes(table.name)}
            for index in table.indexes:
                if index.name and index.name not in present:
                    index.create(conn, checkfirst=True)
                    added.append(index.name)
    if added:
        logger.info("db_indexes_added", extra={"indexes": added})
    return added


def init_db() -> None:
    _ensure_sqlite_dir()
    if settings.AUTO_CREATE_DB:
        import app.db.models  # noqa: F401 - register ORM tables on Base.metadata

        Base.metadata.create_all(bind=engine)
        add_missing_columns(engine)
        add_missing_indexes(engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def db_health() -> bool:
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.error("db_health_failed", extra={"error": str(exc)})
        return False
