"""Clip metadata from wah-copyd's probe, and manual corrections (dev-docs/03 §7)."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import (
    Clip,
    IssueKind,
    MediaFile,
    MetadataSource,
    MetadataStatus,
    Offload,
    PlanState,
    Severity,
)
from wah_server.schemas.clips import ClipUpdate, MetadataPage, MetadataResult
from wah_server.services import audit, event_feed
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.issues import IssueSpec, auto_clear, raise_issue
from wah_server.services.offload_register import record_page
from wah_server.services.upload_streams import stream_for

SCHEMA = "wah-metadata/1"
FIELD_MAP = {
    "codec": "codec",
    "container": "container",
    "width": "width",
    "height": "height",
    "fps": "fps",
    "durationFrames": "duration_frames",
    "startTimecode": "start_tc",
    "audioChannels": "audio_channels",
    "cameraModel": "camera_model",
    "cameraSerial": "camera_serial",
    "reelName": "reel_name",
}
STATUS = {
    "extracted": MetadataStatus.EXTRACTED,
    "partial": MetadataStatus.EXTRACTED,
    "unsupported": MetadataStatus.UNSUPPORTED,
    "failed": MetadataStatus.FAILED,
}
EDITABLE = list(ClipUpdate.model_fields)


def add_page(db: Session, uuid: str, page: MetadataPage) -> MetadataResult:
    """Apply one page of wah-metadata/1 records; the summary page settles the rest."""
    offload = get_by_uuid(db, Offload, uuid)
    header = next((line for line in page.lines if "schema" in line), None)
    if header is not None and header.get("schema") != SCHEMA:
        raise AppError(422, "unknown_metadata", f"Expected {SCHEMA}.")
    stream = stream_for(db, offload, "clip_metadata", _identity(header))
    if not record_page(db, offload, stream, page.page, len(page.lines)):
        return MetadataResult(result="duplicate", matched=0, unmatched=[])
    records = [line for line in page.lines if isinstance(line.get("path"), str)]
    matched, unmatched = 0, []
    for record in records:
        clip = _clip_for(db, offload, record["path"])
        if clip is None:
            unmatched.append(record["path"])
            continue
        _apply_record(clip, record)
        matched += 1
    event_feed.metadata_filled(db, offload, matched)
    if not any("summary" in line for line in page.lines):
        return MetadataResult(result="stored", matched=matched, unmatched=unmatched)
    _finish(db, offload)
    return MetadataResult(result="completed", matched=matched, unmatched=unmatched)


def update_clip(
    db: Session, actor: Actor, uuid: str, data: ClipUpdate, expected_version: int | None
) -> Clip:
    """Manual metadata: marks the clip `manual` so a later probe upload leaves it alone."""
    clip = get_by_uuid(db, Clip, uuid)
    ensure_version(clip, expected_version)
    before = audit.snapshot(clip, EDITABLE)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(clip, field, value)
    clip.metadata_source = MetadataSource.MANUAL
    clip.metadata_status = MetadataStatus.EXTRACTED
    db.flush()
    change = audit.diff(before, audit.snapshot(clip, EDITABLE))
    audit.record(db, actor, "clip.update", clip, change)
    return clip


def rematch_records(old_clips: list[Clip], clip_at: dict[str, Clip]) -> int:
    """Give clips being regrouped away their stored probe record's new clip (by its path)."""
    records = [c.metadata_json for c in old_clips if c.metadata_json]
    records.sort(key=lambda record: "sequence" not in record)  # a sequence's record first
    count = 0
    for record in records:
        target = clip_at.get(str(record.get("path")))
        if target is None or target.metadata_json is not None:
            continue
        _apply_record(target, record)
        count += 1
    return count


def _identity(header: dict[str, Any] | None) -> str | None:
    """One stream per metadata file: the job probed (copy or in-place index) and when, since
    a job is probed again after a retry."""
    if header is None:
        return None
    return f"{header.get('jobId') or ''}\n{header.get('probedAt') or ''}"


def _clip_for(db: Session, offload: Offload, path: str) -> Clip | None:
    media = db.scalar(
        select(MediaFile).where(
            MediaFile.roll_id == offload.roll_id, MediaFile.card_relative_path == path
        )
    )
    return db.get(Clip, media.clip_id) if media and media.clip_id else None


def _apply_record(clip: Clip, record: dict[str, Any]) -> None:
    clip.metadata_json = record
    if clip.metadata_source is MetadataSource.MANUAL:
        return  # people's corrections win
    fields = record.get("fields") or {}
    for source_key, column in FIELD_MAP.items():
        if fields.get(source_key) is not None:
            setattr(clip, column, fields[source_key])
    clip.metadata_status = STATUS.get(str(record.get("status")), MetadataStatus.FAILED)
    is_header = record.get("source") == "header"
    clip.metadata_source = MetadataSource.HEADER if is_header else MetadataSource.WAH_PROBE


def _finish(db: Session, offload: Offload) -> None:
    """Clips with no record failed; one warning per offload if anything couldn't be read."""
    planned = select(MediaFile.clip_id).where(
        MediaFile.offload_id == offload.id, MediaFile.plan_state != PlanState.NOT_PLANNED
    )
    clips = db.scalars(select(Clip).where(Clip.id.in_(planned))).all()
    for clip in clips:
        if clip.metadata_status is MetadataStatus.PENDING:
            clip.metadata_status = MetadataStatus.FAILED
    unreadable = [
        c.clip_name
        for c in clips
        if c.metadata_status in {MetadataStatus.FAILED, MetadataStatus.UNSUPPORTED}
    ]
    if not unreadable:
        auto_clear(db, offload, {IssueKind.METADATA_FAILED})
        return
    message = f"No metadata for {len(unreadable)} clip(s): fill it in by hand"
    spec = IssueSpec(
        IssueKind.METADATA_FAILED, Severity.WARNING, message, details={"clips": unreadable[:50]}
    )
    raise_issue(db, offload, spec)
