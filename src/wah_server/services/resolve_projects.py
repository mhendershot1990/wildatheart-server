"""Resolve project references, one or more per wah project (dev-docs/02 config)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import Project, ResolveProject, ResolveProjectKind
from wah_server.models.config_bodies import ResolveProjectBody
from wah_server.paths import UnsafePathError
from wah_server.schemas.resolve_projects import ResolveProjectCreate, ResolveProjectUpdate
from wah_server.services import audit, config_store
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.path_templates import effective_path_template
from wah_server.services.project_guard import ensure_active
from wah_server.services.project_variables import project_values
from wah_server.templates import fill

AUDITED_FIELDS = [*ResolveProjectBody.model_fields, "key", "archived_at"]


def list_for_project(
    db: Session, project_uuid: str, *, include_archived: bool = False
) -> list[ResolveProject]:
    """A project's Resolve projects, main first."""
    project = get_by_uuid(db, Project, project_uuid)
    found = config_store.rows(db, ResolveProject, project, archived=include_archived)
    return sorted(found, key=lambda r: not r.is_main)


def list_all(db: Session) -> list[ResolveProject]:
    """Every project's Resolve projects (the admin page), by project code and key."""
    stmt = (
        select(ResolveProject)
        .join(ResolveProject.project)
        .order_by(Project.code, ResolveProject.key)
    )
    return list(db.scalars(stmt))


def pick(db: Session, project: Project, key: str | None) -> ResolveProject:
    """The Resolve project a job uses: the one named, else the project's main one."""
    active = config_store.rows(db, ResolveProject, project)
    found = next((r for r in active if (r.key == key if key else r.is_main)), None)
    if found is None:
        wanted = f"Resolve project '{key}'" if key else "main Resolve project"
        raise AppError(
            422,
            "no_resolve_project",
            f"Project {project.code} has no {wanted}.",
            {"project": project.uuid, "resolve_project": key},
        )
    return found


def resolve_project_name(db: Session, reference: ResolveProject) -> str:
    """The Resolve project name: its template filled with the project's variables."""
    try:
        return fill(reference.project_name, project_values(db, reference.project))
    except UnsafePathError as error:
        raise AppError(422, "missing_variables", f"Resolve project name: {error}") from error


def create_reference(
    db: Session, actor: Actor, project_uuid: str, data: ResolveProjectCreate
) -> ResolveProject:
    """Add a Resolve project to a wah project; the first one becomes its main one."""
    project = get_by_uuid(db, Project, project_uuid)
    ensure_active(project)
    if config_store.find(db, ResolveProject, data.key, project) is not None:
        raise AppError(409, "resolve_project_key_taken", f"'{data.key}' exists in this project.")
    body = data.model_dump(exclude={"key"})
    if not list_for_project(db, project.uuid):
        body["is_main"] = True
    reference = config_store.build(ResolveProject, data.key, body, project)
    _check(db, reference)
    if reference.is_main:
        _clear_main(db, project)
    db.add(reference)
    db.flush()
    after = audit.snapshot(reference, AUDITED_FIELDS)
    audit.record(db, actor, "resolve_project.create", reference, audit.Change(after=after))
    return reference


def update_reference(
    db: Session, actor: Actor, uuid: str, data: ResolveProjectUpdate, expected_version: int | None
) -> ResolveProject:
    """Edit a Resolve project reference; the whole result is checked again."""
    reference = get_by_uuid(db, ResolveProject, uuid)
    ensure_version(reference, expected_version)
    ensure_active(reference.project)
    before = audit.snapshot(reference, AUDITED_FIELDS)
    changes = data.model_dump(exclude_unset=True)
    if changes.get("is_main") and not reference.is_main:
        _clear_main(db, reference.project)
    config_store.change(db, reference, changes)
    _check(db, reference)
    change = audit.diff(before, audit.snapshot(reference, AUDITED_FIELDS))
    audit.record(db, actor, "resolve_project.update", reference, change)
    return reference


def archive_reference(
    db: Session, actor: Actor, uuid: str, expected_version: int | None
) -> ResolveProject:
    """Stop new jobs using a Resolve project; jobs already sent keep it."""
    reference = get_by_uuid(db, ResolveProject, uuid)
    if reference.archived_at is not None:
        return reference
    ensure_version(reference, expected_version)
    reference.archived_at = utcnow()
    config_store.change(db, reference, {"is_main": False})
    audit.record(db, actor, "resolve_project.archive", reference)
    return reference


def _check(db: Session, reference: ResolveProject) -> None:
    """The name fills in from the project's variables; the media path template exists."""
    resolve_project_name(db, reference)
    if reference.kind is ResolveProjectKind.CLOUD and reference.cloud_media_template:
        effective_path_template(db, reference.project, reference.cloud_media_template)


def _clear_main(db: Session, project: Project) -> None:
    for reference in config_store.rows(db, ResolveProject, project):
        if reference.is_main:
            config_store.change(db, reference, {"is_main": False})
