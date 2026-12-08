"""Restoring backups (dev-docs/06 Restore runbook). Restore is CLI-only, never over HTTP."""

import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from wah_server.backup import files, manifest
from wah_server.config import Settings
from wah_server.db.engine import dispose_engine
from wah_server.db.lock import ServerLock
from wah_server.db.migrate import head_revision, known_revisions, upgrade_to_head


@dataclass(frozen=True)
class Prepared:
    path: Path  # the decompressed, verified database
    schema_rev: str | None


def prepare(settings: Settings, backup_file: Path, workdir: Path) -> Prepared:
    """Check the backup's checksum and integrity in a work folder. Touches nothing live."""
    record = manifest.find_record(settings.backup_dir, backup_file)
    if record is None:
        raise files.BackupError(f"{backup_file.name} is not in the backup manifest")
    if files.sha256_file(backup_file) != record.sha256:
        raise files.BackupError("checksum does not match the manifest; the file is damaged")
    target = workdir / "restore.db"
    files.decompress(backup_file, target)
    revision = files.verify_database(target)
    if revision is not None and revision not in known_revisions():
        raise files.BackupError(
            f"backup schema {revision} is newer than this release; deploy the matching release"
        )
    return Prepared(path=target, schema_rev=revision)


def restore_test(settings: Settings, backup_file: Path) -> dict[str, tuple[int, int | None]]:
    """Verify a backup and compare its row counts with the live DB: {table: (backup, live)}."""
    with tempfile.TemporaryDirectory() as tmp:
        prepared = prepare(settings, backup_file, Path(tmp))
        backup_counts = files.table_counts(prepared.path)
    live = files.table_counts(settings.db_path) if settings.db_path.exists() else {}
    return {table: (count, live.get(table)) for table, count in sorted(backup_counts.items())}


def restore_live(settings: Settings, backup_file: Path) -> Path:
    """Swap the backup in as the live DB. Refuses while the server holds its lock.

    Returns the folder the previous database was moved to (it is never deleted).
    """
    dispose_engine()
    with ServerLock(settings.db_path), tempfile.TemporaryDirectory(dir=settings.data_dir) as tmp:
        prepared = prepare(settings, backup_file, Path(tmp))
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        previous = settings.data_dir / f"pre-restore-{stamp}"
        previous.mkdir(mode=0o700)
        for suffix in ("", "-wal", "-shm"):
            current = settings.db_path.with_name(settings.db_path.name + suffix)
            if current.exists():
                current.replace(previous / current.name)
        prepared.path.replace(settings.db_path)
        Path(settings.db_path).chmod(0o600)
        if prepared.schema_rev != head_revision():
            upgrade_to_head()
    dispose_engine()
    return previous
