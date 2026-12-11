"""Resolve project references, one or more per wah project (dev-docs/10 resolve_projects)."""

from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import Project, ResolveProject, ResolveProjectKind
from wah_server.paths import UnsafePathError
from wah_server.schemas.resolve_projects import (
    ResolveProjectCreate,
    ResolveProjectFields,
    ResolveProjectOut,
    ResolveProjectUpdate,
)
from wah_server.services import audit
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.path_profiles import effective_profile
from wah_server.services.project_guard import ensure_active
from wah_server.services.project_variables import project_values
from wah_server.templates import fill

AUDITED_FIELDS = [*ResolveProjectFields.model_fields, "key", "archived_at"]


def list_for_project(
    db: Session, project_uuid: str, *, include_archived: bool = False
) -> list[ResolveProject]:
    """A project's Resolve projects, main first."""
    project = get_by_uuid(db, Project, project_uuid)
    stmt = select(ResolveProject).where(ResolveProject.project_id == project.id)
    if not include_archived:
        stmt = stmt.where(ResolveProject.archived_at.is_(None))
    return list(db.scalars(stmt.order_by(ResolveProject.is_main.desc(), ResolveProject.key)))


def list_all(db: Session) -> list[ResolveProject]:
    """Every project's Resolve projects (the admin page), by project code and key."""
    stmt = select(ResolveProject).join(Project).order_by(Project.code, ResolveProject.key)
    return list(db.scalars(stmt))


def pick(db: Session, project: Project, key: str | None) -> ResolveProject:
    """The Resolve project a job uses: the one named, else the project's main one."""
    stmt = select(ResolveProject).where(
        ResolveProject.project_id == project.id, ResolveProject.archived_at.is_(None)
    )
    stmt = stmt.where(ResolveProject.key == key) if key else stmt.where(ResolveProject.is_main)
    found = db.scalar(stmt)
    if found is None:
        wanted = f"Resolve project '{key}'" if key else "main Resolve project"
        raise AppError(
            422,
            "no_resolve_project",
            f"Project {project.code} has no {wanted}.",
            {"project": project.uuid, "resolve_project": key},
        )
    return found


def resolve_project_name(reference: ResolveProject) -> str:
    """The Resolve project name: its template filled with the project's variables."""
    try:
        return fill(reference.project_name, project_values(reference.project))
    except UnsafePathError as error:
        raise AppError(422, "missing_variables", f"Resolve project name: {error}") from error


def create_reference(
    db: Session, actor: Actor, project_uuid: str, data: ResolveProjectCreate
) -> ResolveProject:
    """Add a Resolve project to a wah project; the first one becomes its main one."""
    project = get_by_uuid(db, Project, project_uuid)
    ensure_active(project)
    taken = select(ResolveProject.id).where(
        ResolveProject.project_id == project.id, ResolveProject.key == data.key
    )
    if db.scalar(taken) is not None:
        raise AppError(409, "resolve_project_key_taken", f"'{data.key}' exists in this project.")
    reference = ResolveProject(project=project, **data.model_dump())
    if not list_for_project(db, project.uuid):
        reference.is_main = True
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
    merged: dict[str, Any] = {**ResolveProjectOut.model_validate(reference).model_dump()}
    merged.update(data.model_dump(exclude_unset=True))
    try:
        checked = ResolveProjectFields.model_validate(
            {k: merged[k] for k in ResolveProjectFields.model_fields}
        )
    except ValueError as error:
        raise AppError(422, "validation_failed", str(error)) from error
    if checked.is_main and not reference.is_main:
        _clear_main(db, reference.project)
    for field, value in checked.model_dump().items():
        setattr(reference, field, value)
    _check(db, reference)
    db.flush()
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
    reference.is_main = False
    db.flush()
    audit.record(db, actor, "resolve_project.archive", reference)
    return reference


def _check(db: Session, reference: ResolveProject) -> None:
    """The name fills in from the project's variables; the media profile exists."""
    resolve_project_name(reference)
    if reference.kind is ResolveProjectKind.CLOUD and reference.cloud_media_profile:
        effective_profile(db, reference.project, reference.cloud_media_profile)


def _clear_main(db: Session, project: Project) -> None:
    db.execute(
        update(ResolveProject)
        .where(ResolveProject.project_id == project.id, ResolveProject.is_main)
        .values(is_main=False, version=ResolveProject.version + 1)
        .execution_options(synchronize_session="fetch")
    )
