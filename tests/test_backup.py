"""Daily database backup (OPS-04): one copy per day, rotation of the automatic copies only."""

from datetime import date

from sqlalchemy import create_engine, text

from app.services.backup import backup_database


def test_backup_writes_one_copy_per_day_and_rotates(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'live.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE t (x INTEGER)"))
        conn.execute(text("INSERT INTO t VALUES (42)"))
    folder = tmp_path / "backups"
    folder.mkdir()
    (folder / "app_before_refactor.db").write_bytes(b"manual")  # a hand-made backup: never touched
    for day in range(1, 5):
        result = backup_database(engine, folder, keep=2, today=date(2026, 11, day))
        assert result["created"] is True
    assert backup_database(engine, folder, keep=2, today=date(2026, 11, 4))["created"] is False  # once per day
    names = sorted(p.name for p in folder.iterdir())
    assert names == ["app_auto_2026-11-03.db", "app_auto_2026-11-04.db", "app_before_refactor.db"]
    copy = create_engine(f"sqlite:///{folder / 'app_auto_2026-11-04.db'}")
    with copy.connect() as conn:
        assert conn.execute(text("SELECT x FROM t")).scalar() == 42


def test_a_named_backup_is_always_new_and_rotates_nothing(tmp_path):
    """The copy made before a migration: today's automatic copy may be hours old, so it does not count."""
    engine = create_engine(f"sqlite:///{tmp_path / 'live.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE t (x INTEGER)"))
    folder = tmp_path / "backups"
    for day in range(1, 4):
        backup_database(engine, folder, keep=0, today=date(2026, 11, day))
    result = backup_database(engine, folder, keep=1, today=date(2026, 11, 3), name="app_before_upgrade_1.db")
    engine.dispose()
    assert result["created"] is True and result["file"] == "app_before_upgrade_1.db" and result["removed"] == []
    assert len(list(folder.glob("app_auto_*.db"))) == 3 and (folder / "app_before_upgrade_1.db").exists()


def test_backup_skips_memory_databases():
    assert "skipped" in backup_database(create_engine("sqlite://"), __import__("pathlib").Path("."), keep=7)
