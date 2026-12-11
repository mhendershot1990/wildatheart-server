"""Backups over HTTP: list recent ones, and run a manual one in the background (dev-docs/06)."""

import logging
import threading
from typing import Any

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.backup import manifest, runner
from wah_server.backup.manifest import BackupRecord
from wah_server.config import Settings
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.services import audit

log = logging.getLogger(__name__)

# Held from the request until the background backup finishes. In-process only: the hourly
# launchd job is a separate process and is not blocked by it.
backup_running = threading.Lock()


def recent_backups(settings: Settings, limit: int) -> list[BackupRecord]:
    """The newest `limit` backups in the manifest, newest first."""
    records = manifest.read_manifest(settings.backup_dir)
    return sorted(records, key=lambda r: r.created, reverse=True)[:limit]


def request_backup(db: Session, actor: Actor) -> None:
    """Audit a manual backup request and claim the backup slot; 409 if one is running."""
    ref = audit.EntityRef("backup")
    audit.record(db, actor, "backup.requested", ref, audit.Change(after={"kind": "manual"}))
    db.flush()  # surface a failed write before claiming the slot
    if not backup_running.acquire(blocking=False):
        raise AppError(409, "backup_running", "A backup is already running.")


def run_requested_backup(settings: Settings, actor: Actor) -> None:
    """Background task: run the backup claimed by request_backup, audit it, free the slot."""
    try:
        _run_and_audit(settings, actor)
    finally:
        backup_running.release()


def _run_and_audit(settings: Settings, actor: Actor) -> None:
    try:
        record = runner.run_backup(settings, "manual")
    except Exception as exc:  # any failure is reported in backup state, the log and audit
        log.exception("Manual backup failed")
        _audit_result(actor, "backup.failed", {"kind": "manual", "error": str(exc)})
        return
    details = {"file": record.file, "bytes": record.bytes, "kind": record.kind}
    _audit_result(actor, "backup.completed", details)


def _audit_result(actor: Actor, action: str, details: dict[str, Any]) -> None:
    """Best effort, in its own transaction: the backup itself already happened (or failed)."""
    try:
        with transaction(write=True) as db:
            audit.record(db, actor, action, audit.EntityRef("backup"), audit.Change(after=details))
    except Exception:
        log.exception("Could not write audit entry %s", action)
