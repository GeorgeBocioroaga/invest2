"""How a long analysis reports progress, honours cancellation and reuses finished stages (ARHITECTURA §9.1).

`generate_analysis` receives a `Progress`. The default one does nothing, so the synchronous path (CLI, tests) works
unchanged; the background queue (`analysis/runs.py`) passes a `RunContext` that saves every stage in the database.
"""

from __future__ import annotations

import threading
import time
from typing import Any


class Cancelled(RuntimeError):
    """The run was cancelled (button or app shutdown); raised at the next checkpoint."""


# Stage names, in the order the page shows them
COLLECT, PREPARE, RESEARCH, REVENUE, WEB, REPORT, REPAIR, SAVE = (
    "collect", "prepare", "research", "revenue", "web", "report", "repair", "save")
STAGES = (COLLECT, PREPARE, RESEARCH, REVENUE, WEB, REPORT, REPAIR, SAVE)


class Progress:
    """No-op progress: no checkpoints, no deadlines, never cancelled."""

    cancel_event: threading.Event | None = None

    def check(self) -> None:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise Cancelled("cancelled")

    def cancelled(self) -> bool:
        return self.cancel_event is not None and self.cancel_event.is_set()

    def stage(self, name: str, status: str, detail: str | None = None) -> None:
        """status: running / done / skipped / failed / reused."""

    def tokens(self, name: str, count: int, per_second: float | None, tail: str = "") -> None:
        """Streaming progress of a local-model call: tokens so far, speed, the last characters written."""

    def saved(self, name: str) -> Any | None:
        """The output of a stage finished in an earlier attempt of this run (resume), or None."""
        return None

    def save(self, name: str, data: Any, seconds: float | None = None) -> None:
        """Keep a finished stage's output, so a resumed run can skip it."""

    def deadline(self, name: str) -> float | None:
        """time.monotonic() by which the stage must finish, or None (no budget)."""
        return None


NULL = Progress()


def remaining(deadline: float | None) -> float | None:
    return None if deadline is None else deadline - time.monotonic()
