"""Checks shared by every service that edits a project or its children."""

from wah_server.errors import AppError
from wah_server.models import Project, ProjectStatus


def ensure_active(project: Project) -> None:
    """Archived (or deleted) projects are read-only: 409 on any edit to them or their children."""
    if project.status is not ProjectStatus.ACTIVE:
        raise AppError(
            409,
            "project_not_active",
            f"Project {project.code} is {project.status.value} and can't be changed.",
            {"project": project.uuid, "status": project.status.value},
        )
