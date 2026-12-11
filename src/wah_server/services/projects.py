"""Creating, editing, archiving and reading projects (dev-docs/04 Projects and shoot metadata)."""

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import Project, ProjectStatus, Roll, RollStatus
from wah_server.schemas.projects import ProjectCreate, ProjectUpdate
from wah_server.services import audit
from wah_server.services.common import PageRequest, ensure_version, get_by_uuid, paginate

AUDITED_FIELDS = [
    "code",
    "name",
    "client",
    "status",
    "root_path",
    "default_fps",
    "required_copies",
    "destination_template",
    "archived_at",
]


@dataclass(frozen=True)
class ProjectSummary:
    project: Project
    rolls_by_status: dict[RollStatus, int]


def ensure_active(project: Project) -> None:
    """Archived (or deleted) projects are read-only: 409 on any edit to them or their children."""
    if project.status is not ProjectStatus.ACTIVE:
        raise AppError(
            409,
            "project_not_active",
            f"Project {project.code} is {project.status.value} and can't be changed.",
            {"project": project.uuid, "status": project.status.value},
        )


def list_projects(
    db: Session, status: ProjectStatus | None, page: PageRequest
) -> tuple[list[Project], str | None]:
    """Projects newest first. Deleted ones only appear when asked for by status."""
    stmt = select(Project)
    if status is None:
        stmt = stmt.where(Project.status != ProjectStatus.DELETED)
    else:
        stmt = stmt.where(Project.status == status)
    return paginate(db, stmt, Project, page)


def get_project_summary(db: Session, uuid: str) -> ProjectSummary:
    """A project with its roll counts per status."""
    project = get_by_uuid(db, Project, uuid)
    rows = db.execute(
        select(Roll.status, func.count()).where(Roll.project_id == project.id).group_by(Roll.status)
    )
    counts = dict.fromkeys(RollStatus, 0)
    for status, count in rows:
        counts[status] = count
    return ProjectSummary(project=project, rolls_by_status=counts)


def create_project(db: Session, actor: Actor, data: ProjectCreate) -> Project:
    """Create a project record. The folder itself is made by people, not the server."""
    root_path = data.root_path or f"Projects/{data.code}"
    _ensure_code_free(db, data.code)
    _ensure_root_path_free(db, root_path)
    project = Project(
        **data.model_dump(exclude={"root_path"}), root_path=root_path, created_by=actor.user_id
    )
    db.add(project)
    db.flush()
    after = audit.snapshot(project, AUDITED_FIELDS)
    audit.record(db, actor, "project.create", project, audit.Change(after=after))
    return project


def update_project(
    db: Session, actor: Actor, uuid: str, data: ProjectUpdate, expected_version: int | None
) -> Project:
    """Edit an active project's settings."""
    project = get_by_uuid(db, Project, uuid)
    ensure_version(project, expected_version)
    ensure_active(project)
    before = audit.snapshot(project, AUDITED_FIELDS)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(project, field, value)
    db.flush()
    # Raising required_copies will need recompute_* once files exist (phase 3).
    change = audit.diff(before, audit.snapshot(project, AUDITED_FIELDS))
    audit.record(db, actor, "project.update", project, change)
    return project


def archive_project(db: Session, actor: Actor, uuid: str, expected_version: int | None) -> Project:
    """Mark a project archived. Archiving an archived project changes nothing."""
    project = get_by_uuid(db, Project, uuid)
    if project.status is ProjectStatus.ARCHIVED:
        return project
    ensure_version(project, expected_version)
    ensure_active(project)
    before = audit.snapshot(project, AUDITED_FIELDS)
    project.status = ProjectStatus.ARCHIVED
    project.archived_at = utcnow()
    db.flush()
    change = audit.diff(before, audit.snapshot(project, AUDITED_FIELDS))
    audit.record(db, actor, "project.archive", project, change)
    return project


def _ensure_code_free(db: Session, code: str) -> None:
    if db.scalar(select(Project.id).where(Project.code == code)) is not None:
        raise AppError(409, "project_code_taken", f"A project with code {code} exists.")


def _ensure_root_path_free(db: Session, root_path: str) -> None:
    if db.scalar(select(Project.id).where(Project.root_path == root_path)) is not None:
        raise AppError(
            409,
            "root_path_taken",
            f"Another project already uses {root_path}.",
            {"root_path": root_path},
        )
