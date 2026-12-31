"""An asset as the API shows it."""

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.models import CatalogAsset, CatalogFile, Workstation
from wah_server.schemas.catalog import AssetOut, FileOut


def mounts_of(db: Session, actor: Actor) -> dict[str, str]:
    """Location → its folder on the Mac that asks."""
    if actor.workstation_id is None:
        return {}
    return db.get_one(Workstation, actor.workstation_id).mounts


def asset_out(asset: CatalogAsset, mounts: dict[str, str]) -> AssetOut:
    """One asset with its files, as the Mac with these mounts sees them."""
    return AssetOut(
        id=asset.uuid,
        type=asset.type,
        name=asset.name,
        belongs_to=asset.home.uuid if asset.home else None,
        made_from=[source.uuid for source in asset.sources],
        location=asset.location,
        folder=asset.folder,
        fields=asset.fields,
        metadata=asset.details,
        files=[_file_out(file, mounts) for file in asset.files],
        created_at=asset.created_at,
    )


def _file_out(file: CatalogFile, mounts: dict[str, str]) -> FileOut:
    mount = mounts.get(file.location)
    return FileOut(
        location=file.location,
        path=file.path,
        absolute_path=f"{mount.rstrip('/')}/{file.path}" if mount else None,
        size=file.size,
        checksum=file.checksum,
        verified_at=file.verified_at,
        status=file.status,
        outside_layout=file.outside_layout,
    )
