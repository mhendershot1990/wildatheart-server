"""Assets of the generic asset system: browse, add, correct, remove (dev-docs/17)."""

from dataclasses import replace
from typing import Annotated, Any
from uuid import UUID, uuid7

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from wah_server.admin_ui.asset_forms import (
    FormField,
    form_fields,
    path_types,
    read_fields,
    saved_paths,
)
from wah_server.admin_ui.main_list import SHOWN, main_list
from wah_server.admin_ui.navigation import main_types
from wah_server.admin_ui.rendering import build, checked, record_version, render, text
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import CatalogAsset, CatalogAssetStatus, CatalogLinkKind
from wah_server.schemas.catalog import AssetEdit, AssetIn
from wah_server.services.catalog import assets, edit
from wah_server.services.catalog.presets import presets_for
from wah_server.services.catalog.schema_file import Schema
from wah_server.services.catalog.schema_store import current_schema, find_schema, has_old_layout
from wah_server.services.catalog.similar import similar
from wah_server.services.common import PageRequest, get_by_uuid

router = APIRouter(prefix="/assets")
Manager = Annotated[UiUser, Depends(page("catalog.manage"))]
ManagerPost = Annotated[UiPost, Depends(form("catalog.manage"))]


class BrowseQuery(BaseModel):
    """`?type=&home=&cursor=` when looking at one long list."""

    type: str = ""
    home: UUID | None = None
    cursor: str | None = None


def _groups(db: Session, schema: Schema, home: CatalogAsset | None, query: BrowseQuery) -> Any:
    """A list for each type that belongs here, with a form for the types that hold others."""
    holders = {other for rule in schema.types.values() for other in rule.belongs_to}
    holders -= set(main_types(schema))  # those are added on the first page
    here = [
        key
        for key, rule in schema.types.items()
        if (home.type in rule.belongs_to if home else not rule.belongs_to)
        and query.type in {"", key}
    ]
    for key in here:
        wanted = assets.AssetFilter(type=key, belongs_to=UUID(home.uuid) if home else None)
        rows, more = assets.list_assets(db, wanted, PageRequest(SHOWN, query.cursor))
        yield {
            "type": key,
            "label": schema.types[key].label,
            "rows": rows,
            "more": more,
            "fields": form_fields(schema, key, {}) if key in holders else None,
        }


def _first_page(
    request: Request,
    me: UiUser,
    context: dict[str, Any],
    status: int = 200,
    cursor: str | None = None,
) -> HTMLResponse:
    with transaction(write=False) as db:
        schema = find_schema(db)
        lists = [main_list(db, schema, k, cursor) for k in main_types(schema)] if schema else []
        return render(request, "main_list.html", me, {"lists": lists, **context}, status)


def _list_page(
    request: Request, me: UiUser, query: BrowseQuery, context: dict[str, Any], status: int = 200
) -> HTMLResponse:
    """One type's list, e.g. every program."""
    with transaction(write=False) as db:
        home = get_by_uuid(db, CatalogAsset, str(query.home)) if query.home else None
        groups = list(_groups(db, current_schema(db), home, query))
    return render(request, "assets.html", me, {"groups": groups, "home": home, **context}, status)


def asset_page(
    request: Request, me: UiUser, uuid: str, context: dict[str, Any], status: int = 200
) -> HTMLResponse:
    """One asset, with what is in it and a form to correct it."""
    with transaction(write=False) as db:
        schema = current_schema(db)
        asset = get_by_uuid(db, CatalogAsset, uuid)
        kinds = {"Made from": CatalogLinkKind.MADE_FROM, "Used in": CatalogLinkKind.USED_IN}
        full = {
            "asset": asset,
            "label": schema.types[asset.type].label,
            "fields": form_fields(schema, asset.type, asset.fields),
            "name": asset.name,
            "links": {title: asset.linked(kind) for title, kind in kinds.items()},
            "is_main": asset.type in main_types(schema),
            "home_label": schema.types[asset.home.type].label if asset.home else "",
            "is_old_layout": has_old_layout(db, asset),
            "path_names": [preset.name for preset in presets_for(asset.home, asset.type)],
            "path_name": asset.path_name,
            "paths": saved_paths(schema, asset),
            "path_types": path_types(schema, asset),
            "groups": list(_groups(db, schema, asset, BrowseQuery())),
            "is_removed": asset.status is CatalogAssetStatus.DELETED,
            **context,
        }
    return render(request, "asset.html", me, full, status)


