"""Workflows: list, add, edit their steps, try them on files, archive (dev-docs/03 Workflows)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session
from starlette.datastructures import FormData

from wah_server.admin_ui.match_forms import (
    BLANK_ROW,
    CLIP_ROLES,
    INDEX_ROLE,
    NOT_COPIED,
    ROW_ADDED,
    Row,
    check_rows,
    match_choices,
    read_copy_rows,
    read_match,
    read_tag_rows,
)
from wah_server.admin_ui.rendering import build, record_version, render, text, values
from wah_server.admin_ui.resolve_step_forms import (
    blank_step,
    check_steps,
    read_steps,
    step_choices,
)
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import (
    Offload,
    PathType,
    PlanAction,
    Project,
    ProjectStatus,
    Workflow,
    WorkflowKind,
)
from wah_server.models.config_bodies.workflows import CopyRow, TagRow
from wah_server.models.enums import ExtraChecksum, VerifyMode
from wah_server.schemas.workflows import WorkflowCreate, WorkflowUpdate
from wah_server.services import path_templates, projects, workflow_check, workflows
from wah_server.services.common import PageRequest, get_by_uuid
from wah_server.services.new_keys import free_key

router = APIRouter(prefix="/workflows")
Manager = Annotated[UiUser, Depends(page("pipeline.manage"))]
ManagerPost = Annotated[UiPost, Depends(form("pipeline.manage"))]
MAX_SHOWN = 500
TABLES = {"tag": "tag_rows", "copy": "copy_rows"}
VERIFY_MODES = {
    VerifyMode.VERIFIED_WITH_SOURCE: "Verified with source: reads every copy and the source again",
    VerifyMode.VERIFIED: "Verified: reads every copy back",
    VerifyMode.NONE: "None: file sizes only, never safe to format",
}
KINDS = {
    WorkflowKind.INGEST: "Ingest",
    WorkflowKind.RESOLVE: "Resolve",
    WorkflowKind.FULL: "Full",
    None: "no steps yet",
}
ACTIONS = {
    PlanAction.COPY: "Copy",
    PlanAction.SKIP: "Skip",
    PlanAction.IN_PLACE: "Leave in place",
    PlanAction.WAIT: "Not touched",
}


def _list_page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        full = {
            "workflows": workflows.every_workflow(db),
            "projects": _active_projects(db),
            "kinds": KINDS,
            "values": {},
            **(context or {}),
        }
        return render(request, "workflows.html", me, full, status)


def _edit_page(
    request: Request, me: UiUser, uuid: str, context: dict[str, Any], status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        workflow = get_by_uuid(db, Workflow, uuid)
        full = {
            "workflow": workflow,
            **_saved(workflow),
            **_choices(db, workflow),
            **context,
        }
        return render(request, "workflow_edit.html", me, full, status)


def _active_projects(db: Session) -> list[Project]:
    return projects.list_projects(db, ProjectStatus.ACTIVE, PageRequest(limit=500))[0]


def _choices(db: Session, workflow: Workflow) -> dict[str, Any]:
    own = workflow.project_id
    offloads = workflow_check.recent_offloads(db)
    choices = match_choices(db)
    return {
        "choices": choices,
        "tag_outcomes": {NOT_COPIED: "none: don't copy them", **choices["tags"]},
        "copy_outcomes": {
            NOT_COPIED: "nowhere: leave in place",
            **_paths(db, workflow, PathType.COPY),
        },
        "step_choices": step_choices(db),
        "render_paths": _paths(db, workflow, PathType.RENDER),
        "kinds": KINDS,
        "clip_kinds": CLIP_ROLES,
        "tag_kinds": {**CLIP_ROLES, **INDEX_ROLE},
        "verify_modes": VERIFY_MODES,
        "checksums": list(ExtraChecksum),
        "actions": ACTIONS,
        "max_shown": MAX_SHOWN,
        "projects": [p for p in _active_projects(db) if own in {None, p.id}],
        "offloads": [o for o in offloads if own in {None, o.project_id}],
        "tried": {},
    }


def _paths(db: Session, workflow: Workflow, wanted: PathType) -> dict[str, str]:
    if workflow.project is None:
        found = path_templates.list_studio_path_templates(db)
    else:
        found = path_templates.effective_path_templates(db, workflow.project.uuid, None)
    return {p.key: p.label for p in found if p.type is wanted}


def _saved(workflow: Workflow) -> dict[str, Any]:
    """The workflow as the edit form shows it."""
    rows = {step["type"]: step["rows"] for step in workflow.steps_json if "rows" in step}
    return {
        "values": {
            "label": workflow.label,
            "destinations": ", ".join(workflow.destinations),
            "verify_mode": workflow.verify_mode,
            "extra_checksums": workflow.extra_checksums,
            "version": str(workflow.version),
        },
        "filter_match": workflow.filter_json or {},
        "tag_rows": rows.get("tag", []),
        "copy_rows": rows.get("copy", []),
        "resolve_steps": [step for step in workflow.steps_json if "rows" not in step],
    }


def _typed(submitted: FormData) -> dict[str, Any]:
    """The same, from the submitted form."""
    named = values(submitted, ["label", "destinations", "verify_mode", "version"])
    return {
        "values": {**named, "extra_checksums": submitted.getlist("extra_checksums")},
        "filter_match": read_match(submitted, "filter"),
        "tag_rows": read_tag_rows(submitted, "tag"),
        "copy_rows": read_copy_rows(submitted, "copy"),
        "resolve_steps": read_steps(submitted),
    }


def _add_blank(typed: dict[str, Any], added: str) -> None:
    """A new row in the Tag or Copy table, or a new Resolve step, at the end."""
    if added in TABLES:
        typed[TABLES[added]].append(BLANK_ROW)
    else:
        typed["resolve_steps"].append(blank_step(added))


def _steps(typed: dict[str, Any]) -> list[Row]:
    """Tag and Copy count as steps once they have rows."""
    tables = [
        {"type": "tag", "rows": typed["tag_rows"]},
        {"type": "copy", "rows": typed["copy_rows"]},
    ]
    return [table for table in tables if table["rows"]] + typed["resolve_steps"]


def _changes(typed: dict[str, Any]) -> WorkflowUpdate:
    check_rows(TagRow, "Asset types", typed["tag_rows"])
    check_rows(CopyRow, "Copy", typed["copy_rows"])
    check_steps(typed["resolve_steps"])
    named = typed["values"]
    fields = {
        "label": named["label"],
        "filter": typed["filter_match"] or None,
        "steps": _steps(typed),
        "destinations": [d.strip() for d in named["destinations"].split(",") if d.strip()],
        "verify_mode": named["verify_mode"],
        "extra_checksums": named["extra_checksums"],
    }
    return build(WorkflowUpdate, fields)


@router.get("")
def list_workflows(request: Request, me: Manager) -> HTMLResponse:
    return _list_page(request, me)


@router.post("")
def create_workflow(request: Request, post: ManagerPost) -> HTMLResponse:
    fields = values(post.form, ["label"])
    project = text(post.form, "project") or None
    try:
        with transaction(write=True) as db:
            key = free_key(db, Workflow, fields["label"])
            data = build(WorkflowCreate, {**fields, "key": key, "steps": []})
            uuid = workflows.create_workflow(db, post.user.actor, data, project).uuid
    except AppError as error:
        context = {"error": error, "values": {**fields, "project": project}}
        return _list_page(request, post.user, context, error.status)
    return _edit_page(
        request, post.user, uuid, {"notice": "Added. Now open the parts you want to use."}
    )


@router.get("/{uuid}")
def edit_workflow(request: Request, uuid: str, me: Manager) -> HTMLResponse:
    return _edit_page(request, me, uuid, {})


@router.post("/{uuid}")
def update_workflow(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    typed: dict[str, Any] = {}
    try:
        typed = _typed(post.form)
        if added := text(post.form, "add"):
            _add_blank(typed, added)
            context = {**typed, "notice": ROW_ADDED, "added": added}
            return _edit_page(request, post.user, uuid, context)
        version = record_version(typed["values"]["version"])
        data = _changes(typed)
        with transaction(write=True) as db:
            workflows.update_workflow(db, post.user.actor, uuid, data, version)
    except AppError as error:
        return _edit_page(request, post.user, uuid, {"error": error, **typed}, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Saved."})


@router.post("/{uuid}/try")
def try_workflow(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    tried = values(post.form, ["project", "offload", "paths"])
    try:
        with transaction(write=False) as db:
            check = _check(db, get_by_uuid(db, Workflow, uuid), tried)
    except AppError as error:
        context = {"error": error, "tried": tried}
        return _edit_page(request, post.user, uuid, context, error.status)
    return _edit_page(request, post.user, uuid, {"check": check, "tried": tried})


def _check(db: Session, workflow: Workflow, tried: dict[str, str]) -> workflow_check.WorkflowCheck:
    if tried["offload"]:
        offload = get_by_uuid(db, Offload, tried["offload"])
        return workflow_check.check_offload(db, workflow, offload)
    paths = {line.strip().strip("/") for line in tried["paths"].splitlines()} - {""}
    if not paths or not tried["project"]:
        message = "Choose a registered offload, or a project and paste some file paths."
        raise AppError(422, "nothing_to_try", message)
    project = get_by_uuid(db, Project, tried["project"])
    return workflow_check.check_pasted(db, workflow, project, paths)


@router.post("/{uuid}/archive")
def archive_workflow(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            workflows.archive_workflow(db, post.user.actor, uuid, version)
    except AppError as error:
        return _edit_page(request, post.user, uuid, {"error": error}, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Archived."})
