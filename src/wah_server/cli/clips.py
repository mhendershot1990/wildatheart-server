"""CLI: regroup existing rolls' files into clips with the current rules (dev-docs/03)."""

import argparse
from typing import Any

from sqlalchemy import select

from wah_server.cli.accounts import cli_actor, require_current_schema, require_service_user
from wah_server.db.engine import transaction
from wah_server.models import Offload, Project
from wah_server.services.clip_regroup import Regrouped, regroup_roll
from wah_server.services.common import get_by_uuid

SAMPLES = 5


def add_commands(sub: Any) -> None:
    commands = sub.add_parser("clips", help="maintain clips")
    clips_sub = commands.add_subparsers(dest="clips_command", required=True)
    p = clips_sub.add_parser("regroup", help="regroup rolls' files into clips (idempotent)")
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--roll", help="roll uuid")
    target.add_argument("--project", help="project uuid: every roll in it")
    p.set_defaults(run=regroup)


def regroup(args: argparse.Namespace) -> int:
    require_service_user()
    require_current_schema()
    for uuid in _roll_uuids(args):
        with transaction(write=True) as db:
            result = regroup_roll(db, cli_actor("clips-regroup"), uuid)
        _print(result)
    return 0


def _roll_uuids(args: argparse.Namespace) -> list[str]:
    if args.roll:
        return [args.roll]
    with transaction(write=False) as db:
        project = get_by_uuid(db, Project, args.project)
        return list(db.scalars(select(Offload.uuid).where(Offload.project_id == project.id)))


def _print(result: Regrouped) -> None:
    print(
        f"{result.roll} ({result.card_format}): {result.clips_before} -> {result.clips_after}"
        f" clips; {len(result.created)} created, {len(result.removed)} removed,"
        f" {result.rematched} metadata record(s) re-matched"
    )
    if result.created:
        print(f"  new: {', '.join(result.created[:SAMPLES])}")
    if result.kept:
        print(f"  kept (edited or in use, would have vanished): {', '.join(result.kept)}")
