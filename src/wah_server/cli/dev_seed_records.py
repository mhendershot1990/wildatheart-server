"""The records `wah-server dev-seed` creates, all through the normal services."""

import datetime as dt
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import uuid7

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.models import (
    PRIMARY_ROOT,
    Project,
    ResolveDbType,
    ResolveProjectKind,
    Role,
    TokenKind,
    User,
    Workstation,
    WorkstationOS,
)
from wah_server.schemas.admin import ApiKeyCreate, WorkstationCreate
from wah_server.schemas.catalog import AssetIn
from wah_server.schemas.projects import ProjectCreate
from wah_server.schemas.resolve_projects import ResolveProjectCreate
from wah_server.schemas.users import UserCreate
from wah_server.services import (
    api_keys,
    projects,
    resolve_projects,
    skeleton,
    users,
    workstations,
)
from wah_server.services.catalog.assets import save_asset
from wah_server.services.catalog.schema_store import current_schema

# Storage root key -> test folder under the seed's root (roots come from the playbook and schema).
MOUNT_FOLDERS = {
    PRIMARY_ROOT: "NAS",
    "lucid": "LUCID",
    "archive": "ARCHIVE",
    "video_server": "NAS",  # this and the next: from schema.yml
    "podcast_storage": "NAS",
}
PROJECT_CODE = "CAP"
PROJECT_NAME = "WAH Test"
SHORT_TITLE = "WAH-Test"


@dataclass(frozen=True)
class SeedRequest:
    username: str
    password: str
    hostname: str
    mounts: dict[str, Path]  # root key -> folder on this Mac
    schema: str  # the text of a schema.yml


@dataclass(frozen=True)
class Seeded:
    """Plain values, so they can be printed after the session closes."""

    workstation_uuid: str
    project_uuid: str
    project_folder: str  # "<root key>:<path>"
    catalog_folder: str  # the same, for the project in the generic asset system
    resolve_project_name: str
    skeleton_folders: list[str]  # "<root key>:<path>", new or already there
    copy_agent_key: str
    resolve_worker_key: str


def mount_folders(root: Path) -> dict[str, Path]:
    """The test folder for each storage root."""
    return {key: root / folder for key, folder in MOUNT_FOLDERS.items()}


def seed_records(db: Session, actor: Actor, request: SeedRequest) -> Seeded:
    """Admin, workstation with mounts, test project with skeleton, API keys."""
    admin = create_dev_admin(db, actor, request)
    as_admin = replace(actor, user_id=admin.id)  # API keys must be created by a person
    station = register_workstation(db, as_admin, request)
    project = create_test_project(db, as_admin)
    reference = resolve_projects.create_reference(
        db, as_admin, project.uuid, _local_resolve_project()
    )
    created = skeleton.create_skeleton(db, as_admin, project.uuid, request.mounts)
    copy_key, worker_key = create_keys(db, as_admin, station.uuid)
    return Seeded(
        workstation_uuid=station.uuid,
        project_uuid=project.uuid,
        catalog_folder=create_catalog_project(db, as_admin),
        project_folder=f"{project.storage_root.key}:{project.root_path}",
        resolve_project_name=resolve_projects.resolve_project_name(db, reference),
        skeleton_folders=created.created + created.existing,
        copy_agent_key=copy_key,
        resolve_worker_key=worker_key,
    )


def create_dev_admin(db: Session, actor: Actor, request: SeedRequest) -> User:
    data = UserCreate(
        username=request.username,
        display_name=request.username,
        role=Role.ADMIN,
        password=request.password,
    )
    user = users.create_user(db, actor, data, "bootstrap.admin_created")
    # Dev only: the printed password works straight away (create-admin forces a change).
    user.must_change_password = False
    return user


def register_workstation(db: Session, actor: Actor, request: SeedRequest) -> Workstation:
    data = WorkstationCreate(
        hostname=request.hostname,
        display_name=f"{request.hostname} (dev)",
        os=WorkstationOS.MACOS,
        mounts={key: str(folder) for key, folder in request.mounts.items()},
        is_render_node=True,  # so a headless Resolve worker here may claim jobs
    )
    return workstations.create_workstation(db, actor, data)


def create_test_project(db: Session, actor: Actor) -> Project:
    data = ProjectCreate(
        code=PROJECT_CODE,
        name=PROJECT_NAME,
        fields={
            "program": PROJECT_CODE,
            "publish_date": dt.date.today().isoformat(),
            "short_title": SHORT_TITLE,
        },
    )
    return projects.create_project(db, actor, data)


def create_catalog_project(db: Session, actor: Actor) -> str:
    """A program and an events project under it."""
    types = current_schema(db).types
    category = {"category": "01_EVENTS"}  # a studio has it on its programs or its projects
    on_program = category if "category" in types["program"].fields else {}
    program = AssetIn(
        id=uuid7(),
        type="program",
        name="Test Program",
        fields={"code": PROJECT_CODE, **on_program},
    )
    project = AssetIn(
        id=uuid7(),
        type="project",
        belongs_to=program.id,
        name=PROJECT_NAME,
        fields={} if on_program else category,
    )
    save_asset(db, actor, program)
    asset, _ = save_asset(db, actor, project)
    return f"{asset.location}:{asset.folder}"


def _local_resolve_project() -> ResolveProjectCreate:
    return ResolveProjectCreate(
        key="main",
        label="Main",
        kind=ResolveProjectKind.LOCAL,
        db_type=ResolveDbType.DISK,
        db_name="Local Database",
    )


def create_keys(db: Session, actor: Actor, workstation_uuid: str) -> tuple[str, str]:
    """A copy-agent key and a Resolve-worker key, both bound to this workstation."""
    _, copy_key = api_keys.create_api_key(
        db,
        actor,
        ApiKeyCreate(
            name="dev copy agent",
            kind=TokenKind.COPY_AGENT,
            scopes=["hooks:transfer"],
            workstation_uuid=workstation_uuid,
        ),
    )
    _, worker_key = api_keys.create_api_key(
        db,
        actor,
        ApiKeyCreate(
            name="dev resolve worker",
            kind=TokenKind.RESOLVE_WORKER,
            scopes=["resolve:work", "projects:read", "assets:write"],
            workstation_uuid=workstation_uuid,
        ),
    )
    return copy_key, worker_key
