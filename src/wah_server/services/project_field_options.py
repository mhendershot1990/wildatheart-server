"""The managed option list of a `choice` field (dev-docs/02 project_field_options)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import FieldType, ProjectField, ProjectFieldOption
from wah_server.schemas.project_fields import OptionCreate, OptionUpdate
from wah_server.services import audit
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.field_usage import ensure_unused
from wah_server.services.project_field_groups import find_group

AUDITED_FIELDS = [
    "field_key",
    "value",
    "label",
    "sort_order",
    "attributes",
    "group_code",
    "archived_at",
]


def create_option(
    db: Session, actor: Actor, field_uuid: str, data: OptionCreate
) -> ProjectFieldOption:
    """Add an option to a choice field; its value locks once a project uses it."""
    field = get_by_uuid(db, ProjectField, field_uuid)
    if field.field_type is not FieldType.CHOICE:
        raise AppError(422, "not_a_choice_field", f"'{field.key}' isn't a choice field.")
    _ensure_value_free(db, field, data.value)
    _check_attributes(field, data.attributes)
    group = find_group(field, data.group)
    option = ProjectFieldOption(**data.model_dump(exclude={"group"}), field=field, group=group)
    db.add(option)
    db.flush()
    after = audit.snapshot(option, AUDITED_FIELDS)
    audit.record(db, actor, "project_field_option.create", option, audit.Change(after=after))
    return option


def update_option(
    db: Session, actor: Actor, uuid: str, data: OptionUpdate, expected_version: int | None
) -> ProjectFieldOption:
    """Edit an option's label, order, group or attributes; its value while no project uses it."""
    option = get_by_uuid(db, ProjectFieldOption, uuid)
    ensure_version(option, expected_version)
    before = audit.snapshot(option, AUDITED_FIELDS)
    changes = data.model_dump(exclude_unset=True)
    if changes.get("value", option.value) == option.value:
        changes.pop("value", None)
    else:
        ensure_unused(option.projects_using, f"'{option.value}'")
        _ensure_value_free(db, option.field, changes["value"])
    if "group" in changes:
        option.group = find_group(option.field, changes.pop("group"))
    if "attributes" in changes:
        _check_attributes(option.field, changes["attributes"])
    for name, value in changes.items():
        setattr(option, name, value)
    db.flush()
    change = audit.diff(before, audit.snapshot(option, AUDITED_FIELDS))
    audit.record(db, actor, "project_field_option.update", option, change)
    return option


def archive_option(
    db: Session, actor: Actor, uuid: str, expected_version: int | None
) -> ProjectFieldOption:
    """Stop offering an option. Projects that chose it keep it."""
    option = get_by_uuid(db, ProjectFieldOption, uuid)
    if option.archived_at is not None:
        return option
    ensure_version(option, expected_version)
    before = audit.snapshot(option, AUDITED_FIELDS)
    option.archived_at = utcnow()
    db.flush()
    change = audit.diff(before, audit.snapshot(option, AUDITED_FIELDS))
    audit.record(db, actor, "project_field_option.archive", option, change)
    return option


def _check_attributes(field: ProjectField, attributes: dict[str, str]) -> None:
    # {program.category} comes from the option's group, so an attribute can't shadow it.
    if field.group_key and field.group_key in attributes:
        raise AppError(
            422,
            "attribute_is_group",
            f"'{field.group_key}' is {field.group_label or 'the group'}: pick it, don't type it.",
        )


def _ensure_value_free(db: Session, field: ProjectField, value: str) -> None:
    taken = select(ProjectFieldOption.id).where(
        ProjectFieldOption.field_id == field.id, ProjectFieldOption.value == value
    )
    if db.scalar(taken) is not None:
        raise AppError(409, "option_value_taken", f"'{field.key}' already has '{value}'.")
