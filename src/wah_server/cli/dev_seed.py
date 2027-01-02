"""CLI: `wah-server dev-seed`, a fresh local database ready for testing on one Mac.

Wipes the dev database, migrates, loads a schema.yml and creates an admin, this Mac with a
test folder for each location, and a test project. Development only.
"""

import argparse
import socket
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from uuid import uuid7

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.cli.accounts import cli_actor
from wah_server.config import get_settings
from wah_server.db.engine import dispose_engine, transaction
from wah_server.db.lock import LockHeldError, ServerLock
from wah_server.db.migrate import upgrade_to_head
from wah_server.errors import AppError
from wah_server.models import ADMIN_ROLE, User, WorkstationOS
from wah_server.schemas.admin import WorkstationCreate
from wah_server.schemas.catalog import AssetIn
from wah_server.schemas.users import UserCreate
from wah_server.services import storage_roots, users, workstations
from wah_server.services.catalog.assets import save_asset
from wah_server.services.catalog.schema_load import load_schema
from wah_server.services.catalog.schema_store import current_schema

SCHEMA = Path(__file__).resolve().parents[3] / "examples/schema/events-studio.yml"
DEV_PASSWORD = "wah-dev-seed-password"  # noqa: S105 — printed on purpose, dev only
SERVER_URL = "http://127.0.0.1:8000"
SAFE_PARENT = Path("/tmp").resolve()  # noqa: S108 — only a path check; /private/tmp on macOS


@dataclass(frozen=True)
class SeedRequest:
    username: str
    password: str
    hostname: str
    root: Path  # the locations' test folders go here
    schema: str  # the text of a schema.yml


@dataclass(frozen=True)
class Seeded:
    """Plain values, so they can be printed after the session closes."""

    workstation_uuid: str
    mounts: dict[str, str]  # location -> folder on this Mac
    project: str  # "<location>:<folder>"


def add_commands(sub: Any) -> None:
    p = sub.add_parser(
        "dev-seed", help="development: wipe the DB and seed a ready-to-test local setup"
    )
    p.add_argument("--username", default="marshall")
    p.add_argument("--password", default=DEV_PASSWORD)
    p.add_argument("--root", type=Path, help="the locations' test folders; default: DB folder")
    p.add_argument("--schema", type=Path, default=SCHEMA, help="the schema.yml to load")
    p.add_argument("--force", action="store_true", help="allow a database outside /tmp")
    p.set_defaults(run=dev_seed)


def dev_seed(args: argparse.Namespace) -> int:
    db_path = get_settings().db_path
    check_safe(db_path, force=args.force)
    request = SeedRequest(
        username=args.username,
        password=args.password,
        hostname=socket.gethostname(),
        root=(args.root or db_path.parent).absolute(),
        schema=args.schema.read_text(encoding="utf-8"),
    )
    try:
        with ServerLock(db_path):
            seeded = rebuild(db_path, request)
    except LockHeldError as exc:
        raise AppError(1, "server_running", f"Stop the server first ({exc}).") from exc
    for folder in seeded.mounts.values():
        Path(folder).mkdir(parents=True, exist_ok=True)
    print_summary(db_path, request, seeded)
    return 0


def check_safe(db_path: Path, *, force: bool) -> None:
    """Refuse production, and any database outside /tmp unless --force."""
    if get_settings().env == "production":
        raise AppError(1, "production", "dev-seed never runs in production.")
    if force or db_path.resolve().is_relative_to(SAFE_PARENT):
        return
    raise AppError(
        1,
        "unsafe_db_path",
        f"{db_path} is not under /tmp, so dev-seed won't wipe it. Set "
        "WAH_DB_PATH=/tmp/wah-test/wah.db or pass --force.",
    )


def rebuild(db_path: Path, request: SeedRequest) -> Seeded:
    """Delete the database, migrate, load the schema, create the records."""
    dispose_engine()
    for suffix in ("", "-wal", "-shm"):
        db_path.with_name(db_path.name + suffix).unlink(missing_ok=True)
    upgrade_to_head()
    actor = cli_actor("dev-seed")
    with transaction(write=True) as db:
        load_schema(db, actor, request.schema)
        admin = create_dev_admin(db, actor, request)
        mounts = {root.key: str(request.root / root.key) for root in storage_roots.list_roots(db)}
        station = workstations.create_workstation(
            db,
            actor,
            WorkstationCreate(
                hostname=request.hostname,
                display_name=f"{request.hostname} (dev)",
                os=WorkstationOS.MACOS,
                mounts=mounts,
            ),
        )
        project = create_test_project(db, replace(actor, user_id=admin.id))
        return Seeded(station.uuid, mounts, project)


def create_dev_admin(db: Session, actor: Actor, request: SeedRequest) -> User:
    data = UserCreate(
        username=request.username,
        display_name=request.username,
        role=ADMIN_ROLE,
        password=request.password,
    )
    user = users.create_user(db, actor, data, "bootstrap.admin_created")
    # Dev only: the printed password works straight away (create-admin forces a change).
    user.must_change_password = False
    return user


def create_test_project(db: Session, actor: Actor) -> str:
    """A program and an events project under it; its location and folder."""
    types = current_schema(db).types
    category = {"category": "01_EVENTS"}  # a studio has it on its programs or its projects
    on_program = category if "category" in types["program"].fields else {}
    program = AssetIn(
        id=uuid7(), type="program", name="Test Program", fields={"code": "CAP", **on_program}
    )
    project = AssetIn(
        id=uuid7(),
        type="project",
        belongs_to=program.id,
        name="WAH Test",
        fields={} if on_program else category,
    )
    save_asset(db, actor, program)
    asset, _ = save_asset(db, actor, project)
    return f"{asset.location}:{asset.folder}"


def print_summary(db_path: Path, request: SeedRequest, seeded: Seeded) -> None:
    print(f"Seeded {db_path}")
    print(f"  admin            {request.username} / {request.password}")
    print(f"  workstation      {request.hostname} ({seeded.workstation_uuid})")
    for key, path in seeded.mounts.items():
        print(f"    {key:<14} {path}")
    print(f"  project          {seeded.project}")
    print()
    print("# Start the server:")
    print(f"export WAH_DB_PATH={db_path}")
    print("uv run wah-server serve")
    print()
    print("# For Relay and the Resolve plugin:")
    print(f"export WAH_SERVER_URL={SERVER_URL}")
    print(f"export WAH_WORKSTATION_ID={seeded.workstation_uuid}")
    print(f"export WAH_ADMIN_USER={request.username}")
    print(f"export WAH_ADMIN_PASSWORD={request.password}")
