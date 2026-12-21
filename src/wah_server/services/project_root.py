"""Naming a new project's folder from the `project_root` profile (dev-docs/03 Project folder).

The result is stored in `projects.root_path`. Editing the template never moves a project;
editing its code or fields does only until it has files (project_refile.py).
"""

from dataclasses import dataclass
from datetime import UTC
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import PathProfile, Project, StorageRoot
from wah_server.models.assets import PROJECT_ROOT
from wah_server.paths import UnsafePathError, normalize_relative_path
from wah_server.schemas.project_fields import FieldValue
from wah_server.services.project_code import suggest_code
from wah_server.services.project_field_values import apply_values
from wah_server.services.project_variables import check_used, project_values
from wah_server.templates import fill, template_fields


def name_project_folder(db: Session, project: Project, manual_path: str | None) -> None:
    """Set the project's storage root and root_path (an admin's own path wins)."""
    profile = project_root_profile(db)
    project.storage_root = profile.storage_root
    if manual_path is not None:
        project.root_path = manual_path
        return
    project.root_path = _filled(profile, _values(project))


def folder_from_template(db: Session, project: Project) -> str:
    """Where the project_root template puts this project now (dated the day it was made)."""
    return _filled(project_root_profile(db), _values(project))


def project_root_profile(db: Session) -> PathProfile:
    """The global project_root profile (seeded; it can't be archived)."""
    stmt = select(PathProfile).where(
        PathProfile.key == PROJECT_ROOT, PathProfile.project_id.is_(None)
    )
    profile = db.scalar(stmt)
    if profile is None:
        raise AppError(409, "no_project_root", "The project_root path profile is missing.")
    return profile


def _values(project: Project) -> dict[str, Any]:
    values = project_values(project)
    made = project.created_at or utcnow()  # {date}: the day the project was created
    values["date"] = made.astimezone(UTC).date().isoformat()
    return values


def _filled(profile: PathProfile, values: dict[str, Any]) -> str:
    used = template_fields(profile.folder_template)
    missing = sorted(used - values.keys())
    if missing:
        raise AppError(
            422,
            "missing_variables",
            f"The project folder needs: {', '.join(missing)}.",
            {"missing": missing, "profile": PROJECT_ROOT},
        )
    try:
        check_used(values, used)
        return normalize_relative_path(fill(profile.folder_template, values))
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
    profile = project_root_profile(db)
    root = profile.storage_root
    suggested = None
    # A throwaway Project: never added to the session, and nothing may flush it.
    with db.no_autoflush:
        try:
            values = _draft_values(db, Project(code=code, name=name), fields)
            suggested = suggest_code(db, values)
            path = manual_path or _filled(profile, values)
        except AppError as error:
            missing = list(error.details.get("missing", []))
            problem = None if missing else error.message
            return FolderPreview(root, None, missing, problem, False, suggested)
    return FolderPreview(root, path, [], None, _path_taken(db, root, path), suggested)


def _draft_values(db: Session, project: Project, fields: dict[str, FieldValue]) -> dict[str, Any]:
    apply_values(db, project, dict(fields), creating=False)
    return {k: v for k, v in _values(project).items() if v not in (None, "")}


def _path_taken(db: Session, root: StorageRoot, path: str) -> bool:
    stmt = select(Project.id).where(Project.storage_root_id == root.id, Project.root_path == path)
    return db.scalar(stmt) is not None
