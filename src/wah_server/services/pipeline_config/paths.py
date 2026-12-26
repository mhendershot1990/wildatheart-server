"""Import sections for studio-wide path templates and offload templates."""

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import PathTemplate
from wah_server.schemas.assets import PathTemplateCreate, PathTemplateUpdate
from wah_server.schemas.offload_templates import TemplateUpdate
from wah_server.services import config_store, offload_templates, path_templates
from wah_server.services.pipeline_config.keyed import Section


def path_template_section(db: Session, actor: Actor) -> Section:
    """Studio path templates by key, archived ones included."""
    rows = {p.key: p for p in config_store.rows(db, PathTemplate, archived=True)}
    return Section(
        entity="path_template",
        rows=rows,
        editable=["label", "folder", "file_name", "storage_root", "create_on_project_start"],
        create=lambda item: path_templates.create_path_template(db, actor, item),
        update=lambda row, diff: path_templates.update_path_template(
            db, actor, row.uuid, PathTemplateUpdate(**diff), None
        ),
        archive=lambda row: path_templates.archive_path_template(db, actor, row.uuid, None),
        archivable=lambda row: not path_templates.names_project_folders(db, row),
    )


def check_path_template_types(section: Section, items: list[PathTemplateCreate]) -> None:
    """422 if the file changes an existing path template's type or asset type (permanent)."""
    for item in items:
        row = section.rows.get(item.key)
        if row is None:
            continue
        old, new = (row.type, row.asset_type_key), (item.type, item.asset_type)
        if old != new:
            raise AppError(
                422,
                "immutable_in_import",
                f"path_template {item.key}: its type and asset type can't change; use a new key.",
            )


def template_section(db: Session, actor: Actor) -> Section:
    """Studio-wide offload templates by key; the rules are compared as a whole."""
    rows = {t.key: t for t in offload_templates.list_templates(db, include_archived=True)}
    return Section(
        entity="offload_template",
        rows=rows,
        editable=["label", "layout", "rules", "destinations", "verify_mode", "extra_checksums"],
        create=lambda item: offload_templates.create_template(db, actor, item),
        update=lambda row, diff: offload_templates.update_template(
            db, actor, row.uuid, TemplateUpdate(**diff), None
        ),
        archive=lambda row: offload_templates.archive_template(db, actor, row.uuid, None),
    )
