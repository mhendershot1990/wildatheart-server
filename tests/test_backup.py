"""Backup, retention, restore (dev-docs/06)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from tests.conftest import make_user
from wah_server.backup import files, manifest, restore, runner
from wah_server.backup.manifest import BackupRecord
from wah_server.backup.retention import files_to_keep
from wah_server.backup.state import read_state
from wah_server.config import get_settings
from wah_server.db.engine import transaction
from wah_server.db.lock import LockHeldError, ServerLock
from wah_server.models import User


def _usernames() -> list[str]:
    with transaction(write=False) as db:
        return sorted(db.scalars(select(User.username)))


def _backup_path(record: BackupRecord) -> Path:
    return get_settings().backup_dir / record.file


def test_backup_writes_verified_file_manifest_and_state() -> None:
    make_user("dana")
    record = runner.run_backup(get_settings(), "manual")
    assert files.sha256_file(_backup_path(record)) == record.sha256
    assert manifest.read_manifest(get_settings().backup_dir) == [record]
    state = read_state(get_settings().backup_state_path)
    assert state.last_ok is True and state.last_file == record.file
    assert not list(get_settings().backup_staging_dir.glob("wah-*"))  # nothing left pending


def test_unreachable_nas_keeps_backup_pending_then_pushes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def nas_down(*_: object) -> None:
        raise OSError("NAS unreachable")

    with monkeypatch.context() as m:
        m.setattr(files, "copy_verified", nas_down)
        with pytest.raises(OSError, match="NAS unreachable"):
            runner.run_backup(get_settings())
    assert read_state(get_settings().backup_state_path).last_ok is False
    runner.run_backup(get_settings())
    assert len(manifest.read_manifest(get_settings().backup_dir)) == 2


def test_restore_test_reports_counts_and_detects_damage() -> None:
    make_user("dana")
    record = runner.run_backup(get_settings(), "manual")
    counts = restore.restore_test(get_settings(), _backup_path(record))
    assert counts["users"] == (1, 1)
    with _backup_path(record).open("ab") as f:
        f.write(b"corruption")
    with pytest.raises(files.BackupError, match="checksum"):
        restore.restore_test(get_settings(), _backup_path(record))


def test_only_one_backup_runs_at_a_time() -> None:
    with (
        runner.exclusive(get_settings()),
        pytest.raises(files.BackupError, match="already running"),
    ):
        runner.run_backup(get_settings(), "manual")
    runner.run_backup(get_settings(), "manual")  # free again afterwards


def test_restore_refuses_while_server_holds_the_lock() -> None:
    record = runner.run_backup(get_settings(), "manual")
    with ServerLock(get_settings().db_path), pytest.raises(LockHeldError):
        restore.restore_live(get_settings(), _backup_path(record))


def test_restore_replaces_live_db_and_keeps_the_old_one() -> None:
    make_user("dana")
    record = runner.run_backup(get_settings(), "manual")
    make_user("written-after-backup")
    previous = restore.restore_live(get_settings(), _backup_path(record))
    assert _usernames() == ["dana"]
    assert (previous / "wah.db").exists()


def _record(created: datetime, kind: str = "hourly") -> BackupRecord:
    return BackupRecord(
        file=f"{created:%Y%m%d%H}.db.zst",
        sha256="x",
        bytes=1,
        schema_rev="r",
        server_version="0",
        created_at=created.isoformat(),
        kind=kind,  # type: ignore[arg-type]
    )


def test_retention_rules() -> None:
    now = datetime(2026, 12, 7, 12, tzinfo=UTC)
    hourly = [_record(now - timedelta(hours=h)) for h in range(24 * 400)]
    manual = _record(now - timedelta(days=500, hours=1), "manual")
    old_migration = _record(now - timedelta(days=95, minutes=30), "pre_migration")
    keep = files_to_keep([*hourly, manual, old_migration], now)
    assert {r.file for r in hourly[:48]} <= keep
    assert manual.file in keep
    assert hourly[24 * 200].file not in keep  # mid-afternoon, 200 days ago: no rule keeps it
    assert len(keep) < 48 + 30 + 12 + 12 + 2
