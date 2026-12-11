"""Path profiles: where each kind of file is written (dev-docs/02 path_profiles, 03 Resolving)."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import PathProfile, ProfileApp, Project
from wah_server.models.assets import PROJECT_ROOT, SYSTEM_ASSET_TYPES
from wah_server.schemas.assets import PathProfileCreate, PathProfileUpdate
from wah_server.services import audit
from wah_server.services.asset_types import get_active_type
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.profile_checks import OCF, ProfileShape, check_profile
from wah_server.services.project_guard import ensure_active
from wah_server.services.storage_roots import get_active_root

SHAPE_FIELDS = {"key", "folder_template", "filename_template", "scope", "asset_type"}
AUDITED_FIELDS = [
    "project_uuid",
    "key",
    "label",
    "asset_type_key",
    "create_on_project_start",
    "folder_template",
    "filename_template",
    "version_padding",
    "app",
    "storage_root_key",
    "scope",
    "archived_at",
]


def list_global_profiles(db: Session) -> list[PathProfile]:
    """Studio-wide profiles (not archived), by key."""
    stmt = select(PathProfile).where(
        PathProfile.project_id.is_(None), PathProfile.archived_at.is_(None)
    )
    return list(db.scalars(stmt.order_by(PathProfile.key)))


def effective_profiles(db: Session, project_uuid: str, app: ProfileApp | None) -> list[PathProfile]:
    """A project's profiles: its own overrides replace global profiles with the same key."""
    project = get_by_uuid(db, Project, project_uuid)
    stmt = select(PathProfile).where(
        (PathProfile.project_id == project.id) | PathProfile.project_id.is_(None),
        PathProfile.archived_at.is_(None),
    )
    by_key: dict[str, PathProfile] = {}
    for profile in db.scalars(stmt.where(PathProfile.key != PROJECT_ROOT)):
        if profile.project_id is not None or profile.key not in by_key:
            by_key[profile.key] = profile
    wanted = {app, ProfileApp.ANY} if app else set(ProfileApp)
    return [p for key, p in sorted(by_key.items()) if p.app in wanted]


def effective_profile(db: Session, project: Project, key: str) -> PathProfile:
    """The profile a project uses for `key` (its override, else the global one)."""
    for profile in effective_profiles(db, project.uuid, None):
        if profile.key == key:
            return profile
    raise AppError(404, "unknown_profile", f"No path profile '{key}'.", {"profile": key})


def create_profile(
    db: Session, actor: Actor, data: PathProfileCreate, project_uuid: str | None = None
) -> PathProfile:
    """Add a global profile, or a project override/project-only profile."""
    project = get_by_uuid(db, Project, project_uuid) if project_uuid else None
    if project is not None:
        ensure_active(project)
    _ensure_key_free(db, project, data.key)
    if project is not None and data.key == PROJECT_ROOT:
        raise AppError(422, "reserved_profile", "project_root can only be a global profile.")
    check_profile(db, ProfileShape(**data.model_dump(include=SHAPE_FIELDS)))
    fields = data.model_dump(exclude={"asset_type", "storage_root"})
    profile = PathProfile(
        **fields,
        project=project,
        asset_type=get_active_type(db, data.asset_type) if data.asset_type else None,
        storage_root=get_active_root(db, data.storage_root),
    )
    db.add(profile)
    db.flush()
    _mirror_ocf_to_project(profile)
    after = audit.snapshot(profile, AUDITED_FIELDS)
    audit.record(db, actor, "path_profile.create", profile, audit.Change(after=after))
    return profile


def update_profile(
    db: Session, actor: Actor, uuid: str, data: PathProfileUpdate, expected_version: int | None
) -> PathProfile:
    """Edit a profile. Files already written keep their paths."""
    profile = get_by_uuid(db, PathProfile, uuid)
    ensure_version(profile, expected_version)
    if profile.project is not None:
        ensure_active(profile.project)
    changes = data.model_dump(exclude_unset=True)
    shape = {name: changes.get(name, getattr(profile, name)) for name in SHAPE_FIELDS}
    check_profile(db, ProfileShape(**shape))
    if "storage_root" in changes:
        changes["storage_root"] = get_active_root(db, changes["storage_root"])
    before = audit.snapshot(profile, AUDITED_FIELDS)
    _apply(profile, changes)
    db.flush()
    _mirror_ocf_to_project(profile)
    change = audit.diff(before, audit.snapshot(profile, AUDITED_FIELDS))
    audit.record(db, actor, "path_profile.update", profile, change)
    return profile


def archive_profile(
    db: Session, actor: Actor, uuid: str, expected_version: int | None
) -> PathProfile:
    """Hide a profile from tools. The global ocf/proxy profiles can't be archived."""
    profile = get_by_uuid(db, PathProfile, uuid)
    if profile.archived_at is not None:
        return profile
    ensure_version(profile, expected_version)
    if profile.project_id is None and profile.key in {*SYSTEM_ASSET_TYPES, PROJECT_ROOT}:
        raise AppError(409, "system_profile", f"The global '{profile.key}' profile is required.")
    before = audit.snapshot(profile, AUDITED_FIELDS)
    profile.archived_at = utcnow()
    db.flush()
    change = audit.diff(before, audit.snapshot(profile, AUDITED_FIELDS))
    audit.record(db, actor, "path_profile.archive", profile, change)
    return profile


def effective_ocf_template(db: Session) -> str:
    """The global ocf profile's folder template (what a new project starts with)."""
    stmt = select(PathProfile.folder_template).where(
        PathProfile.key == OCF, PathProfile.project_id.is_(None)
    )
    template = db.scalar(stmt)
    if template is None:
        raise AppError(409, "no_ocf_profile", "The global ocf path profile is missing.")
    return template


def sync_project_ocf(db: Session, actor: Actor, project: Project) -> None:
    """Keep the project's ocf override in step with its (deprecated) destination_template."""
    existing = db.scalar(
        select(PathProfile).where(PathProfile.project_id == project.id, PathProfile.key == OCF)
    )
    if existing is not None:
        if existing.folder_template != project.destination_template:
            update = PathProfileUpdate(folder_template=project.destination_template)
            update_profile(db, actor, existing.uuid, update, None)
        return
    global_ocf = effective_profile(db, project, OCF)
    if global_ocf.folder_template == project.destination_template:
        return
    data = PathProfileCreate(
        key=OCF,
        label=global_ocf.label,
        asset_type=OCF,
        folder_template=project.destination_template,
        app=ProfileApp.LAUNCHER,
        storage_root=global_ocf.storage_root.key,
    )
    create_profile(db, actor, data, project.uuid)


def _mirror_ocf_to_project(profile: PathProfile) -> None:
    if profile.key == OCF and profile.project is not None:
        profile.project.destination_template = profile.folder_template


def _apply(profile: PathProfile, changes: dict[str, Any]) -> None:
    for field, value in changes.items():
        setattr(profile, field, value)


def _ensure_key_free(db: Session, project: Project | None, key: str) -> None:
    if project is None:
        scope = PathProfile.project_id.is_(None)
    else:
        scope = PathProfile.project_id == project.id
    stmt = select(PathProfile.id).where(PathProfile.key == key, scope)
    if db.scalar(stmt) is not None:
        raise AppError(409, "profile_key_taken", f"A '{key}' profile already exists here.")
