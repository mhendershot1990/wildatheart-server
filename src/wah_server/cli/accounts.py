"""CLI: first admin, emergency password reset, migrations, local dev server."""

import argparse
import getpass
import sys
from pathlib import Path

from sqlalchemy import select

from wah_server.auth.principal import Actor
from wah_server.config import get_settings
from wah_server.db.engine import transaction
from wah_server.db.migrate import current_revision, head_revision, upgrade_to_head
from wah_server.errors import AppError
from wah_server.models import ADMIN_ROLE, User
from wah_server.schemas.users import UserCreate
from wah_server.services import users


def require_service_user() -> None:
    """In production these commands must run as the service user (dev-docs/05 First admin)."""
    expected = get_settings().service_user
    if expected and getpass.getuser() != expected:
        raise AppError(
            1, "wrong_user", f"Run this as {expected}: sudo -u {expected} wah-server ..."
        )


def require_current_schema() -> None:
    if current_revision() != head_revision():
        raise AppError(
            1, "not_migrated", "Database schema is not current. Run `wah-server migrate`."
        )


def cli_actor(command: str) -> Actor:
    return Actor(label=f"system:cli:{command}:{getpass.getuser()}")


def _prompt_new_password() -> str:
    first = getpass.getpass("New admin password (min 14 characters): ")
    if first != getpass.getpass("Repeat password: "):
        raise AppError(1, "mismatch", "Passwords do not match.")
    return first


def create_admin(args: argparse.Namespace) -> int:
    require_service_user()
    require_current_schema()
    data = UserCreate(
        username=args.username,
        display_name=args.display_name or args.username,
        role=ADMIN_ROLE,
        password=_prompt_new_password(),
    )
    with transaction(write=True) as db:
        user = users.create_user(db, cli_actor("create-admin"), data, "bootstrap.admin_created")
    print(f"Admin {user.username} created. They must change the password at first login.")
    return 0


def reset_password(args: argparse.Namespace) -> int:
    require_service_user()
    require_current_schema()
    with transaction(write=True) as db:
        uuid = db.scalar(select(User.uuid).where(User.username == args.username.lower()))
        if uuid is None:
            raise AppError(1, "not_found", f"No user named {args.username}.")
        user, temporary = users.reset_password(db, cli_actor("reset-password"), uuid)
    print(f"Temporary password for {user.username}: {temporary}")
    print("It must be changed at next login. All their sessions were logged out.")
    return 0


def migrate(_: argparse.Namespace) -> int:
    require_service_user()
    upgrade_to_head()
    print(f"Schema at {current_revision()}")
    return 0


def serve(args: argparse.Namespace) -> int:
    import uvicorn

    if get_settings().env == "production":
        print("`serve` is for development; production runs under launchd.", file=sys.stderr)
        return 1
    # --reload restarts on any change under src/, including templates and CSS.
    source = str(Path(__file__).resolve().parents[1])
    uvicorn.run(
        "wah_server.app:create_app",
        factory=True,
        host="127.0.0.1",
        port=args.port,
        reload=args.reload,
        reload_dirs=[source] if args.reload else None,
        reload_includes=["*.py", "*.html", "*.css"] if args.reload else None,
    )
    return 0
