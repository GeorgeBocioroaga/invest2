"""The Progress of one background run (analysis/progress.py defines the protocol): the state of each stage, kept in
memory for fast polling and written to analysis_runs.progress_json (at most every PERSIST_EVERY seconds while tokens
stream, at once on a stage change); the outputs of finished stages (analysis_run_stages), which a resumed run reuses;
the cancel flag; and the deadline of each stage (its own budget, capped by the run's total budget)."""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import AnalysisRun, AnalysisRunStage
from app.services.analysis import progress as stages
from app.services.analysis.progress import Progress

logger = logging.getLogger(__name__)

PERSIST_EVERY = 10.0  # seconds between progress writes while tokens stream
PREVIEW_CHARS = 400


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class RunContext(Progress):
    """The Progress of one background run (see analysis/progress.py)."""

    def __init__(self, run_id: int, settings: Settings, session_factory: Callable[[], Session],
                 cancel_event: threading.Event, attempt: int = 1) -> None:
        self.run_id = run_id
        self.settings = settings
        self._session = session_factory
        self.cancel_event = cancel_event
        self.shutdown = False
        self._lock = threading.Lock()
        self._db_lock = threading.Lock()  # stages report from several threads; one DB write at a time
        self._state: dict[str, Any] = {"stages": {}, "stage": None, "preview": "", "attempt": attempt}
        self._t0: dict[str, float] = {}
        self._last_persist = 0.0
        total = settings.ANALYSIS_TOTAL_BUDGET_MIN
        self._global_deadline = time.monotonic() + total * 60 if total and total > 0 else None

    # ── Progress ────────────────────────────────────────────────────────────
    def stage(self, name: str, status: str, detail: str | None = None) -> None:
        with self._lock:
            entry = self._state["stages"].setdefault(name, {})
            if status == "running":
                self._t0[name] = time.monotonic()
                entry["started"] = _now().isoformat()
                entry.pop("seconds", None)
                self._state["stage"] = name
            elif name in self._t0:
                entry["seconds"] = round(time.monotonic() - self._t0[name], 1)
            entry["status"] = status
            if detail:
                entry["detail"] = str(detail)[:300]
        self._persist(force=True)

    def tokens(self, name: str, count: int, per_second: float | None, tail: str = "") -> None:
        with self._lock:
            entry = self._state["stages"].setdefault(name, {})
            entry["tokens"] = count
            if per_second:
                entry["tps"] = round(per_second, 2)
            self._state["preview"] = (tail or "")[-PREVIEW_CHARS:]
            self._state["stage"] = name
        self._persist()

    def saved(self, name: str) -> Any | None:
        with self._db_lock, self._session() as db:
            row = db.get(AnalysisRunStage, (self.run_id, name))
            if row is None:
                return None
            try:
                return json.loads(row.data_json)
            except ValueError:
                return None

    def save(self, name: str, data: Any, seconds: float | None = None) -> None:
        payload = json.dumps(data, default=str)
        try:
            with self._db_lock, self._session() as db:
                row = db.get(AnalysisRunStage, (self.run_id, name))
                if row is None:
                    db.add(AnalysisRunStage(run_id=self.run_id, stage=name, finished_at=_now(), seconds=seconds,
                                            data_json=payload))
                else:
                    row.data_json, row.finished_at, row.seconds = payload, _now(), seconds
                db.commit()
        except Exception as exc:  # a lost checkpoint only means the stage is redone on resume
            logger.warning("run_stage_save_failed", extra={"run": self.run_id, "stage": name, "error": str(exc)})

    def deadline(self, name: str) -> float | None:
        minutes = {stages.WEB: self.settings.ANALYSIS_WEB_BUDGET_MIN,
                   stages.REPORT: self.settings.ANALYSIS_REPORT_BUDGET_MIN}.get(name)
        candidates = [d for d in ((time.monotonic() + minutes * 60) if minutes and minutes > 0 else None,
                                  self._global_deadline) if d is not None]
        return min(candidates) if candidates else None

    # ── State ───────────────────────────────────────────────────────────────
    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._state, default=str))

    def _persist(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_persist < PERSIST_EVERY:
            return
        self._last_persist = now
        snapshot = json.dumps(self.snapshot())
        try:
            with self._db_lock, self._session() as db:
                db.execute(update(AnalysisRun).where(AnalysisRun.id == self.run_id).values(progress_json=snapshot))
                db.commit()
        except Exception as exc:  # progress is informative; the run goes on
            logger.warning("run_progress_save_failed", extra={"run": self.run_id, "error": str(exc)})
