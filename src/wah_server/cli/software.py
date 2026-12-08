"""CLI: software set-token / sync / list (dev-docs/07 Software distribution)."""

import getpass
from typing import Any

from wah_server.cli.accounts import cli_actor, require_service_user
from wah_server.config import get_settings
from wah_server.db.engine import transaction
from wah_server.services import software, software_sync


def add_commands(sub: Any) -> None:
    commands = sub.add_parser("software", help="publish launcher/plugin builds to the NAS")
    software_sub = commands.add_subparsers(dest="software_command", required=True)
    software_sub.add_parser(
        "set-token", help="store the read-only GitHub token (prompts; never echoed)"
    ).set_defaults(run=set_token)
    software_sub.add_parser("sync", help="pull new releases onto the NAS").set_defaults(run=sync)
    software_sub.add_parser("list", help="list synced builds").set_defaults(run=list_builds)


def set_token(_: object) -> int:
    require_service_user()
    token = getpass.getpass("GitHub token (read-only Contents on the launcher/plugin repos): ")
    if not token.strip():
        print("No token entered; nothing changed.")
        return 1
    software_sync.store_token(get_settings(), token)
    print(f"Stored in {get_settings().github_token_path} (mode 600).")
    return 0


def sync(_: object) -> int:
    require_service_user()
    report = software_sync.run_sync(get_settings(), cli_actor("software-sync"))
    for line in report.added:
        print(f"added   {line}")
    for line in report.errors:
        print(f"error   {line}")
    if not report.added and not report.errors:
        print("Nothing new.")
    return 1 if report.errors else 0


def list_builds(_: object) -> int:
    with transaction(write=False) as db:
        for row in software.list_releases(db):
            print(
                f"{row.package.value:15} {row.version:12} {row.status.value:10} {row.sha256[:12]}"
            )
    return 0
