"""CLI: backup run/list/prune and restore (dev-docs/06)."""

import argparse
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from wah_server.backup import manifest, restore, runner
from wah_server.backup.files import BackupError
from wah_server.cli.accounts import cli_actor, require_service_user
from wah_server.config import get_settings
from wah_server.db.engine import transaction
from wah_server.db.lock import LockHeldError
from wah_server.services import audit

log = logging.getLogger(__name__)


def add_commands(sub: Any) -> None:
    backup = sub.add_parser("backup", help="back up the database").add_subparsers(
        dest="backup_command", required=True
    )
    p = backup.add_parser("run", help="take a backup now")
    p.add_argument("--kind", choices=["hourly", "pre_migration", "manual"], default="manual")
    p.set_defaults(run=run)
    backup.add_parser("list", help="list backups in the manifest").set_defaults(run=list_backups)
    backup.add_parser("prune", help="apply the retention rules").set_defaults(run=prune)

    p = sub.add_parser("restore", help="restore a backup (stop the server first)")
    p.add_argument("file", type=Path)
    p.add_argument("--test", action="store_true", help="verify only; touch nothing live")
    p.set_defaults(run=restore_cmd)


def _audit(action: str, details: dict[str, Any]) -> None:
    """Best effort: a backup must not fail because the audit write did."""
    try:
        with transaction(write=True) as db:
            ref = audit.EntityRef("backup")
            audit.record(db, cli_actor("backup"), action, ref, audit.Change(after=details))
    except Exception:
        log.exception("Could not write audit entry %s", action)


def run(args: argparse.Namespace) -> int:
    require_service_user()
    try:
        record = runner.run_backup(get_settings(), args.kind)
    except (BackupError, OSError) as exc:
        _audit("backup.failed", {"kind": args.kind, "error": str(exc)})
        print(f"Backup FAILED: {exc}")
        return 1
    _audit("backup.completed", {"file": record.file, "bytes": record.bytes, "kind": record.kind})
    print(f"Backup OK: {record.file} ({record.bytes} bytes, sha256 {record.sha256[:12]}…)")
    return 0


def list_backups(_: argparse.Namespace) -> int:
    for r in manifest.read_manifest(get_settings().backup_dir):
        print(f"{r.created_at}  {r.kind:<13}  {r.bytes:>10}  {r.schema_rev or '-':<12}  {r.file}")
    return 0


def prune(_: argparse.Namespace) -> int:
    removed = runner.prune(get_settings(), datetime.now(UTC))
    print(f"Removed {len(removed)} backup(s).")
    return 0


def _restore_test(file: Path) -> int:
    for table, (in_backup, live) in restore.restore_test(get_settings(), file).items():
        live_text = "-" if live is None else str(live)
        print(f"{table:<20} backup {in_backup:>8}   live {live_text:>8}")
    print("Restore test OK: checksum, integrity and schema verified.")
    _audit("backup.restore_test", {"file": file.name})
    return 0


def restore_cmd(args: argparse.Namespace) -> int:
    require_service_user()
    settings = get_settings()
    try:
        if args.test:
            return _restore_test(args.file)
        previous = restore.restore_live(settings, args.file)
    except (BackupError, LockHeldError) as exc:
        print(f"Restore FAILED: {exc}")
        return 1
    _audit("restore.completed", {"file": args.file.name, "previous_db": str(previous)})
    print(f"Restored {args.file.name}. Previous database kept in {previous}. Start the server.")
    return 0
