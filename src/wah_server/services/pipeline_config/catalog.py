"""Import sections for asset types, storage roots and project fields with their options."""

from typing import Any

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import PRIMARY_ROOT, ProjectField
from wah_server.schemas.assets import AssetTypeUpdate
from wah_server.schemas.pipeline import ProjectFieldConfig
from wah_server.schemas.project_fields import (
    GroupUpdate,
    OptionUpdate,
    ProjectFieldCreate,
    ProjectFieldUpdate,
)
from wah_server.schemas.storage import StorageRootUpdate
from wah_server.services import (
    asset_types,
    project_field_groups,
    project_field_options,
    project_fields,
    storage_roots,
)
from wah_server.services.pipeline_config.keyed import Section


def asset_type_section(db: Session, actor: Actor) -> Section:
    """Asset types by key; the built-in ocf/proxy are left alone."""
    rows = {t.key: t for t in asset_types.list_asset_types(db, include_archived=True)}
    return Section(
        entity="asset_type",
        rows=rows,
        editable=["label", "description"],
        create=lambda item: asset_types.create_asset_type(db, actor, item),
        update=lambda row, diff: asset_types.update_asset_type(
            db, actor, row.uuid, AssetTypeUpdate(**diff), None
        ),
        archive=lambda row: asset_types.archive_asset_type(db, actor, row.uuid, None),
        protected=lambda row: row.is_system,
    )


def storage_root_section(db: Session, actor: Actor) -> Section:
    """Storage roots by key; `primary` can be relabelled but never archived."""
    rows = {r.key: r for r in storage_roots.list_roots(db, include_archived=True)}
    return Section(
        entity="storage_root",
        rows=rows,
        editable=["label", "description"],
        create=lambda item: storage_roots.create_root(db, actor, item),
        update=lambda row, diff: storage_roots.update_root(
            db, actor, row.uuid, StorageRootUpdate(**diff), None
        ),
        archive=lambda row: storage_roots.archive_root(db, actor, row.uuid, None),
        archivable=lambda row: row.key != PRIMARY_ROOT,
    )


def field_section(db: Session, actor: Actor) -> Section:
    """Project fields by key. A field's type is permanent, so a changed type is refused."""
    rows = {f.key: f for f in project_fields.list_fields(db, include_archived=True)}
    return Section(
        entity="project_field",
        rows=rows,
        editable=["label", "required", "pattern", "sort_order", "group_key", "group_label"],
        create=lambda item: project_fields.create_field(
            db, actor, ProjectFieldCreate(**item.model_dump(exclude={"groups", "options"}))
        ),
        update=lambda row, diff: project_fields.update_field(
            db, actor, row.uuid, ProjectFieldUpdate(**diff), None
        ),
        archive=lambda row: project_fields.archive_field(db, actor, row.uuid, None),
    )


def check_field_types(section: Section, items: list[ProjectFieldConfig]) -> None:
    """422 if the file changes an existing field's type."""
    for item in items:
        row = section.rows.get(item.key)
        if row is not None and row.field_type is not item.field_type:
            raise AppError(
                422,
                "immutable_in_import",
                f"project_field {item.key}: type can't change from {row.field_type.value} "
                f"to {item.field_type.value}; use a new key.",
            )


def option_section(db: Session, actor: Actor, field: ProjectField) -> Section:
    """One choice field's options, by value."""
    rows: dict[str, Any] = {o.value: o for o in field.options}
    return Section(
        entity="project_field_option",
        rows=rows,
        editable=["label", "sort_order", "attributes", "group"],
        create=lambda item: project_field_options.create_option(db, actor, field.uuid, item),
        update=lambda row, diff: project_field_options.update_option(
            db, actor, row.uuid, OptionUpdate(**diff), None
        ),
        archive=lambda row: project_field_options.archive_option(db, actor, row.uuid, None),
        restore=lambda row: project_field_options.restore_option(db, actor, row.uuid),
        prefix=f"{field.key}.",
    )


def group_section(db: Session, actor: Actor, field: ProjectField) -> Section:
    """One choice field's groups (e.g. program categories), by code."""
    rows: dict[str, Any] = {g.code: g for g in field.groups}
    return Section(
        entity="project_field_group",
        rows=rows,
        editable=["label", "sort_order"],
        create=lambda item: project_field_groups.create_group(db, actor, field.uuid, item),
        update=lambda row, diff: project_field_groups.update_group(
            db, actor, row.uuid, GroupUpdate(**diff), None
        ),
        archive=lambda row: project_field_groups.archive_group(db, actor, row.uuid, None),
        restore=lambda row: project_field_groups.restore_group(db, actor, row.uuid),
        prefix=f"{field.key}.",
    )
