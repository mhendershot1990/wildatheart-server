"""The first page: what is on each location, folder by folder, and what can be added."""

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.admin_ui.asset_forms import FormField, form_fields
from wah_server.models import CatalogAsset, CatalogAssetStatus
from wah_server.services.catalog.schema_file import Schema

ACTIVE = CatalogAsset.status == CatalogAssetStatus.ACTIVE


@dataclass
class DriveFolder:
    folders: dict[str, DriveFolder] = field(default_factory=dict)
    assets: list[CatalogAsset] = field(default_factory=list)  # whose own folder this is


@dataclass(frozen=True)
class NewForm:
    type: str
    label: str
    fields: list[FormField]
    home_label: str  # "" when it doesn't belong to anything
    homes: list[tuple[str, str]]  # id and name of what it can belong to


@dataclass(frozen=True)
class DriveView:
    drives: dict[str, DriveFolder]
    forms: list[NewForm]
    without_folder: dict[str, str]  # types only listed on their own page, e.g. programs


def drive_view(db: Session, schema: Schema) -> DriveView:
    """Every asset that holds others or stands alone, in its folder on its location."""
    holders = {other for rule in schema.types.values() for other in rule.belongs_to}
    holders |= {key for key, rule in schema.types.items() if not rule.belongs_to}
    placed = [key for key in schema.types if key in holders and _has_folder(schema, key)]
    return DriveView(
        drives=_drives(db, schema, placed),
        # What belongs to something first: that is what is added most.
        forms=sorted((_form(db, schema, key) for key in placed), key=lambda f: not f.home_label),
        without_folder={
            key: schema.types[key].label
            for key in schema.types
            if key in holders and key not in placed
        },
    )


def _has_folder(schema: Schema, key: str) -> bool:
    return any(rule.folder for rule in schema.paths.get(key, []))


def _drives(db: Session, schema: Schema, types: list[str]) -> dict[str, DriveFolder]:
    used = {rule.location for key in types for rule in schema.paths[key]}
    drives = {key: DriveFolder() for key in schema.locations if key in used}
    stmt = select(CatalogAsset).where(
        ACTIVE, CatalogAsset.type.in_(types), CatalogAsset.folder.is_not(None)
    )
    for asset in db.scalars(stmt.order_by(CatalogAsset.folder)):
        folder = drives.setdefault(asset.location or "", DriveFolder())
        for name in (asset.folder or "").split("/"):
            folder = folder.folders.setdefault(name, DriveFolder())
        folder.assets.append(asset)
    return {schema.locations[key].label: drive for key, drive in drives.items()}


def _form(db: Session, schema: Schema, key: str) -> NewForm:
    rule = schema.types[key]
    stmt = select(CatalogAsset).where(ACTIVE, CatalogAsset.type.in_(rule.belongs_to))
    homes = [(home.uuid, _full_name(home)) for home in db.scalars(stmt)]
    return NewForm(
        type=key,
        label=rule.label,
        fields=form_fields(schema, key, {}),
        home_label=" or ".join(schema.types[home].label for home in rule.belongs_to),
        homes=sorted(homes, key=lambda home: home[1].casefold()),
    )


def _full_name(asset: CatalogAsset) -> str:
    """`Northstar / Pilot`: names repeat between homes."""
    return f"{_full_name(asset.home)} / {asset.name}" if asset.home else asset.name
