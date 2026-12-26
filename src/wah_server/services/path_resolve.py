"""Turning a path profile + variables into a path, allocating {version} (dev-docs/03 Resolving)."""

from dataclasses import dataclass
from datetime import UTC
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Principal
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    Asset,
    PathProfile,
    ProfileScope,
    Project,
    StorageRoot,
    User,
)
from wah_server.paths import UnsafePathError, normalize_relative_path
from wah_server.schemas.assets import ResolveRequest
from wah_server.services.common import get_by_uuid
from wah_server.services.output_files import NewOutput, reserve_output
from wah_server.services.path_profiles import effective_profile
from wah_server.services.project_guard import ensure_active
from wah_server.services.project_variables import check_used, project_values
from wah_server.services.workstation_mounts import require_mount
from wah_server.templates import Padded, fill, template_fields


@dataclass(frozen=True)
class Resolved:
    profile: str
    storage_root: str
    scope: ProfileScope
    relative_path: str
    folder: str
    root_relative_path: str
    absolute_path: str | None
    version_number: int | None
    asset_uuid: str | None


def resolve_path(
    db: Session, principal: Principal, project_uuid: str, request: ResolveRequest
) -> Resolved:
    """Fill a project's profile; when it uses {version}, reserve the next one as an asset."""
    project = get_by_uuid(db, Project, project_uuid)
    ensure_active(project)
    profile = effective_profile(db, project, request.profile)
    values = _variables(db, principal, project, profile, request.variables)
    folder = _filled_path(profile.folder_template, values)
    relative, version = _file_in(db, profile, project, folder, values)
    asset_uuid: str | None = None
    on_root = root_relative(profile, project, relative)
    if version is not None:
        new = NewOutput(
            project=project,
            asset_type=profile.asset_type,
            storage_root=profile.storage_root,
            relative_path=relative,
            root_relative_path=on_root,
            folder=folder,
            profile=profile,
            version=version,
            tool=request.tool,
        )
        asset_uuid = reserve_output(db, principal.actor, new).uuid
    return Resolved(
        profile=profile.key,
        storage_root=profile.storage_root.key,
        scope=profile.scope,
        relative_path=relative,
        folder=folder,
        root_relative_path=on_root,
        absolute_path=_absolute(db, principal, profile.storage_root, on_root),
        version_number=version,
        asset_uuid=asset_uuid,
    )


def root_relative(profile: PathProfile, project: Project, relative: str) -> str:
    """A profile path from the top of its storage root (project scope adds the folder)."""
    if profile.scope is ProfileScope.ROOT:
        return relative
    return f"{project.root_path}/{relative}"


def _variables(
    db: Session,
    principal: Principal,
    project: Project,
    profile: PathProfile,
    supplied: dict[str, str | int],
) -> dict[str, Any]:
    """Caller variables plus the ones only the server fills in (project, date, user …)."""
    used = template_fields(profile.folder_template) | template_fields(
        profile.filename_template or ""
    )
    server = project_values(db, project)
    server["date"] = utcnow().astimezone(UTC).date().isoformat()
    if profile.asset_type_key is not None:
        server["asset_type"] = profile.asset_type_key
    server["user"] = _username(db, principal)
    missing = sorted(used - server.keys() - {"version"} - set(supplied))
    if missing:
        raise AppError(
            422, "missing_variables", f"Missing: {', '.join(missing)}", {"missing": missing}
        )
    values: dict[str, Any] = {**supplied, **server}
    try:
        check_used(values, used)
    except UnsafePathError as error:
        raise AppError(422, "invalid_variable", str(error)) from error
    return values


def _username(db: Session, principal: Principal) -> str:
    if principal.actor.user_id is None:
        return principal.actor.label.replace(":", "_")
    return db.get_one(User, principal.actor.user_id).username


def _filled_path(template: str, values: dict[str, Any]) -> str:
    try:
        return normalize_relative_path(fill(template, values))
    except UnsafePathError as error:
        raise AppError(422, "invalid_variable", str(error)) from error


def _filled_name(template: str, values: dict[str, Any]) -> str:
    name = _filled_path(template, values)
    if "/" in name:
        raise AppError(422, "invalid_variable", "the file name may not contain '/'")
    return name


def _file_in(
    db: Session, profile: PathProfile, project: Project, folder: str, values: dict[str, Any]
) -> tuple[str, int | None]:
    """The path with its file name and next version, for profiles that have them."""
    if profile.filename_template is None:
        return folder, None
    version = None
    if "version" in template_fields(profile.filename_template):
        version = _next_version(db, profile, project, folder)
        values["version"] = Padded(version, profile.version_padding)
    return f"{folder}/{_filled_name(profile.filename_template, values)}", version


def _next_version(db: Session, profile: PathProfile, project: Project, folder: str) -> int:
    # Runs inside the write transaction (BEGIN IMMEDIATE), so two callers can't both see
    # the same maximum; the unique path constraint is the backstop.
    current = db.scalar(
        select(func.max(Asset.version_number)).where(
            Asset.project_id == project.id,
            Asset.path_profile_id == profile.id,
            Asset.folder == folder,
        )
    )
    return (current or 0) + 1


def _absolute(db: Session, principal: Principal, root: StorageRoot, on_root: str) -> str | None:
    """The path on the calling workstation, from the server's record of its mounts."""
    workstation_id = principal.actor.workstation_id
    if workstation_id is None:
        return None
    return f"{require_mount(db, workstation_id, root).rstrip('/')}/{on_root}"
