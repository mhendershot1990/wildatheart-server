"""Workflows: list, add, edit, archive, and picking one (dev-docs/03 Workflows)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import Project, Workflow, WorkflowKind
from wah_server.schemas.workflows import WorkflowCreate, WorkflowUpdate
from wah_server.services import audit, config_store
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.project_guard import ensure_active
from wah_server.services.workflow_steps import ensure_known

AUDITED_FIELDS = [
    "project_uuid",
    "key",
    "label",
    "filter_json",
    "steps_json",
    "destinations",
    "verify_mode",
    "extra_checksums",
    "archived_at",
]


def list_workflows(db: Session, *, include_archived: bool = False) -> list[Workflow]:
    """The studio-wide workflows by key."""
    return config_store.rows(db, Workflow, archived=include_archived)


def every_workflow(db: Session) -> list[Workflow]:
    """Studio-wide and project workflows, archived ones too, for the admin page."""
    order = (Workflow.project_id, Workflow.key)
    return list(db.scalars(select(Workflow).order_by(*order)))


def workflows_for(db: Session, project_uuid: str) -> list[Workflow]:
    """What the user can pick from in a project: its own workflows first, then the studio's."""
    project = get_by_uuid(db, Project, project_uuid)
    return config_store.rows(db, Workflow, project) + list_workflows(db)


def offload_workflow(db: Session, project: Project, uuid: str) -> Workflow:
    """The workflow picked for an offload; of a full one, its Tag and Copy steps run."""
    return _usable(db, project, uuid, WorkflowKind.INGEST)


def resolve_workflow(db: Session, project: Project, uuid: str) -> Workflow:
    """The workflow picked for clips already offloaded; its Resolve steps run."""
    return _usable(db, project, uuid, WorkflowKind.RESOLVE)


def _usable(db: Session, project: Project, uuid: str, part: WorkflowKind) -> Workflow:
    workflow = get_by_uuid(db, Workflow, uuid)
    if workflow.project_id not in {None, project.id}:
        raise AppError(422, "wrong_project", "That workflow belongs to another project.")
    if workflow.archived_at is not None:
        raise AppError(409, "workflow_archived", f"Workflow '{workflow.key}' is archived.")
    if workflow.kind not in {part, WorkflowKind.FULL}:
        steps = "Resolve" if part is WorkflowKind.RESOLVE else "Tag or Copy"
        message = f"Workflow '{workflow.label}' has no {steps} steps."
        raise AppError(422, "wrong_workflow_kind", message, {"needed": part})
    return workflow


def create_workflow(
    db: Session, actor: Actor, data: WorkflowCreate, project_uuid: str | None = None
) -> Workflow:
    """Add a studio-wide workflow, or a project's own; its key is permanent."""
    project = get_by_uuid(db, Project, project_uuid) if project_uuid else None
    if project is not None:
        ensure_active(project)
    if config_store.find(db, Workflow, data.key, project) is not None:
        raise AppError(409, "workflow_key_taken", f"Workflow '{data.key}' exists.")
    ensure_known(db, data.filter, data.steps)
    body = data.model_dump(exclude={"key"})
    workflow = config_store.add(db, Workflow, data.key, body, project)
    after = audit.snapshot(workflow, AUDITED_FIELDS)
    audit.record(db, actor, "workflow.create", workflow, audit.Change(after=after))
    return workflow


def update_workflow(
    db: Session, actor: Actor, uuid: str, data: WorkflowUpdate, expected_version: int | None
) -> Workflow:
    """Edit a workflow. Offloads and Resolve jobs already sent keep their plan."""
    workflow = get_by_uuid(db, Workflow, uuid)
    ensure_version(workflow, expected_version)
    before = audit.snapshot(workflow, AUDITED_FIELDS)
    ensure_known(db, data.filter, data.steps or [])
    config_store.change(db, workflow, data.model_dump(exclude_unset=True))
    change = audit.diff(before, audit.snapshot(workflow, AUDITED_FIELDS))
    audit.record(db, actor, "workflow.update", workflow, change)
    return workflow


def archive_workflow(
    db: Session, actor: Actor, uuid: str, expected_version: int | None
) -> Workflow:
    """Stop new offloads and Resolve jobs using a workflow."""
    workflow = get_by_uuid(db, Workflow, uuid)
    if workflow.archived_at is not None:
        return workflow
    ensure_version(workflow, expected_version)
    workflow.archived_at = utcnow()
    db.flush()
    audit.record(db, actor, "workflow.archive", workflow)
    return workflow
