"""Every folder an asset's files and the things in it go to, with samples left as `{day}`."""

from dataclasses import dataclass, field, replace

from sqlalchemy.orm import Session

from wah_server.models import CatalogAsset
from wah_server.services.catalog.patterns import Subject, fill
from wah_server.services.catalog.places import path_rule
from wah_server.services.catalog.schema_file import PathRule, Schema
from wah_server.services.catalog.schema_store import current_id, schema_at


@dataclass(frozen=True)
class FolderLine:
    label: str
    location: str  # "" is beside what it was made from
    folder: str
    file: str = ""
    when: str = ""


@dataclass(frozen=True)
class Folders:
    lines: list[FolderLine] = field(default_factory=list)
    starter: list[str] = field(default_factory=list)
    location: str = ""  # where the starter folders are
    is_old_layout: bool = False


def folders_of(db: Session, asset: CatalogAsset) -> Folders:
    """Where everything that can belong to this asset goes."""
    folders = _folders(schema_at(db, asset.schema_id), asset)
    newest = _folders(schema_at(db, current_id(db)), asset)
    return replace(folders, is_old_layout=bool(asset.folder) and folders != newest)


def _folders(schema: Schema, asset: CatalogAsset) -> Folders:
    own = path_rule(schema, asset.type, Subject.of(asset))
    lines = [
        _line(schema, asset, key, rule)
        for key, type_rule in schema.types.items()
        if asset.type in type_rule.belongs_to
        for rule in schema.paths.get(key, [])
        if rule.folder
    ]
    starter = [f"{asset.folder}/{folder}" for folder in own.starter_folders] if own else []
    known = schema.locations.get(asset.location or "")
    return Folders(lines, starter, known.label if known else "")


def _line(schema: Schema, asset: CatalogAsset, key: str, rule: PathRule) -> FolderLine:
    subject = Subject(name=None, home=asset, sources=[])

    def shown(token: str) -> str:
        return subject.value(token) or f"{{{token}}}"

    location = asset.location if rule.location == "parent" else rule.location
    known = schema.locations.get(location or "")
    return FolderLine(
        label=schema.types[key].label,
        location=known.label if known else "",
        folder=fill(rule.folder or "", shown),
        file=fill(rule.file or "", shown),
        when=", ".join(f"{name} is {value}" for name, value in rule.when.items()),
    )
