"""The files of an asset: pointers to a place on a location."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import CatalogAsset, CatalogFile, CatalogFileStatus
from wah_server.paths import UnsafePathError, normalize_relative_path
from wah_server.schemas.catalog import FileIn
from wah_server.services.catalog.drafts import refused
from wah_server.services.catalog.patterns import compare_key
from wah_server.services.storage_roots import find_root


def record_files(db: Session, asset: CatalogAsset, files: list[FileIn]) -> bool:
    """Add or update files that exist on a drive; True if anything changed.

    A strange path is recorded and flagged, never refused: the file is already there.
    """
    changed = [_record_file(db, asset, file) for file in files]
    db.flush()
    return any(changed)


def _record_file(db: Session, asset: CatalogAsset, file: FileIn) -> bool:
    find_root(db, file.location)
    try:
        path = normalize_relative_path(file.path)
    except UnsafePathError as error:
        raise refused(f"'{file.path}' isn't a path on '{file.location}': {error}.") from error
    key = compare_key(path)
    row = next((f for f in asset.files if (f.location, f.path_key) == (file.location, key)), None)
    if row is None:
        row = CatalogFile(
            location=file.location,
            path=path,
            path_key=key,
            status=_status(db, file.location, key),
            outside_layout=_is_outside(asset, key),
        )
        asset.files.append(row)
    known = {"size": file.size, "checksum": file.checksum, "verified_at": file.verified_at}
    changed = {name: value for name, value in known.items() if getattr(row, name) != value}
    for name, value in changed.items():
        setattr(row, name, value)
    db.flush()  # so the next file of this message sees this path as taken
    return bool(changed)


def _status(db: Session, location: str, key: str) -> CatalogFileStatus:
    claimed = select(CatalogFile.id).where(
        CatalogFile.location == location,
        CatalogFile.path_key == key,
        CatalogFile.status == CatalogFileStatus.PRESENT,
    )
    taken = db.scalar(claimed) is not None
    return CatalogFileStatus.DISPUTED if taken else CatalogFileStatus.PRESENT


def _is_outside(asset: CatalogAsset, key: str) -> bool:
    if asset.folder is None:
        return True
    return not key.startswith(compare_key(asset.folder) + "/")
