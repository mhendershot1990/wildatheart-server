"""Reconciling a wah-transfer-log/1 against the plan, page by page (dev-docs/03 §6)."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.models import (
    AssetFile,
    CopyJob,
    CopyStatus,
    FileRole,
    IssueKind,
    OffloadDestination,
    PlanState,
    Severity,
)
from wah_server.services.card_assets import put_loose
from wah_server.services.issues import IssueSpec, raise_issue

FAILURE_KINDS = {
    "source_changed": IssueKind.SOURCE_CHANGED,
    "source_read_error": IssueKind.SOURCE_READ_ERROR,
    "source_manifest_mismatch": IssueKind.SOURCE_MANIFEST_MISMATCH,
}


@dataclass(frozen=True)
class Run:
    """The copy job a log is about, and its destinations by wah-copyd's ids."""

    job: CopyJob
    is_index: bool
    destinations: dict[str, OffloadDestination]


def reconcile_lines(db: Session, run: Run, lines: list[dict[str, Any]]) -> list[AssetFile]:
    """Apply one page of file lines; returns the media files touched."""
    paths = [line["path"] for line in lines]
    known = {
        str(m.card_relative_path): m
        for m in db.scalars(
            select(AssetFile).where(
                AssetFile.offload_id == run.job.offload_id, AssetFile.card_relative_path.in_(paths)
            )
        )
    }
    touched = []
    for line in lines:
        media = known.get(line["path"]) or _unexpected(db, run.job, line)
        if run.is_index:
            _mark_indexed(media, line)
        else:
            _apply_copy_line(db, run, media, line)
        touched.append(media)
    return touched


def _apply_copy_line(db: Session, run: Run, media: AssetFile, line: dict[str, Any]) -> None:
    if line.get("state") == "failed":
        _fail(db, run.job, media, line)
        return
    if line.get("size") != media.size_bytes:
        _flag(
            db, run.job, media, IssueKind.SIZE_MISMATCH, f"{media.card_relative_path}: size changed"
        )
        return
    source = line.get("source") or {}
    digest = source.get("xxh64")
    if digest and media.checksum and digest != media.checksum:
        message = f"{media.card_relative_path}: copies disagree with an earlier copy"
        _flag(db, run.job, media, IssueKind.CHECKSUM_MISMATCH, message)
        return
    if digest:
        media.checksum, media.checksum_algo = digest, "xxh64"
    media.extra_checksums = {k: v for k, v in source.items() if k != "xxh64"} or None
    for destination_id, result in (line.get("destinations") or {}).items():
        destination = run.destinations.get(destination_id)
        if destination is not None and result.get("state") in {"verified", "written"}:
            _record_copy(db, media, destination, result, line)


def _record_copy(
    db: Session,
    media: AssetFile,
    destination: OffloadDestination,
    result: dict[str, Any],
    line: dict[str, Any],
) -> None:
    verified = result.get("state") == "verified"
    if verified and result.get("xxh64") != media.checksum:
        return
    existing = db.scalar(
        select(AssetFile.id).where(
            AssetFile.source_file_id == media.id,
            AssetFile.offload_destination_id == destination.id,
        )
    )
    if existing is None:
        target = str(line.get("target") or line["path"])
        path = f"{destination.destination_path}/{target}"
        db.add(_copy(media, destination, path, verified=verified))
    if media.copy_status in {CopyStatus.EXPECTED, CopyStatus.FAILED, CopyStatus.MISSING}:
        media.copy_status = CopyStatus.COPIED


def _copy(
    media: AssetFile, destination: OffloadDestination, path: str, *, verified: bool
) -> AssetFile:
    """Only a verified copy gets a checksum, so only that counts as safe."""
    return AssetFile(
        asset_id=media.asset_id,
        project_id=media.project_id,
        offload_id=media.offload_id,
        asset_type_id=media.asset_type_id,
        role=media.role,
        filename=media.filename,
        extension=media.extension,
        size_bytes=media.size_bytes,
        source_file_id=media.id,
        offload_destination_id=destination.id,
        storage_root_id=destination.storage_root_id,
        path=path,
        checksum=media.checksum if verified else None,
        checksum_algo=media.checksum_algo if verified else None,
        verified_at=utcnow() if verified else None,
    )


def _fail(db: Session, job: CopyJob, media: AssetFile, line: dict[str, Any]) -> None:
    kind = FAILURE_KINDS.get(line.get("failureKind") or "", IssueKind.VERIFICATION_ISSUE)
    _flag(db, job, media, kind, f"{media.card_relative_path}: {line.get('error') or kind.value}")


def _flag(db: Session, job: CopyJob, media: AssetFile, kind: IssueKind, message: str) -> None:
    media.copy_status = CopyStatus.FAILED
    raise_issue(db, job, IssueSpec(kind, Severity.ERROR, message, media=media))


def _mark_indexed(media: AssetFile, line: dict[str, Any]) -> None:
    if media.plan_state is PlanState.IN_PLACE and line.get("state") == "done":
        media.copy_status = CopyStatus.INDEXED
        media.checksum = (line.get("source") or {}).get("xxh64")
        media.checksum_algo = "xxh64"


def _unexpected(db: Session, job: CopyJob, line: dict[str, Any]) -> AssetFile:
    """A file in the log that was never in the manifest: recorded, and flagged as a warning."""
    offload = job.offload
    name = line["path"].rsplit("/", 1)[-1]
    media = AssetFile(
        project_id=offload.project_id,
        offload_id=offload.id,
        attempt=offload.attempt,
        asset_id=put_loose(db, offload).id,
        card_relative_path=line["path"],
        filename=name,
        extension=name.rsplit(".", 1)[-1].lower() if "." in name else "",
        role=FileRole.OTHER,
        plan_state=PlanState.NOT_PLANNED,
        size_bytes=int(line.get("size") or 0),
        copy_status=CopyStatus.UNEXPECTED,
    )
    db.add(media)
    db.flush()
    message = f"{media.card_relative_path} was copied but isn't in the manifest"
    raise_issue(
        db, job, IssueSpec(IssueKind.UNEXPECTED_FILE, Severity.WARNING, message, media=media)
    )
    return media
