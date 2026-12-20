"""Admin-defined project fields: list, add, edit, archive (dev-docs/02 project_fields)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import FieldType, ProjectField
from wah_server.schemas.project_fields import ProjectFieldCreate, ProjectFieldUpdate
from wah_server.services import audit
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.field_usage import ensure_unused
from wah_server.services.template_rename import rename_variable

AUDITED_FIELDS = [
    "key",
    "label",
    "field_type",
    "required",
    "pattern",
    "sort_order",
    "group_key",
    "group_label",
    "archived_at",
]


def list_fields(db: Session, *, include_archived: bool = False) -> list[ProjectField]:
    """Fields in form order (sort order, then key); archived ones only when asked for."""
    stmt = select(ProjectField).order_by(ProjectField.sort_order, ProjectField.key)
    if not include_archived:
        stmt = stmt.where(ProjectField.archived_at.is_(None))
    return list(db.scalars(stmt))


def create_field(db: Session, actor: Actor, data: ProjectFieldCreate) -> ProjectField:
    """Add a field; its key and type are permanent."""
    if db.scalar(select(ProjectField.id).where(ProjectField.key == data.key)) is not None:
        raise AppError(409, "field_key_taken", f"A field '{data.key}' exists.")
    field = ProjectField(**data.model_dump())
    db.add(field)
    db.flush()
    after = audit.snapshot(field, AUDITED_FIELDS)
    audit.record(db, actor, "project_field.create", field, audit.Change(after=after))
    return field


def update_field(
    db: Session, actor: Actor, uuid: str, data: ProjectFieldUpdate, expected_version: int | None
) -> ProjectField:
    """Edit a field. Values already stored are kept, even if they no longer match."""
    field = get_by_uuid(db, ProjectField, uuid)
    ensure_version(field, expected_version)
    changes = data.model_dump(exclude_unset=True)
    if changes.get("pattern") is not None and field.field_type is not FieldType.TEXT:
        raise AppError(422, "validation_failed", "Only text fields can have a pattern.")
    before = audit.snapshot(field, AUDITED_FIELDS)
    _rename_key(db, field, changes)
    _rename_group_key(db, field, changes)
    for name, value in changes.items():
        setattr(field, name, value)
    db.flush()
    change = audit.diff(before, audit.snapshot(field, AUDITED_FIELDS))
    audit.record(db, actor, "project_field.update", field, change)
    return field


def archive_field(
    db: Session, actor: Actor, uuid: str, expected_version: int | None
) -> ProjectField:
    """Hide a field from new projects. Stored values stay and still fill templates."""
    field = get_by_uuid(db, ProjectField, uuid)
    if field.archived_at is not None:
        return field
    ensure_version(field, expected_version)
    before = audit.snapshot(field, AUDITED_FIELDS)
    field.archived_at = utcnow()
    db.flush()
    change = audit.diff(before, audit.snapshot(field, AUDITED_FIELDS))
    audit.record(db, actor, "project_field.archive", field, change)
    return field


def _rename_key(db: Session, field: ProjectField, changes: dict[str, object]) -> None:
    """A new key while no project uses the field; saved templates follow it."""
    key = changes.pop("key", None)
    if not isinstance(key, str) or key == field.key:
        return
    ensure_unused(field.projects_using, f"'{field.key}'")
    if db.scalar(select(ProjectField.id).where(ProjectField.key == key)) is not None:
        raise AppError(409, "field_key_taken", f"A field '{key}' exists.")
    rename_variable(db, field.key, key, dotted=True)
    field.key = key


def _rename_group_key(db: Session, field: ProjectField, changes: dict[str, object]) -> None:
    """Group options (choice fields only), or rename the group token while it's unused."""
    key = changes.pop("group_key", None)
    if not isinstance(key, str) or key == field.group_key:
        return
    if field.field_type is not FieldType.CHOICE:
        raise AppError(422, "validation_failed", "Only choice fields can group their options.")
    if any(key in option.attributes for option in field.options):
        raise AppError(422, "attribute_is_group", f"Some options have a '{key}' attribute.")
    if field.group_key:
        ensure_unused(field.projects_using, f"'{{{field.key}.{field.group_key}}}'")
        rename_variable(db, f"{field.key}.{field.group_key}", f"{field.key}.{key}", dotted=False)
    field.group_key = key
