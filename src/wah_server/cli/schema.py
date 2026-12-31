"""CLI: `wah-server schema load FILE` (dev-docs/17 Changing the schema)."""

import argparse
from pathlib import Path
from typing import Any

from wah_server.cli.accounts import cli_actor, require_current_schema
from wah_server.db.engine import transaction
from wah_server.services.catalog.schema_store import load_schema


def add_commands(sub: Any) -> None:
    commands = sub.add_parser("schema", help="the studio's schema.yml: types, relations, paths")
    schema_sub = commands.add_subparsers(dest="schema_command", required=True)
    p = schema_sub.add_parser("load", help="check a schema.yml and start using it")
    p.add_argument("file", type=Path)
    p.set_defaults(run=load)


def load(args: argparse.Namespace) -> int:
    require_current_schema()
    text = args.file.read_text(encoding="utf-8")
    with transaction(write=True) as db:
        schema = load_schema(db, cli_actor("schema-load"), text)
    print(f"Loaded {len(schema.types)} types and {len(schema.locations)} locations.")
    return 0
