"""Import sections for studio-wide path templates and workflows."""

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import PathTemplate
from wah_server.schemas.assets import PathTemplateCreate, PathTemplateUpdate
from wah_server.schemas.workflows import WorkflowUpdate
from wah_server.services import config_store, path_templates, workflows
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
    """422 if the file changes an existing path template's type (permanent)."""
    for item in items:
        row = section.rows.get(item.key)
        if row is None:
            continue
        if row.type is not item.type:
            raise AppError(
                422,
                "immutable_in_import",
                f"path_template {item.key}: its type can't change; use a new key.",
            )


def workflow_section(db: Session, actor: Actor) -> Section:
    """Studio-wide workflows by key; the steps are compared as a whole."""
    rows = {t.key: t for t in workflows.list_workflows(db, include_archived=True)}
    return Section(
        entity="workflow",
        rows=rows,
        editable=["label", "filter", "steps", "destinations", "verify_mode", "extra_checksums"],
        create=lambda item: workflows.create_workflow(db, actor, item),
        update=lambda row, diff: workflows.update_workflow(
            db, actor, row.uuid, WorkflowUpdate(**diff), None
        ),
        archive=lambda row: workflows.archive_workflow(db, actor, row.uuid, None),
    )
