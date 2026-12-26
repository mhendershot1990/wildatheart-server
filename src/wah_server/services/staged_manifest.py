"""A card's manifest while it is being uploaded: pages in the inbox (dev-docs/03 §2)."""

from collections.abc import Iterator
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import InboxItem, InboxKind, Offload, OffloadStatus
from wah_server.schemas.offloads import ManifestPage
from wah_server.services.common import get_by_uuid
from wah_server.services.upload_streams import PageRef, record_page


@dataclass(frozen=True, slots=True)
class ManifestLine:
    """One file on the card, as the launcher listed it."""

    path: str
    size_bytes: int
    mtime: str | None


@dataclass(frozen=True)
class SourceFiles:
    """The files of a card or drive, and which of them to plan."""

    lines: dict[str, ManifestLine]
    waiting: set[str] | None = None  # null: all of them


def add_manifest_page(db: Session, uuid: str, page: ManifestPage) -> int:
    """Stage one page of manifest lines; a page sent twice is ignored. Returns lines staged."""
    offload = get_registering(db, uuid)
    staged = read_manifest(db, offload)
    ref = PageRef(InboxKind.MANIFEST, "manifest", page.page)
    if not record_page(db, offload, ref, [[e.path, e.size, e.mtime] for e in page.lines]):
        return len(staged)
    paths = {entry.path for entry in page.lines}
    if len(paths) != len(page.lines) or not paths.isdisjoint(staged):
        raise AppError(422, "duplicate_manifest_path", "A file appears twice in the manifest.")
    return len(staged) + len(paths)


def get_registering(db: Session, uuid: str) -> Offload:
    """The offload, which must still be accepting manifest pages."""
    offload = get_by_uuid(db, Offload, uuid)
    if offload.status is not OffloadStatus.REGISTERING:
        raise AppError(409, "offload_already_committed", "This offload's manifest is complete.")
    return offload


def read_manifest(db: Session, offload: Offload) -> dict[str, ManifestLine]:
    """Every file line staged so far, by card path."""
    return {line.path: line for line in _lines(db, offload)}


def count_pages(db: Session, offload: Offload) -> int:
    """How many manifest pages arrived."""
    return db.scalar(select(func.count()).where(*_pages(offload))) or 0


def discard_manifest(db: Session, offload: Offload) -> None:
    """Drop the staged pages: their files are registered, or the upload starts over."""
    db.execute(delete(InboxItem).where(*_pages(offload)))


def _lines(db: Session, offload: Offload) -> Iterator[ManifestLine]:
    for lines in db.scalars(select(InboxItem.payload_json).where(*_pages(offload))):
        for path, size, mtime in lines or []:
            yield ManifestLine(path, size, mtime)


def _pages(offload: Offload) -> tuple:
    return InboxItem.offload_id == offload.id, InboxItem.kind == InboxKind.MANIFEST
