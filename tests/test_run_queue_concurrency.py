"""Thread safety of the run queue (WP-07B, defect D-02): every access to the queue's dictionaries holds its guard, no
database work happens while the guard is held, and concurrent resumes of one symbol start a single run.

Real threads and a database file under tmp_path (never data/app.db); the generation itself is a fake."""

from __future__ import annotations

import threading
from collections import Counter
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db import session as db_module
from app.db.base import Base
from app.db.models import AnalysisRun
from app.services.analysis import builder, runs

THREADS = 8
JOIN_SECONDS = 30


@pytest.fixture()
def file_engine(tmp_path):
    engine = db_module.make_engine(f"sqlite:///{tmp_path / 'runs.db'}")
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def queue(monkeypatch):
    q = runs.RunQueue(settings_factory=lambda: Settings(_env_file=None))
    q.inline = True
    monkeypatch.setattr(runs, "QUEUE", q)
    return q


@pytest.fixture()
def submitted(queue, monkeypatch):
    """The runs handed to the worker, recorded instead of executed."""
    ids: list[int] = []
    monkeypatch.setattr(queue, "submit", lambda run_id, bind=None: ids.append(run_id))
    return ids


def _session(engine) -> Session:
    return Session(bind=engine, autoflush=False, expire_on_commit=False)


def _add_run(engine, symbol: str = "AVGO", status: str = "failed") -> int:
    with _session(engine) as db:
        run = AnalysisRun(symbol=symbol, status=status, options_json="{}", created_at=datetime.now(tz=timezone.utc))
        db.add(run)
        db.commit()
        return run.id


def _statuses(engine) -> dict[int, str]:
    with _session(engine) as db:
        return dict(db.execute(select(AnalysisRun.id, AnalysisRun.status)).tuples().all())


