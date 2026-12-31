"""Assets of the generic asset system: browse, add, correct, remove (dev-docs/17)."""

from dataclasses import replace
from typing import Annotated, Any
from uuid import UUID, uuid7

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from wah_server.admin_ui.asset_forms import FormField, form_fields, read_fields
from wah_server.admin_ui.folder_tree import folder_trees
from wah_server.admin_ui.rendering import build, checked, record_version, render, text
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import CatalogAsset, CatalogAssetStatus, CatalogLinkKind
from wah_server.schemas.catalog import AssetEdit, AssetIn
from wah_server.services.catalog import assets, edit
from wah_server.services.catalog.preview import folders_of
from wah_server.services.catalog.schema_file import Schema
from wah_server.services.catalog.schema_store import current_schema, find_schema
from wah_server.services.catalog.similar import similar
from wah_server.services.common import PageRequest, get_by_uuid

router = APIRouter(prefix="/assets")
Manager = Annotated[UiUser, Depends(page("catalog.manage"))]
ManagerPost = Annotated[UiPost, Depends(form("catalog.manage"))]
SHOWN = 50
SHOWN_INSIDE = 10  # on the first page, under each program


class BrowseQuery(BaseModel):
    """`?type=&home=&cursor=` when looking at one long list."""

    type: str = ""
    home: UUID | None = None
    cursor: str | None = None


def _groups(
    db: Session, schema: Schema, home: CatalogAsset | None, query: BrowseQuery, limit: int = SHOWN
) -> Any:
    """A list for each type that belongs here, with a form for the types that hold others."""
    holders = {other for rule in schema.types.values() for other in rule.belongs_to}
    here = [
        key
        for key, rule in schema.types.items()
        if (home.type in rule.belongs_to if home else not rule.belongs_to)
        and query.type in {"", key}
    ]
    for key in here:
        wanted = assets.AssetFilter(type=key, belongs_to=UUID(home.uuid) if home else None)
        rows, more = assets.list_assets(db, wanted, PageRequest(limit, query.cursor))
        yield {
            "type": key,
            "label": schema.types[key].label,
            "rows": rows,
            "more": more,
            "codes": [part for part in schema.types[key].unique if part not in {"parent", "name"}],
            "fields": form_fields(schema, key, {}) if key in holders else None,
        }


def _overview(db: Session, schema: Schema, query: BrowseQuery) -> Any:
    """The top level, and under each asset the things in it that hold others."""
    for group in _groups(db, schema, None, query):
        inside = {
            row.id: [
                g
                for g in _groups(db, schema, row, BrowseQuery(), SHOWN_INSIDE)
                if g["fields"] is not None
            ]
            for row in group["rows"]
        }
        yield {**group, "inside": inside}


def _browse(
    request: Request, me: UiUser, query: BrowseQuery, context: dict[str, Any], status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        schema = find_schema(db)
        home = get_by_uuid(db, CatalogAsset, str(query.home)) if query.home else None
        groups: list[Any] = []
        if schema:
            groups = list(
                _groups(db, schema, home, query) if home else _overview(db, schema, query)
            )
    full = {"has_schema": schema is not None, "groups": groups, "home": home, **context}
    return render(request, "assets.html", me, full, status)


def _asset_page(
    request: Request, me: UiUser, uuid: str, context: dict[str, Any], status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        schema = current_schema(db)
        asset = get_by_uuid(db, CatalogAsset, uuid)
        kinds = {"Made from": CatalogLinkKind.MADE_FROM, "Used in": CatalogLinkKind.USED_IN}
        folders = folders_of(db, asset)
        full = {
            "asset": asset,
            "label": schema.types[asset.type].label,
            "fields": form_fields(schema, asset.type, asset.fields),
            "name": asset.name,
            "links": {title: asset.linked(kind) for title, kind in kinds.items()},
            "folders": folders,
            "trees": folder_trees(folders),
            "groups": list(_groups(db, schema, asset, BrowseQuery())),
            "is_removed": asset.status is CatalogAssetStatus.DELETED,
            **context,
        }
    return render(request, "asset.html", me, full, status)


def _refilled(fields: list[FormField], values: dict[str, Any]) -> list[FormField]:
    return [replace(field, value=values.get(field.key)) for field in fields]


@router.get("")
def browse(request: Request, me: Manager, query: Annotated[BrowseQuery, Query()]) -> HTMLResponse:
    return _browse(request, me, query, {})


@router.post("")
def add(request: Request, post: ManagerPost) -> Any:
    """Add an asset; close matches are shown first."""
    type_key, name, home = (text(post.form, key) for key in ("type", "name", "home"))
    query = BrowseQuery(home=UUID(home) if home else None)
    retry: dict[str, Any] = {"type": type_key, "name": name}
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
        return _add_again(request, post.user, query, {"error": error, "retry": retry})
    return _add_again(request, post.user, query, {"retry": retry})


def _add_again(
    request: Request, me: UiUser, query: BrowseQuery, context: dict[str, Any]
) -> HTMLResponse:
    """The page the form was on, with what was typed."""
    error = context.get("error")
    status = error.status if error else 409
    if query.home:
        return _asset_page(request, me, str(query.home), context, status)
    return _browse(request, me, query, context, status)


@router.get("/{uuid}")
def show(request: Request, uuid: str, me: Manager) -> HTMLResponse:
    return _asset_page(request, me, uuid, {})


@router.post("/{uuid}")
def correct(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    context: dict[str, Any] = {"name": text(post.form, "name")}
    try:
        with transaction(write=True) as db:
            schema = current_schema(db)
            asset = get_by_uuid(db, CatalogAsset, uuid)
            values = read_fields(schema, asset.type, post.form)
            context["fields"] = _refilled(form_fields(schema, asset.type, {}), values)
            change = build(AssetEdit, {"name": context["name"], "fields": values})
            version = record_version(text(post.form, "version"))
            edit.edit_asset(db, post.user.actor, uuid, change, version)
    except AppError as error:
        return _asset_page(request, post.user, uuid, {**context, "error": error}, error.status)
    return _asset_page(request, post.user, uuid, {"notice": "Saved."})


@router.post("/{uuid}/remove")
def remove(request: Request, uuid: str, post: ManagerPost) -> Any:
    try:
        with transaction(write=True) as db:
            home = get_by_uuid(db, CatalogAsset, uuid).home
            version = record_version(text(post.form, "version"))
            edit.remove_asset(db, post.user.actor, uuid, version)
    except AppError as error:
        return _asset_page(request, post.user, uuid, {"error": error}, error.status)
    return RedirectResponse(f"/admin/assets{f'/{home.uuid}' if home else ''}", status_code=303)


@router.post("/{uuid}/new-layout")
def new_layout(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        with transaction(write=True) as db:
            version = record_version(text(post.form, "version"))
            edit.use_new_layout(db, post.user.actor, uuid, version)
    except AppError as error:
        return _asset_page(request, post.user, uuid, {"error": error}, error.status)
    notice = "New files now follow the new layout. Files already there stay where they are."
    return _asset_page(request, post.user, uuid, {"notice": notice})
