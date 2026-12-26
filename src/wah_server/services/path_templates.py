"""Path templates: where each kind of file is written (dev-docs/02 config, 03 Resolving)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import PathTemplate, PathType, Project
from wah_server.paths import UnsafePathError
from wah_server.schemas.assets import PathTemplateCreate, PathTemplateUpdate
from wah_server.services import audit, config_store
from wah_server.services.app_settings import PROJECT_FOLDER, get_setting
from wah_server.services.asset_types import get_active_type
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.project_guard import ensure_active
from wah_server.services.project_variables import allowed_names
from wah_server.services.storage_roots import get_active_root
from wah_server.templates import check_known, template_fields

IN_PROJECT = "{project_path}"  # a folder starting with this is in the project folder
AUDITED_FIELDS = [
    "project_uuid",
    "key",
    "label",
    "type",
    "asset_type_key",
    "storage_root_key",
    "folder",
    "file_name",
    "create_on_project_start",
    "archived_at",
]


def list_studio_path_templates(db: Session) -> list[PathTemplate]:
    """Studio path templates (not archived), by key."""
    return config_store.rows(db, PathTemplate)


def effective_path_templates(
    db: Session, project_uuid: str, kind: PathType | None
) -> list[PathTemplate]:
    """A project's path templates: its own replace the studio's with the same key."""
    project = get_by_uuid(db, Project, project_uuid)
    by_key = {p.key: p for p in config_store.rows(db, PathTemplate)}
    by_key |= {p.key: p for p in config_store.rows(db, PathTemplate, project)}
    return [p for _, p in sorted(by_key.items()) if kind in {None, p.type}]


def offload_path_templates(db: Session, project: Project) -> dict[str, PathTemplate]:
    """The path templates an offload can copy into, by key."""
    found = effective_path_templates(db, project.uuid, PathType.COPY)
    return {p.key: p for p in found if is_offloadable(p, project)}


def is_offloadable(path_template: PathTemplate, project: Project) -> bool:
    """An offload copies into one place: the project folder, on the project's root."""
    return (
        path_template.type is PathType.COPY
        and path_template.storage_root_key == project.storage_root_key
        and path_template.folder.split("/")[0] == IN_PROJECT
    )


def effective_path_template(db: Session, project: Project, key: str) -> PathTemplate:
    """The path template a project uses for `key` (its own, else the studio's)."""
    for path_template in effective_path_templates(db, project.uuid, None):
        if path_template.key == key:
            return path_template
    raise AppError(
        404, "unknown_path_template", f"No path template '{key}'.", {"path_template": key}
    )


def names_project_folders(db: Session, path_template: PathTemplate) -> bool:
    """Whether new project folders are named by this path template (a setting)."""
    chosen = get_setting(db, PROJECT_FOLDER)
    return path_template.project_id is None and path_template.key == chosen


def ensure_names_projects(key: str, folder: str) -> None:
    """422 if new project folders couldn't be named by this folder."""
    if "project_path" in template_fields(folder):
        raise AppError(
            422, "invalid_template", f"'{key}' uses {{project_path}}, which a new project lacks."
        )


def create_path_template(
    db: Session, actor: Actor, data: PathTemplateCreate, project_uuid: str | None = None
) -> PathTemplate:
    """Add a studio path template, or a project's own."""
    project = get_by_uuid(db, Project, project_uuid) if project_uuid else None
    if project is not None:
        ensure_active(project)
    _ensure_same_type(db, data)
    _ensure_key_free(db, project, data.key)
    _check_tokens(db, data.folder, data.file_name)
    if data.asset_type:
        get_active_type(db, data.asset_type)
    get_active_root(db, data.storage_root)
    body = data.model_dump(exclude={"key"})
    path_template = config_store.add(db, PathTemplate, data.key, body, project)
    after = audit.snapshot(path_template, AUDITED_FIELDS)
    audit.record(db, actor, "path_template.create", path_template, audit.Change(after=after))
    return path_template


def update_path_template(
    db: Session, actor: Actor, uuid: str, data: PathTemplateUpdate, expected_version: int | None
) -> PathTemplate:
    """Edit a path template. Files already written keep their paths."""
    path_template = get_by_uuid(db, PathTemplate, uuid)
    ensure_version(path_template, expected_version)
    if path_template.project is not None:
        ensure_active(path_template.project)
    changes = data.model_dump(exclude_unset=True)
    _check_tokens(db, data.folder, data.file_name)
    if data.folder is not None and names_project_folders(db, path_template):
        ensure_names_projects(path_template.key, data.folder)
    if "storage_root" in changes:
        get_active_root(db, changes["storage_root"])
    before = audit.snapshot(path_template, AUDITED_FIELDS)
    config_store.change(db, path_template, changes)
    change = audit.diff(before, audit.snapshot(path_template, AUDITED_FIELDS))
    audit.record(db, actor, "path_template.update", path_template, change)
    return path_template


def archive_path_template(
    db: Session, actor: Actor, uuid: str, expected_version: int | None
) -> PathTemplate:
    """Hide a path template from tools, unless new project folders are named by it."""
    path_template = get_by_uuid(db, PathTemplate, uuid)
    if path_template.archived_at is not None:
        return path_template
    ensure_version(path_template, expected_version)
    if names_project_folders(db, path_template):
        raise AppError(
            409,
            "path_template_in_use",
            f"New project folders are named by '{path_template.key}'. Choose another one first.",
        )
    before = audit.snapshot(path_template, AUDITED_FIELDS)
    path_template.archived_at = utcnow()
    db.flush()
    change = audit.diff(before, audit.snapshot(path_template, AUDITED_FIELDS))
    audit.record(db, actor, "path_template.archive", path_template, change)
    return path_template


def _check_tokens(db: Session, *templates: str | None) -> None:
    """422 for a token that doesn't exist. Whether it has a value shows when a path is made."""
    allowed = allowed_names(db)
    try:
        for template in templates:
            check_known(template or "", allowed)
    except UnsafePathError as error:
        raise AppError(422, "invalid_template", str(error)) from error


def _ensure_same_type(db: Session, data: PathTemplateCreate) -> None:
    """One key has one type, in the studio and in every project: presets and rules rely on it."""
    for other in db.scalars(select(PathTemplate).where(PathTemplate.key == data.key)):
        if other.type is not data.type:
            raise AppError(
                422, "wrong_path_type", f"'{data.key}' already exists with type {other.type.value}."
            )


def _ensure_key_free(db: Session, project: Project | None, key: str) -> None:
    if config_store.find(db, PathTemplate, key, project) is not None:
        raise AppError(
            409, "path_template_key_taken", f"A '{key}' path template already exists here."
        )
