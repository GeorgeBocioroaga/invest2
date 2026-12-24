"""Analysis generation in the background (ARHITECTURA §9.1; requirements ANL-13, ANL-14, OPS-06).

- start_run(): a row in analysis_runs (status queued), handed to one worker thread (the GPU is a single one).
- The worker claims the row with a conditional UPDATE, runs generate_analysis() with a RunContext and saves the
  result as a normal CompanyAnalysis snapshot.
- RunContext: progress per stage (kept in memory for fast polling and written to the DB so it survives a restart),
  cancellation, the time budget of each stage, and the outputs of finished stages (analysis_run_stages), which a
  resumed run reuses instead of redoing.
- Startup: running → interrupted (it can be resumed), queued → back in the queue. Shutdown: the running step is
  cancelled and the run marked interrupted; the worker thread is a daemon, so it never delays the exit.
- Threads: the queue's dictionaries are shared by the worker and the HTTP threads, so each access holds `_guard`, for
  that access only: never around database work or a RunContext call.
No broker (Redis/Celery): one user, one process; the state lives in SQLite.
"""

from __future__ import annotations

import json
import logging
import queue
import threading
from dataclasses import asdict, replace
from typing import Any, Callable

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core import i18n
from app.core.config import Settings, get_settings
from app.db.models import AnalysisRun, CompanyAnalysis
from app.db.session import begin_immediate
from app.services.analysis import builder
from app.services.analysis import progress as stages
from app.services.analysis.progress import Cancelled
from app.services.analysis.run_context import RunContext, _aware, _now  # noqa: F401 - re-exported

logger = logging.getLogger(__name__)

ACTIVE = ("queued", "running", "cancelling")
RESUMABLE = ("interrupted", "failed", "cancelled")
FINAL = ("done", "done_partial", "failed", "cancelled", "interrupted")
INTERRUPTED_MESSAGE = "The app stopped during this generation."


def _session_for(bind) -> Session:
    return Session(bind=bind, autoflush=False, expire_on_commit=False)


def _default_bind():
    from app.db.session import engine

    return engine


def run_outcome(payload: dict[str, Any]) -> str:
    """done_partial when the report is missing or was cut short, or the web research ran out of time."""
    if not payload.get("report") or payload.get("report_partial"):
        return "done_partial"
    if (payload.get("web_research") or {}).get("truncated"):
        return "done_partial"
    return "done"


