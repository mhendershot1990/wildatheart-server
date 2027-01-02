"""The files of an asset: pointers to a place on a location."""

from collections.abc import Sequence

from sqlalchemy import literal_column, select, tuple_
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import Asset, AssetFile, AssetStatus, FileStatus
from wah_server.paths import UnsafePathError, normalize_relative_path
from wah_server.schemas.catalog import FileIn
from wah_server.services import audit
from wah_server.services.catalog.drafts import refused
from wah_server.services.catalog.patterns import compare_key
from wah_server.services.storage_roots import find_root

# Written into the query as they are: with parameters, SQLite can't use the index of live paths and
# reads every file there is.
IS_LIVE = AssetFile.status.in_([literal_column("'present'"), literal_column("'reserved'")])


def record_files(db: Session, asset: Asset, files: list[FileIn]) -> bool:
    """Add or update files that exist on a drive; True if anything changed.

    A strange path is recorded and flagged, never refused: the file is already there.
    """
    released = asset.status is AssetStatus.DELETED
    changed = [_record_file(db, asset, file, released=released) for file in files]
    if files and asset.status is not AssetStatus.ACTIVE:
        asset.status = AssetStatus.ACTIVE  # written after all
    db.flush()
    return any(changed)


def files_to_check(db: Session) -> Sequence[AssetFile]:
    """Files a person has to look at: two assets on one path, or outside the layout."""
    disputed = select(AssetFile.location, AssetFile.path_key).where(
        AssetFile.status == FileStatus.DISPUTED
    )
    same_path = tuple_(AssetFile.location, AssetFile.path_key).in_(disputed)
    stray = AssetFile.outside_layout & (AssetFile.status == FileStatus.PRESENT)
    stmt = select(AssetFile).where(AssetFile.status != FileStatus.DELETED, same_path | stray)
    return db.scalars(stmt.order_by(AssetFile.location, AssetFile.path_key)).all()


def reserved_files(db: Session) -> Sequence[AssetFile]:
    """Paths held for files that aren't written yet, oldest first."""
    stmt = select(AssetFile).where(AssetFile.status == FileStatus.RESERVED)
    return db.scalars(stmt.order_by(AssetFile.id)).all()


def give_path(db: Session, actor: Actor, file_id: int) -> AssetFile:
    """Settle a path two assets claim: it is this one's."""
    file = _find(db, file_id, FileStatus.DISPUTED)
    others = select(AssetFile).where(
        AssetFile.location == file.location,
        AssetFile.path_key == file.path_key,
        AssetFile.id != file.id,
    )
    for other in db.scalars(others):
        drop_file(other)
    db.flush()  # the path has to be free first
    file.status = FileStatus.PRESENT
    return _settled(db, actor, file)


def reject_claim(db: Session, actor: Actor, file_id: int) -> AssetFile:
    """Settle a path two assets claim: it isn't this one's."""
    file = _find(db, file_id, FileStatus.DISPUTED)
    drop_file(file)
    return _settled(db, actor, file)


def accept_outside(db: Session, actor: Actor, file_id: int) -> AssetFile:
    """Leave a file where it is, though that isn't where the layout puts it."""
    file = _find(db, file_id, FileStatus.PRESENT)
    file.outside_layout = False
    return _settled(db, actor, file)


def release_path(db: Session, actor: Actor, file_id: int) -> AssetFile:
    """Stop holding a path a tool never wrote to."""
    file = _find(db, file_id, FileStatus.RESERVED)
    drop_file(file)
    return _settled(db, actor, file)


def drop_file(file: AssetFile) -> None:
    """The asset no longer has this file. An asset that never got a file goes with it."""
    file.status = FileStatus.DELETED
    asset = file.asset
    if asset.status is AssetStatus.RESERVED and all(
        f.status is FileStatus.DELETED for f in asset.files
    ):
        asset.status = AssetStatus.DELETED


def _find(db: Session, file_id: int, expected: FileStatus) -> AssetFile:
    file = db.get(AssetFile, file_id)
    if file is None or file.status is not expected:
        raise AppError(409, "already_settled", "Someone already settled this file.")
    return file


def _settled(db: Session, actor: Actor, file: AssetFile) -> AssetFile:
    db.flush()
    after = {"path": file.path, "status": file.status.value, "outside": file.outside_layout}
    audit.record(db, actor, "catalog.file.settle", file.asset, audit.Change(after=after))
    return file


def _record_file(db: Session, asset: Asset, file: FileIn, *, released: bool) -> bool:
    find_root(db, file.location)
    try:
        path = normalize_relative_path(file.path)
    except UnsafePathError as error:
        raise refused(f"'{file.path}' isn't a path on '{file.location}': {error}.") from error
    key = compare_key(path)
    row = next((f for f in asset.files if (f.location, f.path_key) == (file.location, key)), None)
    if row is None:
        row = AssetFile(
            location=file.location,
            path=path,
            path_key=key,
            status=_status(db, file.location, key),
            outside_layout=_is_outside(asset, key),
        )
        asset.files.append(row)
    was = row.status
    if was is FileStatus.RESERVED:
        row.status = FileStatus.PRESENT
    elif released and was is FileStatus.DELETED:
        row.status = _status(db, file.location, key)
    known = file.model_dump(include={"frames", "size", "checksum", "verified_at"})
    changed = {name: value for name, value in known.items() if getattr(row, name) != value}
    for name, value in changed.items():
        setattr(row, name, value)
    db.flush()  # so the next file of this message sees this path as taken
    return bool(changed) or row.status is not was


def _status(db: Session, location: str, key: str) -> FileStatus:
    claimed = select(AssetFile.id).where(
        AssetFile.location == location,
        AssetFile.path_key == key,
        IS_LIVE,
    )
    taken = db.scalar(claimed) is not None
    return FileStatus.DISPUTED if taken else FileStatus.PRESENT


def _is_outside(asset: Asset, key: str) -> bool:
    if asset.folder is None:
        return True
    return not key.startswith(compare_key(asset.folder) + "/")
