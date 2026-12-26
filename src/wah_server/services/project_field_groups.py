"""The defined groups of a choice field's options, e.g. program categories (dev-docs/02)."""

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import ProjectField
from wah_server.models.config_bodies import FieldGroup
from wah_server.models.config_kinds import FieldGroupView
from wah_server.schemas.project_fields import GroupCreate, GroupUpdate
from wah_server.services import audit, config_store
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.field_items import add_item, change_item, changed_items, field_with
from wah_server.services.field_usage import ensure_unused

AUDITED_FIELDS = ["code", "label", "sort_order", "archived_at"]


def create_group(db: Session, actor: Actor, field_uuid: str, data: GroupCreate) -> FieldGroupView:
    """Add a group to a field that groups its options; its code locks once a project uses it."""
    field = get_by_uuid(db, ProjectField, field_uuid)
    if not field.group_key:
        raise AppError(422, "field_not_grouped", f"'{field.key}' doesn't group its options.")
    _ensure_code_free(field, data.code)
    group = FieldGroup(**data.model_dump())
    add_item(db, field, "groups", group)
    after = audit.snapshot(group, AUDITED_FIELDS)
    _audit(db, actor, "create", group.uuid, audit.Change(after=after))
    return _group(field, group.uuid)


def update_group(
    db: Session, actor: Actor, uuid: str, data: GroupUpdate, expected_version: int | None
) -> FieldGroupView:
    """Edit a group's display name or order, or its code while no project uses it."""
    field = field_with(db, "groups", uuid)
    group = _group(field, uuid)
    ensure_version(group, expected_version)
    changes = data.model_dump(exclude_unset=True)
    code = changes.get("code", group.code)
    if code != group.code:
        ensure_unused(group.projects_using, f"'{group.code}'")
        _ensure_code_free(field, code)
    options = [
        {**option, "group": code} if option["group"] == group.code else option
        for option in field.body["options"]
    ]
    groups = changed_items(field, "groups", uuid, changes)
    config_store.change(db, field, {"groups": groups, "options": options})
    return _saved(db, actor, "update", field, group)


def archive_group(
    db: Session, actor: Actor, uuid: str, expected_version: int | None
) -> FieldGroupView:
    """Stop offering a group for options. Options already in it keep it."""
    field = field_with(db, "groups", uuid)
    group = _group(field, uuid)
    if group.archived_at is not None:
        return group
    ensure_version(group, expected_version)
    change_item(db, field, "groups", uuid, {"archived_at": utcnow()})
    return _saved(db, actor, "archive", field, group)


def restore_group(db: Session, actor: Actor, uuid: str) -> FieldGroupView:
    """Offer an archived group again."""
    field = field_with(db, "groups", uuid)
    group = _group(field, uuid)
    change_item(db, field, "groups", uuid, {"archived_at": None})
    return _saved(db, actor, "restore", field, group)


def ensure_group(field: ProjectField, code: str | None) -> None:
    """422 unless the field has an active group with this code (None is fine)."""
    if code is None or any(g.code == code and g.archived_at is None for g in field.groups):
        return
    label = field.group_label or "group"
    raise AppError(422, "unknown_group", f"'{field.key}' has no {label} '{code}'.", {"group": code})


def _group(field: ProjectField, uuid: str) -> FieldGroupView:
    return next(g for g in field.groups if g.uuid == uuid)


def _saved(
    db: Session, actor: Actor, verb: str, field: ProjectField, old: FieldGroupView
) -> FieldGroupView:
    group = _group(field, old.uuid)
    before, after = (audit.snapshot(g, AUDITED_FIELDS) for g in (old, group))
    _audit(db, actor, verb, group.uuid, audit.diff(before, after))
    return group


def _audit(db: Session, actor: Actor, verb: str, uuid: str, change: audit.Change) -> None:
    ref = audit.EntityRef("project_field_group", uuid)
    audit.record(db, actor, f"project_field_group.{verb}", ref, change)


def _ensure_code_free(field: ProjectField, code: str) -> None:
    if any(group.code == code for group in field.groups):
        raise AppError(409, "group_code_taken", f"'{field.key}' already has '{code}'.")