class RunQueue:
    """One worker thread that executes the queued runs in order."""

    def __init__(self, settings_factory: Callable[[], Settings] = get_settings) -> None:
        self._settings_factory = settings_factory
        self._queue: queue.Queue[int | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._guard = threading.Lock()  # protects the three dictionaries below and _thread; not re-entrant
        self._binds: dict[int, Any] = {}
        self._cancel: dict[int, threading.Event] = {}
        self._contexts: dict[int, RunContext] = {}
        self.inline = False  # tests: run in the caller's thread, synchronously

    # ── Public ──────────────────────────────────────────────────────────────
    def submit(self, run_id: int, bind=None) -> None:
        bind = bind or _default_bind()
        with self._guard:
            self._binds[run_id] = bind
            self._cancel[run_id] = threading.Event()
        if self.inline:
            self._execute(run_id)
            return
        self._ensure_thread()
        self._queue.put(run_id)

    def live(self, run_id: int) -> dict[str, Any] | None:
        with self._guard:
            context = self._contexts.get(run_id)
        return context.snapshot() if context is not None else None

    def is_executing(self, run_id: int) -> bool:
        with self._guard:
            return run_id in self._contexts

    def _bind_for(self, run_id: int) -> Any:
        with self._guard:
            bind = self._binds.get(run_id)
        return bind or _default_bind()

    def cancel(self, run_id: int, bind=None) -> str | None:
        """Cancels a queued run at once; a running one stops at its next checkpoint (status cancelling)."""
        with _session_for(bind or self._bind_for(run_id)) as db:
            done = db.execute(update(AnalysisRun).where(AnalysisRun.id == run_id, AnalysisRun.status == "queued")
                              .values(status="cancelled", finished_at=_now())).rowcount
            if not done:
                target = "cancelling" if self.is_executing(run_id) else "cancelled"
                values: dict[str, Any] = {"status": target}
                if target == "cancelled":
                    values["finished_at"] = _now()
                db.execute(update(AnalysisRun).where(AnalysisRun.id == run_id,
                                                     AnalysisRun.status.in_(("running", "cancelling")))
                           .values(**values))
            db.commit()
            status = db.scalar(select(AnalysisRun.status).where(AnalysisRun.id == run_id))
        with self._guard:
            event = self._cancel.get(run_id)
        if event is not None:
            event.set()
        return status

    def recover(self, bind=None) -> int:
        """At startup: runs left running are interrupted (resumable); queued runs go back in the queue."""
        bind = bind or _default_bind()
        with _session_for(bind) as db:
            db.execute(update(AnalysisRun).where(AnalysisRun.status == "running")
                       .values(status="interrupted", finished_at=_now(), error=INTERRUPTED_MESSAGE))
            db.execute(update(AnalysisRun).where(AnalysisRun.status == "cancelling")
                       .values(status="cancelled", finished_at=_now()))
            queued = db.execute(select(AnalysisRun.id).where(AnalysisRun.status == "queued")
                                .order_by(AnalysisRun.created_at)).scalars().all()
            db.commit()
        for run_id in queued:
            self.submit(run_id, bind)
        return len(queued)

    def shutdown(self) -> None:
        """App exit: stop the running step and mark it interrupted; queued runs stay queued for next time."""
        with self._guard:
            executing = list(self._contexts.items())
        for run_id, context in executing:
            context.shutdown = True
            context.cancel_event.set()
            try:
                with _session_for(self._bind_for(run_id)) as db:
                    db.execute(update(AnalysisRun).where(AnalysisRun.id == run_id,
                                                         AnalysisRun.status.in_(("running", "cancelling")))
                               .values(status="interrupted", finished_at=_now(), error=INTERRUPTED_MESSAGE))
                    db.commit()
            except Exception as exc:
                logger.warning("run_shutdown_mark_failed", extra={"run": run_id, "error": str(exc)})
        self._queue.put(None)

    # ── Worker ──────────────────────────────────────────────────────────────
    def _ensure_thread(self) -> None:
        with self._guard:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, name="analysis-runs", daemon=True)
                self._thread.start()

    def _loop(self) -> None:
        while True:
            run_id = self._queue.get()
            if run_id is None:
                return
            try:
                self._execute(run_id)
            except Exception:  # the worker must survive anything a run throws
                logger.exception("analysis_run_crashed", extra={"run": run_id})

    def _execute(self, run_id: int) -> None:
        bind = self._bind_for(run_id)
        with self._guard:  # taken before the run is claimed: a cancel that comes in between is not missed
            event = self._cancel.setdefault(run_id, threading.Event())

        def factory() -> Session:
            return _session_for(bind)

        settings = self._settings_factory()
        with factory() as db:
            claimed = db.execute(update(AnalysisRun).where(AnalysisRun.id == run_id, AnalysisRun.status == "queued")
                                 .values(status="running", started_at=_now(), finished_at=None, error=None)).rowcount
            db.commit()
            if not claimed:  # cancelled while waiting, or taken already
                self._drop_event(run_id, event)
                return
            run = db.get(AnalysisRun, run_id)
            symbol = run.symbol
            options = _options(run.options_json)
            previous = _loads(run.progress_json)
            cached = builder.find_cached_research(db, symbol)
            from app.services import runtime_settings as rs

            cfg = rs.resolve_gemini_config(db, settings, key_id=options.gemini_key, model=options.gemini_model)
            settings = rs.apply_gemini_override(settings, cfg)
        context = RunContext(run_id, settings, factory, event, attempt=int(previous.get("attempt") or 0) + 1)
        with self._guard:
            self._contexts[run_id] = context
        status, error, analysis_id = "failed", None, None
        try:
            payload = builder.generate_analysis(symbol, settings, cached_research=cached, options=options,
                                                progress=context)
            context.check()
            context.stage(stages.SAVE, "running")
            with factory() as db:
                row = CompanyAnalysis(
                    symbol=symbol, created_at=_now(),
                    status="partial" if payload.get("research_error") or payload.get("report_error") else "ok",
                    payload_json=json.dumps(payload, default=str))
                builder._save_with_retry(db, row)
                analysis_id = row.id
            context.stage(stages.SAVE, "done")
            status = run_outcome(payload)
        except Cancelled:
            status = "interrupted" if context.shutdown else "cancelled"
            error = INTERRUPTED_MESSAGE if context.shutdown else None
        except Exception as exc:
            logger.exception("analysis_run_failed", extra={"run": run_id, "symbol": symbol})
            error = str(exc)[:500]
        finally:
            self._finish(run_id, factory, context, status, error, analysis_id)

    def _finish(self, run_id: int, factory: Callable[[], Session], context: RunContext, status: str,
                error: str | None, analysis_id: int | None) -> None:
        try:
            with factory() as db:
                db.execute(update(AnalysisRun).where(AnalysisRun.id == run_id).values(
                    status=status, finished_at=_now(), error=error, analysis_id=analysis_id,
                    progress_json=json.dumps(context.snapshot())))
                db.commit()
        finally:
            with self._guard:
                self._contexts.pop(run_id, None)
            self._drop_event(run_id, context.cancel_event)

    def _drop_event(self, run_id: int, event: threading.Event) -> None:
        """Forgets an attempt's cancel event, unless the run was resubmitted meanwhile (it is the next attempt's)."""
        with self._guard:
            if self._cancel.get(run_id) is event:
                self._cancel.pop(run_id)


