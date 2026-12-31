"""Users: list, create, edit (optimistic locking), reset password."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from starlette.datastructures import FormData

from wah_server.admin_ui.rendering import (
    build,
    checked,
    record_version,
    render,
    text,
    values,
)
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import User
from wah_server.schemas.users import UserCreate, UserUpdate
from wah_server.services import users
from wah_server.services.catalog.roles import role_names
from wah_server.services.common import get_by_uuid

router = APIRouter(prefix="/users")
Admin = Annotated[UiUser, Depends(page("users.manage"))]
AdminPost = Annotated[UiPost, Depends(form("users.manage"))]
CREATE_FIELDS = ["username", "display_name", "email", "role"]
EDIT_FIELDS = ["display_name", "email", "role", "version"]


def _list_page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        rows, roles = users.list_users(db), role_names(db)
    full = {"users": rows, "roles": roles, "values": {"role": "viewer"}, **(context or {})}
    return render(request, "users.html", me, full, status)


def _edit_page(
    request: Request, me: UiUser, uuid: str, context: dict[str, Any], status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        user, roles = get_by_uuid(db, User, uuid), role_names(db)
    defaults = {
        "display_name": user.display_name,
        "email": user.email or "",
        "role": user.role,
        "is_active": user.is_active,
        "version": str(user.version),
    }
    full = {"user": user, "roles": roles, "values": defaults, **context}
    return render(request, "user_edit.html", me, full, status)


def _update_from(data: FormData) -> UserUpdate:
    fields = {
        "display_name": text(data, "display_name"),
        "email": text(data, "email") or None,
        "role": text(data, "role"),
        "is_active": checked(data, "is_active"),
    }
    return build(UserUpdate, fields)


@router.get("")
def list_users(request: Request, me: Admin) -> HTMLResponse:
    return _list_page(request, me)


@router.post("")
def create_user(request: Request, post: AdminPost) -> HTMLResponse:
    fields: dict[str, Any] = values(post.form, CREATE_FIELDS)
    fields["email"] = fields["email"] or None
    fields["password"] = text(post.form, "password", strip=False)
    try:
        data = build(UserCreate, fields)
        with transaction(write=True) as db:
            user = users.create_user(db, post.user.actor, data)
    except AppError as error:
        refill = values(post.form, CREATE_FIELDS)
        return _list_page(request, post.user, {"error": error, "values": refill}, error.status)
    return _list_page(request, post.user, {"created": user})


@router.get("/{uuid}")
def edit_user(request: Request, uuid: str, me: Admin) -> HTMLResponse:
    return _edit_page(request, me, uuid, {})


@router.post("/{uuid}")
def update_user(request: Request, uuid: str, post: AdminPost) -> HTMLResponse:
    try:
        data = _update_from(post.form)
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            users.update_user(db, post.user.actor, uuid, data, version)
    except AppError as error:
        refill: dict[str, Any] = values(post.form, EDIT_FIELDS)
        refill["is_active"] = checked(post.form, "is_active")
        context = {"error": error, "values": refill}
        return _edit_page(request, post.user, uuid, context, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Saved."})


@router.post("/{uuid}/reset-password")
def reset_password(request: Request, uuid: str, post: AdminPost) -> HTMLResponse:
    with transaction(write=True) as db:
        user, temporary = users.reset_password(db, post.user.actor, uuid)
    context = {"user": user, "temporary_password": temporary}
    return render(request, "password_reset.html", post.user, context)
