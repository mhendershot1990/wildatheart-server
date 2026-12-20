"""The defined groups of a choice field's options, e.g. program categories (dev-docs/02)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import ProjectField, ProjectFieldGroup
from wah_server.schemas.project_fields import GroupCreate, GroupUpdate
from wah_server.services import audit
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.field_usage import ensure_unused

AUDITED_FIELDS = ["code", "label", "sort_order", "archived_at"]


def create_group(
    db: Session, actor: Actor, field_uuid: str, data: GroupCreate
) -> ProjectFieldGroup:
    """Add a group to a field that groups its options; its code locks once a project uses it."""
    field = get_by_uuid(db, ProjectField, field_uuid)
    if not field.group_key:
        raise AppError(422, "field_not_grouped", f"'{field.key}' doesn't group its options.")
    _ensure_code_free(db, field, data.code)
    group = ProjectFieldGroup(**data.model_dump(), field=field)
    db.add(group)
    db.flush()
    after = audit.snapshot(group, AUDITED_FIELDS)
    audit.record(db, actor, "project_field_group.create", group, audit.Change(after=after))
    return group


def update_group(
    db: Session, actor: Actor, uuid: str, data: GroupUpdate, expected_version: int | None
) -> ProjectFieldGroup:
    """Edit a group's display name or order, or its code while no project uses it."""
    group = get_by_uuid(db, ProjectFieldGroup, uuid)
    ensure_version(group, expected_version)
    changes = data.model_dump(exclude_unset=True)
    if changes.get("code", group.code) == group.code:
        changes.pop("code", None)
    else:
        ensure_unused(group.projects_using, f"'{group.code}'")
        _ensure_code_free(db, group.field, changes["code"])
    before = audit.snapshot(group, AUDITED_FIELDS)
    for name, value in changes.items():
        setattr(group, name, value)
    db.flush()
    change = audit.diff(before, audit.snapshot(group, AUDITED_FIELDS))
    audit.record(db, actor, "project_field_group.update", group, change)
    return group


def archive_group(
    db: Session, actor: Actor, uuid: str, expected_version: int | None
) -> ProjectFieldGroup:
    """Stop offering a group for options. Options already in it keep it."""
    group = get_by_uuid(db, ProjectFieldGroup, uuid)
    if group.archived_at is not None:
        return group
    ensure_version(group, expected_version)
    before = audit.snapshot(group, AUDITED_FIELDS)
    group.archived_at = utcnow()
    db.flush()
    change = audit.diff(before, audit.snapshot(group, AUDITED_FIELDS))
    audit.record(db, actor, "project_field_group.archive", group, change)
    return group


def find_group(field: ProjectField, code: str | None) -> ProjectFieldGroup | None:
    """The field's active group with this code (None for None); 422 if there is none."""
    if code is None:
        return None
    for group in field.groups:
        if group.code == code and group.archived_at is None:
            return group
    label = field.group_label or "group"
    raise AppError(422, "unknown_group", f"'{field.key}' has no {label} '{code}'.", {"group": code})


def _ensure_code_free(db: Session, field: ProjectField, code: str) -> None:
    taken = select(ProjectFieldGroup.id).where(
        ProjectFieldGroup.field_id == field.id, ProjectFieldGroup.code == code
    )
    if db.scalar(taken) is not None:
        raise AppError(409, "group_code_taken", f"'{field.key}' already has '{code}'.")