def _loads(raw: str | None) -> dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _options(raw: str | None) -> builder.ReportOptions:
    data = _loads(raw)
    fields = builder.ReportOptions.__dataclass_fields__
    return builder.ReportOptions(**{k: v for k, v in data.items() if k in fields})


QUEUE = RunQueue()


# ── Functions used by the routes ─────────────────────────────────────────────

def active_run(db: Session, symbol: str) -> AnalysisRun | None:
    return db.execute(select(AnalysisRun).where(AnalysisRun.symbol == symbol, AnalysisRun.status.in_(ACTIVE))
                      .order_by(AnalysisRun.created_at.desc()).limit(1)).scalars().first()


def latest_run(db: Session, symbol: str) -> AnalysisRun | None:
    return db.execute(select(AnalysisRun).where(AnalysisRun.symbol == symbol)
                      .order_by(AnalysisRun.created_at.desc(), AnalysisRun.id.desc()).limit(1)).scalars().first()


def start_run(db: Session, symbol: str, options: builder.ReportOptions | None = None) -> AnalysisRun:
    """Queues a generation for the symbol, or returns the one already queued/running. The look and the insert are
    one write transaction (BEGIN IMMEDIATE), so two quick clicks cannot queue two runs."""
    options = options or builder.ReportOptions()
    # the worker thread does not see the request's language, so it is fixed here
    options = replace(options, lang=i18n.normalize(options.lang) or i18n.get_lang())
    with begin_immediate(db):
        existing = active_run(db, symbol)
        if existing is None:
            run = AnalysisRun(symbol=symbol, status="queued", options_json=json.dumps(options.to_dict()),
                              created_at=_now())
            db.add(run)
    if existing is not None:
        return existing
    QUEUE.submit(run.id, db.get_bind())
    db.refresh(run)
    return run


def resume_run(db: Session, run: AnalysisRun) -> AnalysisRun:
    """Puts an interrupted / failed / cancelled run back in the queue; its finished stages are reused.

    The look and the update are one write transaction, as in start_run(): of several simultaneous requests one wins.
    Raises AnalysisBusyError when the symbol already has an active run (this one included); a run that is not
    resumable any more is returned as it is."""
    run_id, symbol = run.id, run.symbol
    with begin_immediate(db):
        if active_run(db, symbol) is not None:
            raise builder.AnalysisBusyError(symbol)
        requeued = db.execute(update(AnalysisRun)
                              .where(AnalysisRun.id == run_id, AnalysisRun.status.in_(RESUMABLE))
                              .values(status="queued", error=None, finished_at=None)).rowcount
    if requeued:
        QUEUE.submit(run_id, db.get_bind())
    db.refresh(run)
    return run


def _queue_position(db: Session, run: AnalysisRun) -> int:
    """How many runs are ahead of a queued one (the running one included)."""
    return int(db.scalar(select(func.count()).select_from(AnalysisRun).where(
        AnalysisRun.status.in_(("running", "cancelling", "queued")),
        AnalysisRun.created_at < run.created_at)) or 0)


def run_view(db: Session, run: AnalysisRun | None) -> dict[str, Any] | None:
    """What the page needs to show a run's progress."""
    if run is None:
        return None
    progress = QUEUE.live(run.id) or _loads(run.progress_json)
    started, finished = _aware(run.started_at), _aware(run.finished_at)
    elapsed = ((finished or _now()) - started).total_seconds() if started else 0.0
    by_name = progress.get("stages") or {}
    stage_rows = [{"name": name, **by_name[name]} for name in stages.STAGES if name in by_name]
    return {
        "id": run.id,
        "symbol": run.symbol,
        "status": run.status,
        "active": run.status in ACTIVE,
        "resumable": run.status in RESUMABLE,
        "error": run.error,
        "elapsed_s": int(elapsed),
        "stage": progress.get("stage"),
        "stages": stage_rows,
        "preview": progress.get("preview") or "",
        "attempt": progress.get("attempt") or 1,
        "position": _queue_position(db, run) if run.status == "queued" else 0,
        "analysis_id": run.analysis_id,
        "created_at": _aware(run.created_at).isoformat() if run.created_at else None,
        "finished_at": finished.isoformat() if finished else None,
        "options": _loads(run.options_json),
    }
