"""A choice field's options and groups: they live in the field's row, edited one by one."""

from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import ProjectField
from wah_server.models.config_bodies import FieldGroup, FieldOption
from wah_server.services import config_store

ItemList = Literal["options", "groups"]


def field_with(db: Session, items: ItemList, uuid: str) -> ProjectField:
    """The field one of whose options (or groups) has this uuid; 404 if none has."""
    for field in db.scalars(select(ProjectField)):
        if any(item["uuid"] == uuid for item in field.body[items]):
            return field
    raise AppError(404, "not_found", f"No project field {items.removesuffix('s')} with that id.")


def add_item(
    db: Session, field: ProjectField, items: ItemList, item: FieldOption | FieldGroup
) -> None:
    """Append an option or group to the field."""
    config_store.change(db, field, {items: [*field.body[items], item.model_dump()]})


def change_item(
    db: Session, field: ProjectField, items: ItemList, uuid: str, changes: dict[str, Any]
) -> None:
    """Edit one option or group in place and count its version up."""
    config_store.change(db, field, {items: changed_items(field, items, uuid, changes)})


def changed_items(
    field: ProjectField, items: ItemList, uuid: str, changes: dict[str, Any]
) -> list[dict[str, Any]]:
    """The field's options or groups with one of them edited (not saved)."""
    return [_changed(item, changes) if item["uuid"] == uuid else item for item in field.body[items]]


def _changed(item: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    changed = {**item, **changes}
    return item if changed == item else {**changed, "version": item["version"] + 1}
