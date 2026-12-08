"""API keys: list (never the secret or hash), create (full key shown once), revoke."""

from datetime import UTC, date, datetime, time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from starlette.datastructures import FormData

from wah_server.admin_ui.rendering import build, render, text, values
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.auth.permissions import KNOWN_SCOPES
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import ApiKey, ApiKeyKind
from wah_server.schemas.admin import ApiKeyCreate
from wah_server.services import api_keys, workstations
from wah_server.services.common import get_by_uuid

router = APIRouter(prefix="/api-keys")
Admin = Annotated[UiUser, Depends(page("api_keys.manage"))]
AdminPost = Annotated[UiPost, Depends(form("api_keys.manage"))]
FIELDS = ["name", "kind", "workstation_uuid", "expires_on"]


def _list_page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        keys = api_keys.list_api_keys(db)
        stations = workstations.list_workstations(db)
    full = {
        "keys": keys,
        "workstations": stations,
        "kinds": list(ApiKeyKind),
        "known_scopes": sorted(KNOWN_SCOPES),
        "values": {},
        "scopes": [],
        **(context or {}),
    }
    return render(request, "keys.html", me, full, status)


def _expiry(submitted: str) -> datetime | None:
    """A date from <input type=date>; the key stops working at 00:00 UTC that day."""
    if not submitted:
        return None
    try:
        return datetime.combine(date.fromisoformat(submitted), time(), UTC)
    except ValueError as exc:
        raise AppError(422, "validation_failed", "Expiry must be a date.") from exc


def _create_from(data: FormData) -> ApiKeyCreate:
    fields = {
        "name": text(data, "name"),
        "kind": text(data, "kind"),
        "scopes": [s for s in data.getlist("scopes") if isinstance(s, str)],
        "workstation_uuid": text(data, "workstation_uuid") or None,
        "expires_at": _expiry(text(data, "expires_on")),
    }
    return build(ApiKeyCreate, fields)


@router.get("")
def list_keys(request: Request, me: Admin) -> HTMLResponse:
    return _list_page(request, me)


@router.post("")
def create_key(request: Request, post: AdminPost) -> HTMLResponse:
    try:
        data = _create_from(post.form)
        with transaction(write=True) as db:
            key, full_key = api_keys.create_api_key(db, post.user.actor, data)
    except AppError as error:
        context = {
            "error": error,
            "values": values(post.form, FIELDS),
            "scopes": post.form.getlist("scopes"),
        }
        return _list_page(request, post.user, context, error.status)
    return render(request, "key_created.html", post.user, {"key": key, "full_key": full_key})


@router.get("/{uuid}/revoke")
def confirm_revoke(request: Request, uuid: str, me: Admin) -> HTMLResponse:
    """Confirmation step only; revoking happens on the POST."""
    with transaction(write=False) as db:
        key = get_by_uuid(db, ApiKey, uuid)
    return render(request, "key_revoke.html", me, {"key": key})


@router.post("/{uuid}/revoke")
def revoke_key(request: Request, uuid: str, post: AdminPost) -> HTMLResponse:
    with transaction(write=True) as db:
        key = api_keys.revoke_api_key(db, post.user.actor, uuid)
    return _list_page(request, post.user, {"notice": f"Revoked key {key.key_prefix} ({key.name})."})
