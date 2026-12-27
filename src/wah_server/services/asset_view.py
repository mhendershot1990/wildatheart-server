"""Assets as API responses: one asset with its files in every place, and what was made from it."""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from wah_server.models import Asset, AssetFile
from wah_server.schemas.assets import AssetDetail, AssetFileOut, AssetOut, FilePlace
from wah_server.services.workstation_mounts import mount_path

OUTPUT_FIELDS = ("relative_path", "storage_root_key", "size_bytes", "checksum_algo", "checksum")


def asset_out(asset: Asset) -> AssetOut:
    """An asset; where its file is, too, when a tool made it."""
    out = AssetOut.model_validate(asset)
    if asset.output is None:
        return out
    place = {name: getattr(asset.output, name) for name in OUTPUT_FIELDS}
    return out.model_copy(update={**place, "root_relative_path": asset.output.path})


def asset_detail(db: Session, asset: Asset, workstation_id: int | None) -> AssetDetail:
    """An asset with its files and derived assets; absolute paths on `workstation_id`."""
    files = db.scalars(
        select(AssetFile)
        .where(AssetFile.asset_id == asset.id)
        .options(selectinload(AssetFile.offload_destination))
        .order_by(AssetFile.id)
    ).all()
    derived = db.scalars(
        select(Asset).where(Asset.source_asset_id == asset.id).order_by(Asset.id)
    ).unique()
    mounts = _mounts(db, files, workstation_id)
    return AssetDetail(
        **asset_out(asset).model_dump(),
        metadata_json=asset.metadata_json,
        files=[_file_out(file, mounts) for file in files],
        derived=[asset_out(made) for made in derived],
    )


def _mounts(db: Session, files: Sequence[AssetFile], workstation_id: int | None) -> dict[int, str]:
    """Where the workstation mounts each storage root these files are on."""
    if workstation_id is None:
        return {}
    roots = {f.storage_root.id: f.storage_root for f in files if f.storage_root}
    found = {root_id: mount_path(db, workstation_id, root) for root_id, root in roots.items()}
    return {root_id: mount.rstrip("/") for root_id, mount in found.items() if mount}


def _file_out(file: AssetFile, mounts: dict[int, str]) -> AssetFileOut:
    mount = mounts.get(file.storage_root_id or 0)
    return AssetFileOut.model_validate(file).model_copy(
        update={
            "place": _place(file),
            "relative_path": file.relative_path if file.offload_id is None else None,
            "absolute_path": f"{mount}/{file.path}" if mount and file.path else None,
        }
    )


def _place(file: AssetFile) -> FilePlace:
    if file.source_file_id is not None:
        return "copy"
    return "card" if file.offload_id is not None else "output"
