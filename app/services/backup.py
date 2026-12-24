"""Daily database backup (requirement OPS-04, problem T9).

`VACUUM INTO` writes a consistent copy of the live SQLite database (safe while the app writes, WAL included) to
data/backups/app_auto_<YYYY-MM-DD>.db. Only the automatic copies are rotated (the newest BACKUP_KEEP are kept);
backups made by hand or under a given name (the one before a schema upgrade) are never touched.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

from sqlalchemy.engine import Engine
from sqlalchemy.engine.url import make_url

from app.core.config import BASE_DIR

logger = logging.getLogger(__name__)

PREFIX = "app_auto_"


def database_path(url: str) -> Path | None:
    parsed = make_url(url)
    if not parsed.drivername.startswith("sqlite") or not parsed.database or parsed.database == ":memory:":
        return None
    path = Path(parsed.database)
    return path if path.is_absolute() else BASE_DIR / path


def _write_copy(engine: Engine, target: Path) -> None:
    # VACUUM cannot run inside a transaction: the driver connection runs it on its own
    raw = engine.raw_connection()
    try:
        raw.driver_connection.execute("VACUUM INTO ?", (str(target),))
    finally:
        raw.close()


def _size_mb(path: Path) -> float:
    return round(path.stat().st_size / 1_048_576, 1)


def backup_database(engine: Engine, folder: Path, keep: int, today: date | None = None,
                    name: str | None = None) -> dict:
    """Writes today's copy (once per day) and deletes the oldest automatic copies beyond `keep`. With a `name`, writes
    a new copy under it (an error if the file exists) and rotates nothing."""
    source = database_path(str(engine.url))
    if source is None:
        return {"skipped": "not a SQLite file database"}
    folder.mkdir(parents=True, exist_ok=True)
    if name is not None:
        target = folder / name
        _write_copy(engine, target)
        size_mb = _size_mb(target)
        logger.info("db_backup_written", extra={"file": name, "size_mb": size_mb, "removed": []})
        return {"file": name, "created": True, "size_mb": size_mb, "removed": []}
    target = folder / f"{PREFIX}{(today or date.today()).isoformat()}.db"
    created = False
    if not target.exists():
        _write_copy(engine, target)
        created = True
    copies = sorted(folder.glob(f"{PREFIX}*.db"))
    removed = []
    for old in copies[:-keep] if keep > 0 else []:
        old.unlink(missing_ok=True)
        removed.append(old.name)
    size_mb = _size_mb(target) if target.exists() else None
    if created:
        logger.info("db_backup_written", extra={"file": target.name, "size_mb": size_mb, "removed": removed})
    return {"file": target.name, "created": created, "size_mb": size_mb, "kept": min(len(copies), keep) if keep > 0
            else len(copies), "removed": removed}
