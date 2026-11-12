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
        return {"check_same_thread": False}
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


def init_db() -> None:
    _ensure_sqlite_dir()
    if settings.AUTO_CREATE_DB:
        Base.metadata.create_all(bind=engine)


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
