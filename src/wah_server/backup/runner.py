"""`wah-server backup run`: snapshot → verify → compress → copy to NAS → manifest → prune."""

import fcntl
import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path

from wah_server import __version__
from wah_server.backup import files, manifest, retention
from wah_server.backup.manifest import BackupRecord, Kind
from wah_server.backup.state import read_state, write_state
from wah_server.config import Settings

log = logging.getLogger(__name__)
MAX_PENDING = 24


def _stage(settings: Settings, kind: Kind, now: datetime) -> tuple[Path, BackupRecord]:
    """Snapshot, verify and compress into the local staging folder."""
    stamp = f"{now:%Y%m%d-%H%M%S}{now.microsecond // 1000:03d}"  # unique even within a second
    snapshot = settings.backup_staging_dir / f"wah-{stamp}.db"
    files.take_snapshot(settings.db_path, snapshot)
    revision = files.verify_database(snapshot)
    name = f"wah-{stamp}-{(revision or 'none')[:6]}.db.zst"
    staged = settings.backup_staging_dir / name
    files.compress(snapshot, staged)
    snapshot.unlink()
    record = BackupRecord(
        file=f"{now:%Y}/{now:%m}/{name}",
        sha256=files.sha256_file(staged),
        bytes=staged.stat().st_size,
        schema_rev=revision,
        server_version=__version__,
        created_at=now.isoformat(),
        kind=kind,
    )
    staged.with_suffix(".json").write_text(json.dumps(asdict(record)))  # survives a failed push
    return staged, record


def _push(settings: Settings, staged: Path, record: BackupRecord) -> None:
    files.copy_verified(staged, settings.backup_dir / record.file, record.sha256)
    manifest.append_record(settings.backup_dir, record)
    staged.with_suffix(".json").unlink()
    staged.unlink()


def push_pending(settings: Settings) -> None:
    """Send backups that are still waiting in staging (NAS was unreachable), oldest first."""
    for sidecar in sorted(settings.backup_staging_dir.glob("wah-*.db.json")):
        record = BackupRecord(**json.loads(sidecar.read_text()))
        _push(settings, sidecar.with_suffix(".zst"), record)


def prune(settings: Settings, now: datetime) -> list[str]:
    records = manifest.read_manifest(settings.backup_dir)
    keep = retention.files_to_keep(records, now)
    removed = [r.file for r in records if r.file not in keep]
    for name in removed:
        (settings.backup_dir / name).unlink(missing_ok=True)
    manifest.write_manifest(settings.backup_dir, [r for r in records if r.file in keep])
    return removed


@contextmanager
def exclusive(settings: Settings) -> Iterator[None]:
    """One backup at a time across processes (hourly launchd job vs. "Back up now")."""
    settings.backup_staging_dir.mkdir(parents=True, exist_ok=True)
    with (settings.backup_staging_dir / "backup.lock").open("w") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise files.BackupError("another backup is already running") from exc
        yield


def run_backup(settings: Settings, kind: Kind = "hourly") -> BackupRecord:
    with exclusive(settings):
        return _run_backup(settings, kind)


def _run_backup(settings: Settings, kind: Kind) -> BackupRecord:
    now = datetime.now(UTC)
    state = replace(read_state(settings.backup_state_path), last_attempt_at=now.isoformat())
    try:
        staged, record = _stage(settings, kind, now)
        push_pending(settings)
    except Exception as exc:
        write_state(settings.backup_state_path, replace(state, last_ok=False, last_error=str(exc)))
        _limit_pending(settings)
        raise
    write_state(
        settings.backup_state_path,
        replace(
            state,
            last_ok=True,
            last_success_at=now.isoformat(),
            last_file=record.file,
            last_error=None,
        ),
    )
    log.info("Backup %s written (%s bytes) from %s", record.file, record.bytes, staged.name)
    prune(settings, now)
    return record


def _limit_pending(settings: Settings) -> None:
    pending = sorted(settings.backup_staging_dir.glob("wah-*.db.json"))
    for sidecar in pending[:-MAX_PENDING]:
        sidecar.with_suffix(".zst").unlink(missing_ok=True)
        sidecar.unlink()
