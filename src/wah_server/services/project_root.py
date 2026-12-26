"""Naming a new project's folder from a path template (dev-docs/03 Project folder).

Which one is the `project_folder` setting. The result is stored in `projects.root_path`.
Editing the template never moves a project; editing its code or fields does only until it has
files (project_refile.py).
"""

from dataclasses import dataclass
from datetime import UTC
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import PathTemplate, PathType, Project, StorageRoot
from wah_server.paths import UnsafePathError, normalize_relative_path
from wah_server.schemas.project_fields import FieldValue
from wah_server.services import config_store
from wah_server.services.app_settings import PROJECT_FOLDER, get_row, get_setting, set_setting
from wah_server.services.path_templates import ensure_names_projects
from wah_server.services.project_code import suggest_code
from wah_server.services.project_field_values import apply_values
from wah_server.services.project_variables import check_used, project_values
from wah_server.templates import fill, template_fields


def name_project_folder(db: Session, project: Project, manual_path: str | None) -> None:
    """Set the project's storage root and root_path (an admin's own path wins)."""
    path_template = project_folder_template(db)
    project.storage_root = path_template.storage_root
    if manual_path is not None:
        project.root_path = manual_path
        return
    project.root_path = _filled(path_template, _values(db, project))


def folder_from_template(db: Session, project: Project) -> str:
    """Where the path template puts this project now (dated the day it was made)."""
    return _filled(project_folder_template(db), _values(db, project))


def project_folder_template(db: Session) -> PathTemplate:
    """The path template new project folders are named by."""
    key = get_setting(db, PROJECT_FOLDER)
    if key is None:
        raise AppError(
            409, "no_project_folder", "No path template is chosen for new project folders."
        )
    return _folder_template(db, key)


@dataclass(frozen=True)
class ProjectFolderSetting:
    path_template: str | None
    version: int  # 0 until first saved


def describe_project_folder(db: Session) -> ProjectFolderSetting:
    """The chosen path template's key, and the setting's version for If-Match."""
    row = get_row(db, PROJECT_FOLDER)
    return ProjectFolderSetting(row.value, row.version) if row else ProjectFolderSetting(None, 0)


def set_project_folder(
    db: Session, actor: Actor, key: str, expected_version: int | None
) -> ProjectFolderSetting:
    """Choose the path template that names new project folders. Existing projects stay."""
    ensure_names_projects(key, _folder_template(db, key).folder)
    set_setting(db, actor, PROJECT_FOLDER, key, expected_version)
    return describe_project_folder(db)


def _folder_template(db: Session, key: str) -> PathTemplate:
    path_template = config_store.find(db, PathTemplate, key)
    if path_template is None or path_template.archived_at is not None:
        raise AppError(404, "unknown_path_template", f"No path template '{key}'.", {"key": key})
    if path_template.type is not PathType.FOLDER:
        raise AppError(422, "wrong_path_type", f"'{key}' must be a path template of type folder.")
    return path_template


def _values(db: Session, project: Project) -> dict[str, Any]:
    values = project_values(db, project)
    made = project.created_at or utcnow()  # {date}: the day the project was created
    values["date"] = made.astimezone(UTC).date().isoformat()
    return values


def _filled(path_template: PathTemplate, values: dict[str, Any]) -> str:
    used = template_fields(path_template.folder)
    missing = sorted(used - values.keys())
    if missing:
        raise AppError(
            422,
            "missing_variables",
            f"The project folder needs: {', '.join(missing)}.",
            {"missing": missing, "path_template": path_template.key},
        )
    try:
        check_used(values, used)
        return normalize_relative_path(fill(path_template.folder, values))
    except UnsafePathError as error:
        raise AppError(422, "invalid_variable", f"Project folder: {error}") from error


@dataclass(frozen=True)
class FolderPreview:
    storage_root: StorageRoot
    root_path: str | None  # None until every value the template needs is given
    missing: list[str]
    problem: str | None
    taken: bool
    suggested_code: str | None = None  # from the project code template, if one is set


def preview_project_folder(
    db: Session,
    code: str | None,
    name: str | None,
    fields: dict[str, FieldValue],
    manual_path: str | None,
) -> FolderPreview:
    """Where a project with these values would go, and its suggested code; creates nothing."""
    path_template = project_folder_template(db)
    root = path_template.storage_root
    suggested = None
    # A throwaway Project: never added to the session, and nothing may flush it.
    with db.no_autoflush:
        try:
            values = _draft_values(db, Project(code=code, name=name), fields)
            suggested = suggest_code(db, values)
            path = manual_path or _filled(path_template, values)
        except AppError as error:
            missing = list(error.details.get("missing", []))
            problem = None if missing else error.message
            return FolderPreview(root, None, missing, problem, False, suggested)
    return FolderPreview(root, path, [], None, _path_taken(db, root, path), suggested)


def _draft_values(db: Session, project: Project, fields: dict[str, FieldValue]) -> dict[str, Any]:
    apply_values(db, project, dict(fields), creating=False)
    return {k: v for k, v in _values(db, project).items() if v not in (None, "")}


def _path_taken(db: Session, root: StorageRoot, path: str) -> bool:
    stmt = select(Project.id).where(Project.storage_root_id == root.id, Project.root_path == path)
    return db.scalar(stmt) is not None
