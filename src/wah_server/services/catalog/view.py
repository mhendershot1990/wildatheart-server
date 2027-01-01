"""Assets as the API shows them."""

from collections.abc import Sequence

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.models import CatalogAsset, CatalogFile, CatalogLinkKind, Workstation
from wah_server.schemas.catalog import AssetOut, FileOut
from wah_server.services.catalog.links import link_ids


def assets_out(db: Session, actor: Actor, assets: Sequence[CatalogAsset]) -> list[AssetOut]:
    """Assets with their files, as the Mac that asks sees them."""
    links = link_ids(db, assets)
    station = actor.workstation_id
    mounts = {} if station is None else db.get_one(Workstation, station).mounts
    return [
        AssetOut(
            id=asset.uuid,
            type=asset.type,
            name=asset.name,
            status=asset.status,
            belongs_to=asset.home.uuid if asset.home else None,
            made_from=links.get((asset.id, CatalogLinkKind.MADE_FROM), []),
            used_in=links.get((asset.id, CatalogLinkKind.USED_IN), []),
            location=asset.location,
            folder=asset.folder,
            path_name=asset.path_name,
            number=asset.number,
            fields=asset.fields,
            metadata=asset.details,
            files=[_file_out(file, mounts) for file in asset.files],
            created_at=asset.created_at,
            version=asset.version,
        )
        for asset in assets
    ]


def _file_out(file: CatalogFile, mounts: dict[str, str]) -> FileOut:
    mount = mounts.get(file.location)
    return FileOut(
        location=file.location,
        path=file.path,
        absolute_path=f"{mount.rstrip('/')}/{file.path}" if mount else None,
        frames=file.frames,
        size=file.size,
        checksum=file.checksum,
        verified_at=file.verified_at,
        status=file.status,
        outside_layout=file.outside_layout,
    )
