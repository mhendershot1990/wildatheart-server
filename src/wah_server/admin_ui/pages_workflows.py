"""Offload templates: list, add, edit the rules, try them on files, archive (dev-docs/03)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session
from starlette.datastructures import FormData

from wah_server.admin_ui.rendering import build, record_version, render, text, values
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import (
    CardFormat,
    FileRole,
    Offload,
    OffloadLayout,
    OffloadTemplate,
    PathTemplate,
    PathType,
    PlanAction,
    Project,
    ProjectStatus,
)
from wah_server.models.enums import ExtraChecksum, VerifyMode
from wah_server.schemas.offload_templates import TemplateCreate, TemplateUpdate
from wah_server.services import (
    asset_types,
    config_store,
    offload_templates,
    path_templates,
    projects,
    template_check,
)
from wah_server.services.common import PageRequest, get_by_uuid

router = APIRouter(prefix="/offload-templates")
Manager = Annotated[UiUser, Depends(page("pipeline.manage"))]
ManagerPost = Annotated[UiPost, Depends(form("pipeline.manage"))]
MATCHES = ("match_glob", "match_card_format", "match_role")
RULE_FIELDS = (*MATCHES, "action", "asset_type", "folder", "keep_subfolders")
SPARE_ROWS = 4
MAX_SHOWN = 500
MODES = {
    OffloadLayout.RULES: "Camera card",
    OffloadLayout.SORT: "Sort into template",
    OffloadLayout.AS_IS: "Keep folders",
}


def _list_page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        full = {
            "templates": offload_templates.every_template(db),
            "projects": _active_projects(db),
            "modes": MODES,
            "values": {},
            **(context or {}),
        }
        return render(request, "offload_templates.html", me, full, status)


def _edit_page(
    request: Request, me: UiUser, uuid: str, context: dict[str, Any], status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        template = get_by_uuid(db, OffloadTemplate, uuid)
        full = {
            "template": template,
            "values": _saved_values(template),
            "rules": template.rules_json,
            "spare_rows": SPARE_ROWS,
            "max_shown": MAX_SHOWN,
            **_choices(db, template),
            **context,
        }
        return render(request, "offload_template_edit.html", me, full, status)


def _active_projects(db: Session) -> list[Project]:
    return projects.list_projects(db, ProjectStatus.ACTIVE, PageRequest(limit=500))[0]


def _choices(db: Session, template: OffloadTemplate) -> dict[str, Any]:
    folders = path_templates.list_studio_path_templates(db)
    if template.project is not None:
        folders += config_store.rows(db, PathTemplate, template.project)
    offloads = template_check.recent_offloads(db)
    own = template.project_id
    return {
        "modes": MODES,
        "formats": list(CardFormat),
        "roles": [r for r in FileRole if r not in {FileRole.SIDECAR, FileRole.SYSTEM}],
        "actions": list(PlanAction),
        "asset_types": asset_types.list_asset_types(db),
        "folders": sorted({p.key for p in folders if p.type is PathType.COPY}),
        "verify_modes": list(VerifyMode),
        "checksums": list(ExtraChecksum),
        "projects": [p for p in _active_projects(db) if own in {None, p.id}],
        "offloads": [o for o in offloads if own in {None, o.project_id}],
        "tried": {},
    }


def _saved_values(template: OffloadTemplate) -> dict[str, Any]:
    return {
        "label": template.label,
        "layout": template.layout,
        "destinations": ", ".join(template.destinations),
        "verify_mode": template.verify_mode,
        "extra_checksums": template.extra_checksums,
        "version": str(template.version),
    }


def _submitted_values(submitted: FormData) -> dict[str, Any]:
    named = values(submitted, ["label", "layout", "destinations", "verify_mode", "version"])
    return {**named, "extra_checksums": submitted.getlist("extra_checksums")}


def _submitted_rules(submitted: FormData) -> list[dict[str, Any]]:
    """The rule rows in the order of their numbers; a row that matches nothing is left out."""
    rows: list[tuple[float, dict[str, Any]]] = []
    for i in range(int(text(submitted, "rows") or 0)):
        rule: dict[str, Any] = {
            name: text(submitted, f"rule-{i}-{name}") or None for name in RULE_FIELDS
        }
        rule["keep_subfolders"] = rule["keep_subfolders"] is not None
        if any(rule[name] for name in MATCHES):
            rows.append((_number(text(submitted, f"rule-{i}-order")), rule))
    return [rule for _, rule in sorted(rows, key=lambda row: row[0])]


def _number(value: str) -> float:
    try:
        return float(value)
    except ValueError:
        message = f"A rule's number says '{value}'. Use numbers, e.g. 2, or 1.5 to go between."
        raise AppError(422, "validation_failed", message) from None


@router.get("")
def list_templates(request: Request, me: Manager) -> HTMLResponse:
    return _list_page(request, me)


@router.post("")
def create_template(request: Request, post: ManagerPost) -> HTMLResponse:
    fields = values(post.form, ["key", "label", "layout"])
    project = text(post.form, "project") or None
    try:
        data = build(TemplateCreate, fields)
        with transaction(write=True) as db:
            created = offload_templates.create_template(db, post.user.actor, data, project)
            uuid = created.uuid
    except AppError as error:
        context = {"error": error, "values": {**fields, "project": project}}
        return _list_page(request, post.user, context, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Added. Now give it its rules."})


@router.get("/{uuid}")
def edit_template(request: Request, uuid: str, me: Manager) -> HTMLResponse:
    return _edit_page(request, me, uuid, {})


@router.post("/{uuid}")
def update_template(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    submitted = _submitted_values(post.form)
    typed: dict[str, Any] = {"values": submitted}
    try:
        typed["rules"] = _submitted_rules(post.form)
        labels = [d.strip() for d in submitted["destinations"].split(",") if d.strip()]
        version = record_version(submitted.pop("version"))
        fields = {**submitted, "destinations": labels, "rules": typed["rules"]}
        with transaction(write=True) as db:
            data = build(TemplateUpdate, fields)
            offload_templates.update_template(db, post.user.actor, uuid, data, version)
    except AppError as error:
        typed["values"] = _submitted_values(post.form)
        return _edit_page(request, post.user, uuid, {"error": error, **typed}, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Saved."})


@router.post("/{uuid}/try")
def try_template(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    tried = {**values(post.form, ["project", "offload"]), "paths": text(post.form, "paths")}
    try:
        with transaction(write=False) as db:
            check = _check(db, get_by_uuid(db, OffloadTemplate, uuid), tried)
    except AppError as error:
        context = {"error": error, "tried": tried}
        return _edit_page(request, post.user, uuid, context, error.status)
    return _edit_page(request, post.user, uuid, {"check": check, "tried": tried})


def _check(
    db: Session, template: OffloadTemplate, tried: dict[str, str]
) -> template_check.TemplateCheck:
    if tried["offload"]:
        return template_check.check_offload(
            db, template, get_by_uuid(db, Offload, tried["offload"])
        )
    paths = {line.strip().strip("/") for line in tried["paths"].splitlines()} - {""}
    if not paths or not tried["project"]:
        message = "Choose a registered offload, or a project and paste some file paths."
        raise AppError(422, "nothing_to_try", message)
    return template_check.check_pasted(
        db, template, get_by_uuid(db, Project, tried["project"]), paths
    )


@router.post("/{uuid}/archive")
def archive_template(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            offload_templates.archive_template(db, post.user.actor, uuid, version)
    except AppError as error:
        return _edit_page(request, post.user, uuid, {"error": error}, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Archived."})
