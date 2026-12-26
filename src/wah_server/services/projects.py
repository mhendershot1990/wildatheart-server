"""Creating, editing, archiving and reading projects (dev-docs/04 Projects and shoot metadata)."""

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import CardStatus, Offload, Project, ProjectStatus, StorageRoot
from wah_server.schemas.projects import ProjectCreate, ProjectUpdate
from wah_server.services import audit
from wah_server.services.common import PageRequest, ensure_version, get_by_uuid, paginate
from wah_server.services.path_profiles import effective_ocf_template, sync_project_ocf
from wah_server.services.project_field_values import apply_values
from wah_server.services.project_guard import ensure_active
from wah_server.services.project_refile import follows_template, refile, rename_code
from wah_server.services.project_root import name_project_folder

AUDITED_FIELDS = [
    "code",
    "name",
    "client",
    "status",
    "storage_root_key",
    "root_path",
    "default_fps",
    "required_copies",
    "destination_template",
    "fields",
    "archived_at",
]


@dataclass(frozen=True)
class ProjectSummary:
    project: Project
    rolls_by_status: dict[CardStatus, int]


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
        select(Offload.card_status, func.count())
        .where(Offload.project_id == project.id)
        .group_by(Offload.card_status)
    )
    counts = dict.fromkeys(CardStatus, 0)
    for status, count in rows:
        counts[status] = count
    return ProjectSummary(project=project, rolls_by_status=counts)


def create_project(db: Session, actor: Actor, data: ProjectCreate) -> Project:
    """Create a project record and name its folder. The folders are made by the launcher."""
    _ensure_code_free(db, data.code)
    project = Project(
        **data.model_dump(exclude={"root_path", "fields", "destination_template"}),
        destination_template=data.destination_template or effective_ocf_template(db),
        created_by=actor.user_id,
    )
    apply_values(db, project, dict(data.fields), creating=True)
    name_project_folder(db, project, data.root_path)
    _ensure_root_path_free(db, project.storage_root, project.root_path)
    db.add(project)
    db.flush()
    after = audit.snapshot(project, AUDITED_FIELDS)
    audit.record(db, actor, "project.create", project, audit.Change(after=after))
    sync_project_ocf(db, actor, project)
    return project


def update_project(
    db: Session, actor: Actor, uuid: str, data: ProjectUpdate, expected_version: int | None
) -> Project:
    """Edit an active project. Until it has files, its code can change and its folder follows."""
    project = get_by_uuid(db, Project, uuid)
    ensure_version(project, expected_version)
    ensure_active(project)
    before = audit.snapshot(project, AUDITED_FIELDS)
    auto = follows_template(db, project)  # before the edit: was it the template's folder?
    changes = data.model_dump(exclude_unset=True)
    rename_code(db, project, changes.pop("code", None))
    apply_values(db, project, changes.pop("fields", None) or {}, creating=False)
    manual_path = changes.pop("root_path", None)
    for field, value in changes.items():
        setattr(project, field, value)
    refile(db, project, manual_path, auto=auto)
    db.flush()
    # Raising required_copies will need recompute_* once files exist (phase 3).
    change = audit.diff(before, audit.snapshot(project, AUDITED_FIELDS))
    audit.record(db, actor, "project.update", project, change)
    if "destination_template" in (change.after or {}):
        sync_project_ocf(db, actor, project)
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


def _ensure_root_path_free(db: Session, storage_root: StorageRoot, root_path: str) -> None:
    stmt = select(Project.id).where(
        Project.storage_root_id == storage_root.id, Project.root_path == root_path
    )
    if db.scalar(stmt) is not None:
        raise AppError(
            409,
            "root_path_taken",
            f"Another project already uses {root_path}.",
            {"root_path": root_path},
        )
