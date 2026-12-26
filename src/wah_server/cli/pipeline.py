"""CLI: pipeline export / import (dev-docs/03 Pipeline config import/export)."""

import argparse
from pathlib import Path
from typing import Any

from wah_server.cli.accounts import cli_actor, require_current_schema
from wah_server.db.engine import transaction
from wah_server.services.pipeline_config.importer import run_import
from wah_server.services.pipeline_config.yaml_io import export_yaml, parse_yaml


def add_commands(sub: Any) -> None:
    commands = sub.add_parser("pipeline", help="export or import the pipeline config (YAML)")
    pipeline_sub = commands.add_subparsers(dest="pipeline_command", required=True)
    pipeline_sub.add_parser(
        "export", help="print asset types, roots, fields, global path templates and rules"
    ).set_defaults(run=export)
    p = pipeline_sub.add_parser("import", help="apply a config file (idempotent, never deletes)")
    p.add_argument("file", type=Path)
    p.add_argument("--dry-run", action="store_true", help="show the changes, apply nothing")
    p.add_argument(
        "--archive-missing", action="store_true", help="archive what the file leaves out"
    )
    p.set_defaults(run=import_file)


def export(_: argparse.Namespace) -> int:
    require_current_schema()
    with transaction(write=False) as db:
        print(export_yaml(db), end="")
    return 0


def import_file(args: argparse.Namespace) -> int:
    require_current_schema()
    config = parse_yaml(args.file.read_text(encoding="utf-8"))
    changes = run_import(
        cli_actor("pipeline-import"), config, dry_run=args.dry_run, archive=args.archive_missing
    )
    for line in changes:
        print(line)
    if not changes:
        print("No changes.")
    elif args.dry_run:
        print(f"Dry run: {len(changes)} change(s), nothing applied.")
    return 0
