"""Turning a path template + variables into a path, allocating {version} (dev-docs/03 Resolving)."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Principal
from wah_server.errors import AppError
from wah_server.models import (
    Asset,
    AssetType,
    PathTemplate,
    Project,
    StorageRoot,
)
from wah_server.paths import UnsafePathError, normalize_relative_path
from wah_server.schemas.assets import ResolveRequest
from wah_server.services.asset_types import get_active_type
from wah_server.services.common import get_by_uuid
from wah_server.services.output_files import NewOutput, reserve_output
from wah_server.services.path_templates import effective_path_template
from wah_server.services.project_guard import ensure_active
from wah_server.services.project_variables import check_used, project_values, today, username
from wah_server.services.workstation_mounts import require_mount
from wah_server.templates import fill, template_fields


@dataclass(frozen=True)
class Resolved:
    path_template: str
    storage_root: str
    relative_path: str
    folder: str
    root_relative_path: str
    absolute_path: str | None
    version_number: int | None
    asset_uuid: str | None


def resolve_path(
    db: Session, principal: Principal, project_uuid: str, request: ResolveRequest
) -> Resolved:
    """Fill a project's path template; when it uses {version}, reserve the next one as an asset."""
    project = get_by_uuid(db, Project, project_uuid)
    ensure_active(project)
    path_template = effective_path_template(db, project, request.path_template)
    values = _variables(db, principal, project, path_template, request)
    whole_folder = _filled_path(path_template.folder, values)
    folder = project.relative(path_template.storage_root_key, whole_folder)
    name, version = _file_name(db, path_template, project, folder, values)
    on_root = whole_folder if name is None else f"{whole_folder}/{name}"
    relative = project.relative(path_template.storage_root_key, on_root)
    asset_uuid: str | None = None
    if version is not None:
        new = NewOutput(
            project=project,
            asset_type=_output_type(db, request),
            storage_root=path_template.storage_root,
            relative_path=relative,
            root_relative_path=on_root,
            folder=folder,
            path_template=path_template,
            version=version,
            tool=request.tool,
        )
        asset_uuid = reserve_output(db, principal.actor, new).uuid
    return Resolved(
        path_template=path_template.key,
        storage_root=path_template.storage_root.key,
        relative_path=relative,
        folder=folder,
        root_relative_path=on_root,
        absolute_path=_absolute(db, principal, path_template.storage_root, on_root),
        version_number=version,
        asset_uuid=asset_uuid,
    )


def _variables(
    db: Session,
    principal: Principal,
    project: Project,
    path_template: PathTemplate,
    request: ResolveRequest,
) -> dict[str, Any]:
    """Caller variables plus the ones only the server fills in (project, date, user …)."""
    used = template_fields(path_template.folder) | template_fields(path_template.file_name or "")
    server = project_values(db, project)
    server["date"] = today()
    if request.asset_type is not None:
        server["asset_type"] = get_active_type(db, request.asset_type).key
    server["user"] = username(db, principal)
    sent = set(request.variables) - {"asset_type"}  # a field of its own, checked above
    missing = sorted(used - server.keys() - {"version"} - sent)
    if missing:
        raise AppError(
            422, "missing_variables", f"Missing: {', '.join(missing)}", {"missing": missing}
        )
    values: dict[str, Any] = {**request.variables, **server}
    try:
        check_used(values, used)
    except UnsafePathError as error:
        raise AppError(422, "invalid_variable", str(error)) from error
    return values


def _output_type(db: Session, request: ResolveRequest) -> AssetType:
    """The tag of the file whose path is being held."""
    if request.asset_type is None:
        raise AppError(422, "asset_type_required", "Say what the file is: send its asset_type.")
    return get_active_type(db, request.asset_type)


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


def _file_name(
    db: Session, path_template: PathTemplate, project: Project, folder: str, values: dict[str, Any]
) -> tuple[str | None, int | None]:
    """The file name and its next version, for path templates that have them."""
    if path_template.file_name is None:
        return None, None
    version = None
    if "version" in template_fields(path_template.file_name):
        version = values["version"] = _next_version(db, path_template, project, folder)
    return _filled_name(path_template.file_name, values), version


def _next_version(db: Session, path_template: PathTemplate, project: Project, folder: str) -> int:
    # Runs inside the write transaction (BEGIN IMMEDIATE), so two callers can't both see
    # the same maximum; the unique path constraint is the backstop.
    current = db.scalar(
        select(func.max(Asset.version_number)).where(
            Asset.project_id == project.id,
            Asset.path_template_id == path_template.id,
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