def _at_once(actions) -> list:
    """Runs every action in its own thread, released together; returns their results or exceptions."""
    barrier = threading.Barrier(len(actions))
    outcomes: list = [None] * len(actions)

    def work(index, action):
        try:
            outcomes[index] = action(barrier)
        except Exception as exc:
            outcomes[index] = exc

    threads = [threading.Thread(target=work, args=(i, a), daemon=True) for i, a in enumerate(actions)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(JOIN_SECONDS)
    assert not any(t.is_alive() for t in threads), "deadlock"
    return outcomes


def _resume(engine, run_id):
    def action(barrier):
        with _session(engine) as db:
            run = db.get(AnalysisRun, run_id)  # loaded while it is still resumable, as in the route
            db.rollback()
            barrier.wait()
            return runs.resume_run(db, run).id

    return action


# ── resume_run ───────────────────────────────────────────────────────────────

def test_concurrent_resumes_of_one_run_queue_it_once(file_engine, submitted):
    run_id = _add_run(file_engine)
    outcomes = _at_once([_resume(file_engine, run_id)] * THREADS)
    assert submitted == [run_id]
    kinds = Counter(type(o) for o in outcomes)
    assert kinds == {int: 1, builder.AnalysisBusyError: THREADS - 1}, outcomes
    assert _statuses(file_engine) == {run_id: "queued"}


def test_concurrent_resumes_of_two_runs_of_a_symbol_start_only_one(file_engine, submitted):
    first, second = _add_run(file_engine, status="failed"), _add_run(file_engine, status="interrupted")
    _at_once([_resume(file_engine, run_id) for run_id in (first, second) * (THREADS // 2)])
    assert len(submitted) == 1
    assert list(_statuses(file_engine).values()).count("queued") == 1


def test_resume_and_a_new_generation_at_once_start_only_one(file_engine, submitted):
    run_id = _add_run(file_engine)

    def start(barrier):
        with _session(file_engine) as db:
            barrier.wait()
            return runs.start_run(db, "AVGO").id

    _at_once([_resume(file_engine, run_id), start] * (THREADS // 2))
    assert len(submitted) == 1
    assert list(_statuses(file_engine).values()).count("queued") == 1


def test_different_symbols_resume_independently(file_engine, submitted):
    ids = [_add_run(file_engine, symbol) for symbol in ("AVGO", "NVDA", "MU")]
    assert sorted(_at_once([_resume(file_engine, i) for i in ids])) == sorted(ids) == sorted(submitted)


def test_a_finished_run_is_not_resumed(file_engine, submitted):
    run_id = _add_run(file_engine)
    with _session(file_engine) as db:
        run = db.get(AnalysisRun, run_id)
        with _session(file_engine) as other:  # it finished meanwhile; `run` still says failed
            other.get(AnalysisRun, run_id).status = "done"
            other.commit()
        assert runs.resume_run(db, run).status == "done"
    assert submitted == []


def test_resume_route_answers_409_when_another_run_starts_in_between(file_engine, submitted, monkeypatch):
    from app.db.session import get_db
    from app.main import app

    run_id, other = _add_run(file_engine), _add_run(file_engine, status="running")
    real_active_run, asked = runs.active_run, []

    def active_run(db, symbol):  # the route's own look comes just before the other run starts
        asked.append(symbol)
        return None if len(asked) == 1 else real_active_run(db, symbol)

    monkeypatch.setattr(runs, "active_run", active_run)

    def _override():
        with _session(file_engine) as db:
            yield db

    app.dependency_overrides[get_db] = _override
    try:
        response = TestClient(app).post(f"/api/analiza/AVGO/run/resume?id={run_id}")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 409
    assert response.json() == {"status": "busy", "error": "An analysis for this symbol is already running."}
    assert submitted == [] and _statuses(file_engine) == {run_id: "failed", other: "running"}


# ── The guard ────────────────────────────────────────────────────────────────

class _GuardedDict(dict):
    """Records every access made without holding the queue's guard."""

    def __init__(self, guard, name, unguarded):
        super().__init__()
        self._check = lambda op: None if guard.locked() else unguarded.append(f"{name}.{op}")


def _checked(op):
    def method(self, *args, **kwargs):
        self._check(op)
        return getattr(dict, op)(self, *args, **kwargs)

    return method


for _op in ("get", "items", "keys", "values", "pop", "setdefault", "__getitem__", "__setitem__", "__delitem__",
            "__contains__", "__iter__", "__len__"):
    setattr(_GuardedDict, _op, _checked(_op))


def test_every_access_to_the_queue_dictionaries_holds_the_guard(file_engine, queue, monkeypatch):
    unguarded: list[str] = []
    for name in ("_contexts", "_cancel", "_binds"):
        setattr(queue, name, _GuardedDict(queue._guard, name, unguarded))
    db_under_guard: list[str] = []
    real_session_for = runs._session_for

    def session_for(bind):
        if queue._guard.locked():  # one thread here: locked means held around the database work
            db_under_guard.append("session opened")
        return real_session_for(bind)

    monkeypatch.setattr(runs, "_session_for", session_for)
    seen = {}

    def fake_generate(symbol, settings, cached_research=None, options=None, progress=None):
        seen.update(live=queue.live(progress.run_id), executing=queue.is_executing(progress.run_id),
                    cancelled=queue.cancel(progress.run_id, file_engine))
        queue.shutdown()
        progress.check()

    monkeypatch.setattr(builder, "generate_analysis", fake_generate)
    with _session(file_engine) as db:
        run_id = runs.start_run(db, "AVGO").id
    assert seen["live"] is not None and seen["executing"] is True and seen["cancelled"] == "cancelling"
    assert _statuses(file_engine) == {run_id: "interrupted"}
    assert queue.live(run_id) is None and queue.is_executing(run_id) is False
    assert unguarded == [] and db_under_guard == []


def test_a_run_resumed_while_the_old_attempt_ends_keeps_its_cancel_event(file_engine, queue, monkeypatch):
    """The old attempt's clean-up must not drop the cancel event the resumed attempt was given."""
    run_id = _add_run(file_engine, status="queued")
    resubmitted = threading.Event()

    def fake_generate(symbol, settings, cached_research=None, options=None, progress=None):
        with queue._guard:  # what submit() does for the resumed attempt
            queue._cancel[run_id] = resubmitted
        raise RuntimeError("LM Studio crashed")

    monkeypatch.setattr(builder, "generate_analysis", fake_generate)
    queue.submit(run_id, file_engine)
    assert queue._cancel.get(run_id) is resubmitted


def test_a_run_cancelled_while_queued_leaves_nothing_behind(file_engine, queue):
    queue.submit(_add_run(file_engine, status="cancelled"), file_engine)  # the worker finds it not queued any more
    assert queue._cancel == {} and queue._contexts == {}


def test_polling_and_cancelling_while_the_worker_runs(file_engine, monkeypatch):
    """The real worker thread, with pollers and cancels from other threads: nothing raises, every run ends."""
    q = runs.RunQueue(settings_factory=lambda: Settings(_env_file=None))
    monkeypatch.setattr(runs, "QUEUE", q)

    def fake_generate(symbol, settings, cached_research=None, options=None, progress=None):
        progress.check()
        return {"symbol": symbol, "report": {"summary": "ok"}}

    monkeypatch.setattr(builder, "generate_analysis", fake_generate)
    ids = [_add_run(file_engine, f"SYM{i}", "queued") for i in range(12)]
    stop = threading.Event()

    def poll(barrier):
        barrier.wait()
        while not stop.is_set():
            for run_id in ids:
                q.live(run_id)
                q.is_executing(run_id)

    def submit_and_cancel(barrier):
        barrier.wait()
        try:
            for run_id in ids:
                q.submit(run_id, file_engine)
            for run_id in ids[::3]:
                q.cancel(run_id, file_engine)
            q._queue.put(None)  # the worker ends after the last run
            q._thread.join(JOIN_SECONDS)
        finally:
            stop.set()

    outcomes = _at_once([poll, poll, submit_and_cancel])
    assert outcomes == [None, None, None]
    assert not q._thread.is_alive() and q._contexts == {}
    assert set(_statuses(file_engine).values()) <= {"done", "cancelled"}
