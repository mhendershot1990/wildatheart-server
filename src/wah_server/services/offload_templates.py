"""Offload templates: list, add, edit, archive, and picking one (dev-docs/03 Offload templates)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import OffloadTemplate, PathTemplate, Project
from wah_server.models.config_bodies.offload_templates import OffloadRule
from wah_server.schemas.offload_templates import TemplateCreate, TemplateUpdate
from wah_server.services import audit, config_store
from wah_server.services.asset_types import get_active_type
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.project_guard import ensure_active

AUDITED_FIELDS = [
    "project_uuid",
    "key",
    "label",
    "layout",
    "rules_json",
    "destinations",
    "verify_mode",
    "extra_checksums",
    "archived_at",
]


def list_templates(db: Session, *, include_archived: bool = False) -> list[OffloadTemplate]:
    """The studio-wide templates by key."""
    return config_store.rows(db, OffloadTemplate, archived=include_archived)


def every_template(db: Session) -> list[OffloadTemplate]:
    """Studio-wide and project templates, archived ones too, for the admin page."""
    order = (OffloadTemplate.project_id, OffloadTemplate.key)
    return list(db.scalars(select(OffloadTemplate).order_by(*order)))


def templates_for(db: Session, project_uuid: str) -> list[OffloadTemplate]:
    """What the user can pick from in a project: its own templates first, then the studio's."""
    project = get_by_uuid(db, Project, project_uuid)
    return config_store.rows(db, OffloadTemplate, project) + list_templates(db)


def usable_template(db: Session, project: Project, uuid: str | None) -> OffloadTemplate | None:
    """The template picked for an offload of this project."""
    if uuid is None:
        return None
    template = get_by_uuid(db, OffloadTemplate, uuid)
    if template.project_id not in {None, project.id}:
        raise AppError(422, "wrong_project", "That offload template belongs to another project.")
    if template.archived_at is not None:
        raise AppError(409, "template_archived", f"Offload template '{template.key}' is archived.")
    return template


def create_template(
    db: Session, actor: Actor, data: TemplateCreate, project_uuid: str | None = None
) -> OffloadTemplate:
    """Add a studio-wide template, or a project's own; its key is permanent."""
    project = get_by_uuid(db, Project, project_uuid) if project_uuid else None
    if project is not None:
        ensure_active(project)
    if config_store.find(db, OffloadTemplate, data.key, project) is not None:
        raise AppError(409, "template_key_taken", f"Offload template '{data.key}' exists.")
    _check_rules(db, data.rules)
    body = data.model_dump(exclude={"key"})
    template = config_store.add(db, OffloadTemplate, data.key, body, project)
    after = audit.snapshot(template, AUDITED_FIELDS)
    audit.record(db, actor, "offload_template.create", template, audit.Change(after=after))
    return template


def update_template(
    db: Session, actor: Actor, uuid: str, data: TemplateUpdate, expected_version: int | None
) -> OffloadTemplate:
    """Edit a template. Offloads already committed keep their plan."""
    template = get_by_uuid(db, OffloadTemplate, uuid)
    ensure_version(template, expected_version)
    before = audit.snapshot(template, AUDITED_FIELDS)
    _check_rules(db, data.rules or [])
    config_store.change(db, template, data.model_dump(exclude_unset=True))
    change = audit.diff(before, audit.snapshot(template, AUDITED_FIELDS))
    audit.record(db, actor, "offload_template.update", template, change)
    return template


def archive_template(
    db: Session, actor: Actor, uuid: str, expected_version: int | None
) -> OffloadTemplate:
    """Stop new offloads using a template."""
    template = get_by_uuid(db, OffloadTemplate, uuid)
    if template.archived_at is not None:
        return template
    ensure_version(template, expected_version)
    template.archived_at = utcnow()
    db.flush()
    audit.record(db, actor, "offload_template.archive", template)
    return template


def _check_rules(db: Session, rules: list[OffloadRule]) -> None:
    """The asset types and path templates the rules name must exist."""
    for rule in rules:
        if rule.asset_type is not None:
            get_active_type(db, rule.asset_type)
        if rule.folder is not None and not config_store.key_exists(db, PathTemplate, rule.folder):
            detail = {"path_template": rule.folder}
            raise AppError(
                404, "unknown_path_template", f"No path template '{rule.folder}'.", detail
            )
