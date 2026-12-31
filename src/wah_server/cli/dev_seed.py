"""CLI: `wah-server dev-seed`, a fresh local database ready for testing on one Mac.

Wipes the dev database, migrates, imports the example playbook and creates an admin, this
Mac as a workstation with test mounts, a test project with its folders, and API keys
(dev-docs/12 Local test plan, tool T4). Development only.
"""

import argparse
import json
import socket
from pathlib import Path
from typing import Any

from wah_server.cli.accounts import cli_actor
from wah_server.cli.dev_seed_records import (
    PROJECT_CODE,
    PROJECT_NAME,
    Seeded,
    SeedRequest,
    mount_folders,
    seed_records,
)
from wah_server.config import get_settings
from wah_server.db.engine import dispose_engine, transaction
from wah_server.db.lock import LockHeldError, ServerLock
from wah_server.db.migrate import upgrade_to_head
from wah_server.errors import AppError
from wah_server.services.catalog.schema_store import load_schema
from wah_server.services.pipeline_config.importer import run_import
from wah_server.services.pipeline_config.yaml_io import parse_yaml

EXAMPLES = Path(__file__).resolve().parents[3] / "examples"
PLAYBOOK = EXAMPLES / "pipeline/wah-playbook-v1.yaml"
SCHEMA = EXAMPLES / "schema/events-studio.yml"
DEV_PASSWORD = "wah-dev-seed-password"  # noqa: S105 — printed on purpose, dev only
SERVER_URL = "http://127.0.0.1:8000"
SAFE_PARENT = Path("/tmp").resolve()  # noqa: S108 — only a path check; /private/tmp on macOS


def add_commands(sub: Any) -> None:
    p = sub.add_parser(
        "dev-seed", help="development: wipe the DB and seed a ready-to-test local setup"
    )
    p.add_argument("--username", default="marshall")
    p.add_argument("--password", default=DEV_PASSWORD)
    p.add_argument(
        "--root", type=Path, help="test folders (NAS, LUCID, ARCHIVE) go here; default: DB folder"
    )
    p.add_argument("--schema", type=Path, default=SCHEMA, help="the schema.yml to load")
    p.add_argument("--force", action="store_true", help="allow a database outside /tmp")
    p.set_defaults(run=dev_seed)


def dev_seed(args: argparse.Namespace) -> int:
    db_path = get_settings().db_path
    check_safe(db_path, force=args.force)
    root = (args.root or db_path.parent).absolute()
    request = SeedRequest(
        username=args.username,
        password=args.password,
        hostname=socket.gethostname(),
        mounts=mount_folders(root),
        schema=args.schema.read_text(encoding="utf-8"),
    )
    for folder in request.mounts.values():
        folder.mkdir(parents=True, exist_ok=True)
    try:
        with ServerLock(db_path):
            seeded = rebuild(db_path, request)
    except LockHeldError as exc:
        raise AppError(1, "server_running", f"Stop the server first ({exc}).") from exc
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
    """Delete the database, migrate, import the playbook, create the records."""
    dispose_engine()
    for suffix in ("", "-wal", "-shm"):
        db_path.with_name(db_path.name + suffix).unlink(missing_ok=True)
    upgrade_to_head()
    actor = cli_actor("dev-seed")
    config = parse_yaml(PLAYBOOK.read_text(encoding="utf-8"))
    run_import(actor, config, dry_run=False, archive=False)
    with transaction(write=True) as db:
        load_schema(db, actor, request.schema)
        return seed_records(db, actor, request)


def print_summary(db_path: Path, request: SeedRequest, seeded: Seeded) -> None:
    mounts = {key: str(path) for key, path in request.mounts.items()}
    print(f"Seeded {db_path}")
    print(f"  admin            {request.username} / {request.password}")
    print(f"  workstation      {request.hostname} ({seeded.workstation_uuid})")
    for key, path in mounts.items():
        print(f"    mount {key:<10} {path}")
    print(f"  new system       {seeded.catalog_folder}")
    print(f"  project          {PROJECT_CODE} {PROJECT_NAME!r} ({seeded.project_uuid})")
    print(f"    folder         {seeded.project_folder}")
    print(f"    resolve        {seeded.resolve_project_name}")
    print(f"    skeleton       {len(seeded.skeleton_folders)} folders on disk")
    print()
    print("# Start the server with the mounts, so POST .../skeleton works too:")
    print(f"export WAH_DB_PATH={db_path}")
    print(f"export WAH_SERVER_MOUNTS='{json.dumps(mounts)}'")
    print("uv run wah-server serve")
    print()
    print("# For the launcher, copy agent and Resolve worker:")
    print(f"export WAH_SERVER_URL={SERVER_URL}")
    print(f"export WAH_WORKSTATION_ID={seeded.workstation_uuid}")
    print(f"export WAH_PROJECT_UUID={seeded.project_uuid}")
    print(f"export WAH_ADMIN_USER={request.username}")
    print(f"export WAH_ADMIN_PASSWORD={request.password}")
    print(f"export WAH_COPY_AGENT_KEY={seeded.copy_agent_key}")
    print(f"export WAH_RESOLVE_WORKER_KEY={seeded.resolve_worker_key}")
