"""Naming a new project's folder from the `project_root` profile (dev-docs/03 Project folder).

The result is stored in `projects.root_path` once and never recomputed, so editing the
template or a project's field values later never moves an existing project.
"""

from datetime import UTC
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import PathProfile, Project
from wah_server.models.assets import PROJECT_ROOT
from wah_server.paths import UnsafePathError, normalize_relative_path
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
    values["date"] = utcnow().astimezone(UTC).date().isoformat()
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
