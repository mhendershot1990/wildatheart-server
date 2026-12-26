"""The managed option list of a `choice` field (dev-docs/02 config, project_field)."""

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import FieldType, ProjectField
from wah_server.models.config_bodies import FieldOption
from wah_server.models.config_kinds import FieldOptionView
from wah_server.schemas.project_fields import OptionCreate, OptionUpdate
from wah_server.services import audit
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.field_items import add_item, change_item, field_with
from wah_server.services.field_usage import ensure_unused
from wah_server.services.project_field_groups import ensure_group

AUDITED_FIELDS = [
    "field_key",
    "value",
    "label",
    "sort_order",
    "attributes",
    "group",
    "archived_at",
]


def create_option(
    db: Session, actor: Actor, field_uuid: str, data: OptionCreate
) -> FieldOptionView:
    """Add an option to a choice field; its value locks once a project uses it."""
    field = get_by_uuid(db, ProjectField, field_uuid)
    if field.field_type is not FieldType.CHOICE:
        raise AppError(422, "not_a_choice_field", f"'{field.key}' isn't a choice field.")
    _ensure_value_free(field, data.value)
    _check_attributes(field, data.attributes)
    ensure_group(field, data.group)
    new = FieldOption(**data.model_dump())
    add_item(db, field, "options", new)
    option = _option(field, new.uuid)
    after = audit.snapshot(option, AUDITED_FIELDS)
    _audit(db, actor, "create", option.uuid, audit.Change(after=after))
    return option


def update_option(
    db: Session, actor: Actor, uuid: str, data: OptionUpdate, expected_version: int | None
) -> FieldOptionView:
    """Edit an option's label, order, group or attributes; its value while no project uses it."""
    field = field_with(db, "options", uuid)
    option = _option(field, uuid)
    ensure_version(option, expected_version)
    changes = data.model_dump(exclude_unset=True)
    if changes.get("value", option.value) != option.value:
        ensure_unused(option.projects_using, f"'{option.value}'")
        _ensure_value_free(field, changes["value"])
    if "group" in changes:
        ensure_group(field, changes["group"])
    if "attributes" in changes:
        _check_attributes(field, changes["attributes"])
    change_item(db, field, "options", uuid, changes)
    return _saved(db, actor, "update", field, option)


def archive_option(
    db: Session, actor: Actor, uuid: str, expected_version: int | None
) -> FieldOptionView:
    """Stop offering an option. Projects that chose it keep it."""
    field = field_with(db, "options", uuid)
    option = _option(field, uuid)
    if option.archived_at is not None:
        return option
    ensure_version(option, expected_version)
    change_item(db, field, "options", uuid, {"archived_at": utcnow()})
    return _saved(db, actor, "archive", field, option)


def restore_option(db: Session, actor: Actor, uuid: str) -> FieldOptionView:
    """Offer an archived option again."""
    field = field_with(db, "options", uuid)
    option = _option(field, uuid)
    change_item(db, field, "options", uuid, {"archived_at": None})
    return _saved(db, actor, "restore", field, option)


def _option(field: ProjectField, uuid: str) -> FieldOptionView:
    return next(o for o in field.options if o.uuid == uuid)


def _saved(
    db: Session, actor: Actor, verb: str, field: ProjectField, old: FieldOptionView
) -> FieldOptionView:
    option = _option(field, old.uuid)
    before, after = (audit.snapshot(o, AUDITED_FIELDS) for o in (old, option))
    _audit(db, actor, verb, option.uuid, audit.diff(before, after))
    return option


def _audit(db: Session, actor: Actor, verb: str, uuid: str, change: audit.Change) -> None:
    ref = audit.EntityRef("project_field_option", uuid)
    audit.record(db, actor, f"project_field_option.{verb}", ref, change)


def _check_attributes(field: ProjectField, attributes: dict[str, str]) -> None:
    # {program.category} comes from the option's group, so an attribute can't shadow it.
    if field.group_key and field.group_key in attributes:
        raise AppError(
            422,
            "attribute_is_group",
            f"'{field.group_key}' is {field.group_label or 'the group'}: pick it, don't type it.",
        )


def _ensure_value_free(field: ProjectField, value: str) -> None:
    if any(option.value == value for option in field.options):
        raise AppError(409, "option_value_taken", f"'{field.key}' already has '{value}'.")
