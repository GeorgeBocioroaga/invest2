"""Acces la tabela key-value `settings_kv` (setări runtime, lock-uri joburi, contoare)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import SettingsKV


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


def get_raw(db: Session, key: str) -> str | None:
    row = db.get(SettingsKV, key)
    return row.value if row is not None else None


def set_raw(db: Session, key: str, value: str) -> None:
    row = db.get(SettingsKV, key)
    if row is not None:
        row.value = value
        row.updated_at = _now()
    else:
        db.add(SettingsKV(key=key, value=value, updated_at=_now()))


def get_json(db: Session, key: str, default: Any = None) -> Any:
    raw = get_raw(db, key)
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def set_json(db: Session, key: str, value: Any) -> None:
    set_raw(db, key, json.dumps(value, default=str))


def delete(db: Session, key: str) -> None:
    row = db.get(SettingsKV, key)
    if row is not None:
        db.delete(row)


def increment_counter(db: Session, key: str) -> int:
    payload = get_json(db, key, default={}) or {}
    count = int(payload.get("count", 0)) + 1
    set_json(db, key, {"count": count, "updated_at": _now().isoformat()})
    return count