def _refilled(fields: list[FormField], values: dict[str, Any]) -> list[FormField]:
    return [replace(field, value=values.get(field.key)) for field in fields]


@router.get("")
def browse(request: Request, me: Manager, query: Annotated[BrowseQuery, Query()]) -> HTMLResponse:
    if query.type:
        return _list_page(request, me, query, {})
    return _first_page(request, me, {}, cursor=query.cursor)


@router.post("")
def add(request: Request, post: ManagerPost) -> Any:
    """Add an asset; close matches are shown first."""
    type_key, name, home = (text(post.form, key) for key in ("type", "name", "home"))
    query = BrowseQuery(type=type_key, home=UUID(home) if home else None)
    retry: dict[str, Any] = {"type": type_key, "name": name, "home": home}
    try:
        with transaction(write=True) as db:
            values = read_fields(current_schema(db), type_key, post.form)
            retry["fields"] = _refilled(form_fields(current_schema(db), type_key, {}), values)
            alike = similar(db, type_key, query.home, name)
            retry["similar"] = [{"uuid": a.uuid, "name": a.name} for a in alike]
            if not retry["similar"] or checked(post.form, "add_anyway"):
                message = {
                    "id": uuid7(),
                    "type": type_key,
                    "name": name,
                    "belongs_to": query.home,
                    "fields": values,
                }
                made, _ = assets.save_asset(db, post.user.actor, build(AssetIn, message))
                return RedirectResponse(f"/admin/assets/{made.uuid}", status_code=303)
    except AppError as error:
        return _add_again(request, post, query, {"error": error, "retry": retry})
    return _add_again(request, post, query, {"retry": retry})


def _add_again(request: Request, post: UiPost, query: BrowseQuery, context: Any) -> HTMLResponse:
    """The page the form was on, with what was typed."""
    error = context.get("error")
    status = error.status if error else 409
    with transaction(write=False) as db:
        schema = find_schema(db)
    if schema is None or query.type in main_types(schema):
        return _first_page(request, post.user, context, status)
    if query.home:
        return asset_page(request, post.user, str(query.home), context, status)
    return _list_page(request, post.user, query, context, status)


@router.get("/{uuid}")
def show(request: Request, uuid: str, me: Manager) -> HTMLResponse:
    return asset_page(request, me, uuid, {})


@router.post("/{uuid}")
def correct(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    context: dict[str, Any] = {"name": text(post.form, "name"), "is_editing": True}
    try:
        with transaction(write=True) as db:
            schema = current_schema(db)
            asset = get_by_uuid(db, CatalogAsset, uuid)
            values = read_fields(schema, asset.type, post.form)
            context["fields"] = _refilled(form_fields(schema, asset.type, {}), values)
            context["path_name"] = text(post.form, "path_name") or None
            change = build(
                AssetEdit,
                {"name": context["name"], "fields": values, "path_name": context["path_name"]},
            )
            version = record_version(text(post.form, "version"))
            edit.edit_asset(db, post.user.actor, uuid, change, version)
    except AppError as error:
        return asset_page(request, post.user, uuid, {**context, "error": error}, error.status)
    return asset_page(request, post.user, uuid, {"notice": "Saved."})


@router.post("/{uuid}/remove")
def remove(request: Request, uuid: str, post: ManagerPost) -> Any:
    try:
        with transaction(write=True) as db:
            home = get_by_uuid(db, CatalogAsset, uuid).home
            version = record_version(text(post.form, "version"))
            edit.remove_asset(db, post.user.actor, uuid, version)
    except AppError as error:
        return asset_page(
            request, post.user, uuid, {"error": error, "is_editing": True}, error.status
        )
    return RedirectResponse(f"/admin/assets{f'/{home.uuid}' if home else ''}", status_code=303)


@router.post("/{uuid}/new-layout")
def new_layout(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        with transaction(write=True) as db:
            version = record_version(text(post.form, "version"))
            edit.use_new_layout(db, post.user.actor, uuid, version)
    except AppError as error:
        return asset_page(
            request, post.user, uuid, {"error": error, "is_editing": True}, error.status
        )
    notice = "New files now follow the new layout. Files already there stay where they are."
    return asset_page(request, post.user, uuid, {"notice": notice})
