"""CLI: `wah-server schema check|load FILE` (dev-docs/17 Changing the schema)."""

import argparse
from pathlib import Path
from typing import Any

from wah_server.backup.files import BackupError
from wah_server.backup.runner import run_backup
from wah_server.cli.accounts import cli_actor, require_current_schema, require_service_user
from wah_server.config import get_settings
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.services.catalog.schema_load import check_schema, load_schema


def add_commands(sub: Any) -> None:
    commands = sub.add_parser("schema", help="the studio's schema.yml: types, relations, paths")
    schema_sub = commands.add_subparsers(dest="schema_command", required=True)
    p = schema_sub.add_parser("check", help="show what a schema.yml would change")
    p.add_argument("file", type=Path)
    p.set_defaults(run=check)
    p = schema_sub.add_parser("load", help="back up the database and start using a schema.yml")
    p.add_argument("file", type=Path)
    p.set_defaults(run=load)


def check(args: argparse.Namespace) -> int:
    _show_changes(args.file)
    return 0


def load(args: argparse.Namespace) -> int:
    if not _show_changes(args.file):
        return 0
    try:
        backup = run_backup(get_settings(), "manual")
    except (BackupError, OSError) as error:
        message = f"The schema wasn't loaded: the database couldn't be backed up ({error})."
        raise AppError(1, "backup_failed", message) from error
    with transaction(write=True) as db:
        load_schema(db, cli_actor("schema-load"), args.file.read_text(encoding="utf-8"))
    print(f"Loaded. The backup from before is {backup.file}.")
    return 0


def _show_changes(file: Path) -> bool:
    require_service_user()
    require_current_schema()
    with transaction(write=False) as db:
        lines = check_schema(db, file.read_text(encoding="utf-8")).lines
    print("This changes:" if lines else "No changes.")
    for line in lines:
        print(f"  {line}")
    return bool(lines)
