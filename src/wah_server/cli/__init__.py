"""`wah-server` command line: admin tasks run on the server Mac itself."""

import argparse
import logging
import sys
from collections.abc import Callable

from wah_server import __version__
from wah_server.cli import accounts, backups, checks, clips, dev_seed, pipeline, schema, software
from wah_server.errors import AppError

Command = Callable[[argparse.Namespace], int]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="wah-server", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("create-admin", help="create the first admin (prompts for a password)")
    p.add_argument("--username", required=True)
    p.add_argument("--display-name")
    p.set_defaults(run=accounts.create_admin)

    p = sub.add_parser("reset-password", help="emergency: print a temporary password for a user")
    p.add_argument("username")
    p.set_defaults(run=accounts.reset_password)

    sub.add_parser("migrate", help="upgrade the database to the latest schema").set_defaults(
        run=accounts.migrate
    )
    backups.add_commands(sub)
    software.add_commands(sub)
    pipeline.add_commands(sub)
    schema.add_commands(sub)
    clips.add_commands(sub)
    dev_seed.add_commands(sub)
    sub.add_parser("selfcheck", help="check the installation").set_defaults(run=checks.selfcheck)

    p = sub.add_parser("serve", help="run the API locally for development")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--reload", action="store_true", help="restart when the code changes")
    p.set_defaults(run=accounts.serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = build_parser().parse_args(argv)
    run: Command = args.run
    try:
        return run(args)
    except AppError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
