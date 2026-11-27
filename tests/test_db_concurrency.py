"""SQLite integrity and concurrency (WP-01, defect F-04): connection pragmas, foreign keys, the job lock in
settings_kv taken atomically (BEGIN IMMEDIATE), recovery of a lock left by a dead process, short job sessions.

Every test runs on its own database file under tmp_path; data/app.db is never opened."""

from __future__ import annotations

import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import kv
from app.db import session as db_module
from app.db.base import Base
from app.db.models import SocialPost, Ticker, TickerMention
from app.tasks import jobs


@pytest.fixture()
def file_engine(tmp_path):
    engine = db_module.make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


def _dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


# ── Pragmas and foreign keys ─────────────────────────────────────────────────

def test_connection_pragmas(file_engine):
    with file_engine.connect() as conn:
        pragma = lambda name: conn.exec_driver_sql(f"PRAGMA {name}").scalar()  # noqa: E731
        assert pragma("foreign_keys") == 1
        assert pragma("busy_timeout") == 30000
        assert pragma("journal_mode") == "wal"
        assert pragma("synchronous") == 1  # NORMAL
        assert pragma("cache_size") == -64000
        assert pragma("temp_store") == 2  # MEMORY


def test_the_app_engine_uses_the_same_connection_hook():
    # checked on the listener only: connecting would open data/app.db
    assert event.contains(db_module.engine, "connect", db_module.configure_sqlite_connection)


def test_foreign_keys_are_enforced(file_engine):
    with Session(file_engine) as db:
        db.add(SocialPost(source_id="t3_a", source="reddit", title="x", url="u", permalink="p"))
        db.add(TickerMention(symbol="NOPE", post_source_id="t3_a", source="reddit", source_type="post"))
        with pytest.raises(IntegrityError):
            db.commit()


def test_init_db_creates_the_new_indexes_on_an_existing_table(file_engine):
    with file_engine.begin() as conn:  # an old database: the table without the WP-01 index
        conn.exec_driver_sql("DROP INDEX IF EXISTS ix_score_snapshots_ts")
    assert "ix_score_snapshots_ts" in db_module.add_missing_indexes(file_engine)
    names = {ix["name"] for ix in inspect(file_engine).get_indexes("score_snapshots")}
    assert "ix_score_snapshots_ts" in names
    assert db_module.add_missing_indexes(file_engine) == []  # idempotent


def test_begin_immediate_rolls_back_on_error(file_engine):
    with pytest.raises(RuntimeError):
        with Session(file_engine) as db, db_module.begin_immediate(db):
            kv.set_json(db, "k", 1)
            db.flush()
            raise RuntimeError("boom")
    with Session(file_engine) as db:
        assert kv.get_json(db, "k") is None


# ── The job lock ─────────────────────────────────────────────────────────────

def test_kv_lock_exactly_one_thread_wins(file_engine, monkeypatch):
    real_get = kv.get_json

    def slow_get(db, key, default=None):  # widens the read → write window the old code raced in
        value = real_get(db, key, default)
        time.sleep(0.05)
        return value

    monkeypatch.setattr(kv, "get_json", slow_get)
    barrier = threading.Barrier(8)
    results: list[bool] = []
    errors: list[BaseException] = []

    def worker():
        barrier.wait()
        try:
            results.append(jobs._acquire_kv_lock(file_engine, "reddit", 600))
        except BaseException as exc:  # noqa: BLE001 - any error fails the test
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert errors == []
    assert sorted(results) == [False] * 7 + [True]


def test_kv_lock_records_the_owner(file_engine):
    assert jobs._acquire_kv_lock(file_engine, "ranking", 600)
    with Session(file_engine) as db:
        payload = kv.get_json(db, "job_lock:ranking")
    assert payload["pid"] == __import__("os").getpid()
    assert payload["host"] == socket.gethostname()
    assert datetime.fromisoformat(payload["expires_at"]) > _now()
    assert "started_at" in payload


def _write_lock(engine, **payload):
    with Session(engine) as db:
        kv.set_json(db, "job_lock:g", {"expires_at": (_now() + timedelta(hours=1)).isoformat(), **payload})
        db.commit()


def test_lock_left_by_a_dead_process_is_taken_over_at_once(file_engine):
    _write_lock(file_engine, pid=_dead_pid(), host=socket.gethostname(), started_at=_now().isoformat())
    assert jobs._acquire_kv_lock(file_engine, "g", 600) is True


def test_lock_of_a_live_process_is_respected(file_engine):
    import os

    _write_lock(file_engine, pid=os.getppid(), host=socket.gethostname(), started_at=_now().isoformat())
    assert jobs._acquire_kv_lock(file_engine, "g", 600) is False


