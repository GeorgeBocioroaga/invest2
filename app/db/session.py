from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import BASE_DIR, get_settings
from app.db.base import Base

logger = logging.getLogger(__name__)

settings = get_settings()

def _sqlite_connect_args(url: str) -> dict:
    if url.startswith("sqlite"):
        # timeout = cât așteaptă un writer după lock-ul altui writer (job vs. request web)
        return {"check_same_thread": False, "timeout": 30}
    return {}


def _sqlite_engine_kwargs(url: str) -> dict:
    kwargs: dict = {"future": True, "pool_pre_ping": True, "connect_args": _sqlite_connect_args(url)}
    if url.startswith("sqlite"):
        from sqlalchemy import event

        def set_wal(dbapi_conn, _conn_record):
            dbapi_conn.execute("PRAGMA journal_mode=WAL")
            dbapi_conn.execute("PRAGMA synchronous=NORMAL")

        kwargs["_events"] = set_wal
    return kwargs


_engine_kwargs = _sqlite_engine_kwargs(settings.DATABASE_URL)
_wal_event = _engine_kwargs.pop("_events", None)

engine = create_engine(
    settings.DATABASE_URL,
    **_engine_kwargs,
)

if _wal_event is not None:
    from sqlalchemy import event as sa_event
    sa_event.listen(engine, "connect", _wal_event)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)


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


def init_db() -> None:
    _ensure_sqlite_dir()
    if settings.AUTO_CREATE_DB:
        Base.metadata.create_all(bind=engine)
        add_missing_columns(engine)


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
