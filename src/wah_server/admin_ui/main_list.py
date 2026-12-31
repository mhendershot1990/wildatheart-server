"""The first page: every project (or show, or whatever the studio's main type is)."""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wah_server.admin_ui.asset_forms import FormField, form_fields
from wah_server.admin_ui.navigation import plural
from wah_server.models import CatalogAsset, CatalogAssetStatus
from wah_server.services.catalog import assets
from wah_server.services.catalog.patterns import tokens
from wah_server.services.catalog.schema_file import Schema
from wah_server.services.common import PageRequest

ACTIVE = CatalogAsset.status == CatalogAssetStatus.ACTIVE
SHOWN = 50


@dataclass(frozen=True)
class Row:
    asset: CatalogAsset
    day: date
    items: int  # how many things are in it


@dataclass(frozen=True)
class MainList:
    type: str
    label: str
    title: str
    homes: list[tuple[str, str]]  # id and name of what a new one can belong to
    home_types: dict[str, str]
    fields: list[FormField]
    rows: list[Row]
    more: str | None


def main_list(db: Session, schema: Schema, key: str, cursor: str | None) -> MainList:
    """One main type, newest first, with what its form for a new one needs."""
    rule = schema.types[key]
    found, more = assets.list_assets(db, assets.AssetFilter(type=key), PageRequest(SHOWN, cursor))
    items = _items(db, schema, [asset.id for asset in found])
    day = _path_date(schema, key)
    homes = db.scalars(select(CatalogAsset).where(ACTIVE, CatalogAsset.type.in_(rule.belongs_to)))
    return MainList(
        type=key,
        label=rule.label,
        title=plural(schema, key),
        homes=sorted(((a.uuid, _full_name(a)) for a in homes), key=lambda home: home[1].casefold()),
        home_types={home: schema.types[home].label for home in rule.belongs_to},
        fields=form_fields(schema, key, {}),
        rows=[Row(asset, _day(asset, day), items.get(asset.id, 0)) for asset in found],
        more=more,
    )


def _items(db: Session, schema: Schema, homes: list[int]) -> dict[int, int]:
    """How many things are in each; sidecars don't count."""
    followers = [key for key, rule in schema.types.items() if rule.follows]
    stmt = (
        select(CatalogAsset.home_id, func.count())
        .where(ACTIVE, CatalogAsset.home_id.in_(homes), CatalogAsset.type.not_in(followers))
        .group_by(CatalogAsset.home_id)
    )
    return {home: count for home, count in db.execute(stmt) if home is not None}


def _path_date(schema: Schema, key: str) -> str | None:
    """The date field in its folder's name."""
    used = [token for rule in schema.paths.get(key, []) for token in tokens(rule.folder or "")]
    dates = [f for f in schema.types[key].fields if schema.fields[f].kind == "date"]
    return next((f for f in dates if f in used), None)


def _day(asset: CatalogAsset, field: str | None) -> date:
    value = asset.fields.get(field) if field else None
    return date.fromisoformat(value) if value else asset.created_at.date()


def _full_name(asset: CatalogAsset) -> str:
    """`Northstar / Pilot`: names repeat between homes."""
    return f"{_full_name(asset.home)} / {asset.name}" if asset.home else asset.name