def test_lock_from_another_host_waits_for_its_expiry(file_engine):
    _write_lock(file_engine, pid=_dead_pid(), host="another-machine", started_at=_now().isoformat())
    assert jobs._acquire_kv_lock(file_engine, "g", 600) is False


def test_legacy_lock_without_owner_waits_for_its_expiry(file_engine):
    _write_lock(file_engine)
    assert jobs._acquire_kv_lock(file_engine, "g", 600) is False
    with Session(file_engine) as db:
        kv.set_json(db, "job_lock:g", {"expires_at": (_now() - timedelta(seconds=1)).isoformat()})
        db.commit()
    assert jobs._acquire_kv_lock(file_engine, "g", 600) is True


def test_pid_alive():
    import os

    assert jobs.pid_alive(os.getpid()) is True
    assert jobs.pid_alive(_dead_pid()) is False
    assert jobs.pid_alive(0) is False


# ── run_job: short sessions around the job ───────────────────────────────────

def _register(monkeypatch, fn):
    spec = jobs.JobSpec("probe", fn, "probe", 600, "test job")
    monkeypatch.setitem(jobs.JOBS, "probe", spec)
    monkeypatch.setitem(jobs._process_locks, "probe", threading.Lock())


def test_run_job_lock_is_committed_before_the_job_and_released_after(file_engine, monkeypatch):
    seen = {}

    def probe(db, settings):
        with Session(file_engine) as other:  # another connection sees the committed lock
            seen["lock"] = kv.get_json(other, "job_lock:probe")
        db.add(Ticker(symbol="MU"))
        return {"ok": 1}

    _register(monkeypatch, probe)
    result = jobs.run_job("probe", bind=file_engine)
    assert result["status"] == "ok" and result["stats"] == {"ok": 1}
    assert seen["lock"]["pid"] == __import__("os").getpid()
    with Session(file_engine) as db:
        assert kv.get_json(db, "job_lock:probe") is None
        assert kv.get_json(db, "job_last:probe")["status"] == "ok"
        assert db.get(Ticker, "MU") is not None  # the job's own session was committed


def test_run_job_failure_releases_the_lock_and_rolls_back(file_engine, monkeypatch):
    def probe(db, settings):
        db.add(Ticker(symbol="MU"))
        db.flush()
        raise RuntimeError("feed down")

    _register(monkeypatch, probe)
    result = jobs.run_job("probe", bind=file_engine)
    assert result["status"] == "error" and "feed down" in result["error"]
    with Session(file_engine) as db:
        assert kv.get_json(db, "job_lock:probe") is None
        assert kv.get_json(db, "job_last:probe")["status"] == "error"
        assert db.get(Ticker, "MU") is None


def test_run_job_skips_when_another_process_holds_the_lock(file_engine, monkeypatch):
    import os

    _register(monkeypatch, lambda db, settings: {})
    with Session(file_engine) as db:
        kv.set_json(db, "job_lock:probe", {"expires_at": (_now() + timedelta(hours=1)).isoformat(),
                                           "pid": os.getppid(), "host": socket.gethostname()})
        db.commit()
    assert jobs.run_job("probe", bind=file_engine) == {"status": "skipped", "reason": "locked"}
    with Session(file_engine) as db:  # someone else's lock is left alone
        assert kv.get_json(db, "job_lock:probe")["pid"] == os.getppid()


def test_release_leaves_a_lock_taken_over_by_someone_else(file_engine):
    assert jobs._acquire_kv_lock(file_engine, "g", 600)
    _write_lock(file_engine, pid=12345, host="another-machine", token="other")
    jobs._release_kv_lock(file_engine, "g")
    with Session(file_engine) as db:
        assert kv.get_json(db, "job_lock:g")["token"] == "other"


# ── Analysis runs: one active run per symbol ─────────────────────────────────

def test_start_run_twice_at_once_queues_one_run(file_engine, monkeypatch):
    from sqlalchemy import func, select

    from app.db.models import AnalysisRun
    from app.services.analysis import runs

    monkeypatch.setattr(runs.QUEUE, "submit", lambda run_id, bind=None: None)  # queue only, run nothing
    real_active = runs.active_run

    def slow_active(db, symbol):  # both clicks look before either has written
        found = real_active(db, symbol)
        time.sleep(0.1)
        return found

    monkeypatch.setattr(runs, "active_run", slow_active)
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def click():
        barrier.wait()
        try:
            with Session(file_engine, autoflush=False, expire_on_commit=False) as db:
                runs.start_run(db, "MU")
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=click) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert errors == []
    with Session(file_engine) as db:
        assert db.scalar(select(func.count()).select_from(AnalysisRun)) == 1
