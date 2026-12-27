"""Clip metadata from wah-copyd's probe, and manual corrections (dev-docs/03 §7)."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import (
    Asset,
    AssetFile,
    CopyJob,
    InboxKind,
    IssueKind,
    MetadataSource,
    MetadataStatus,
    Offload,
    PlanState,
    Severity,
)
from wah_server.models.media import NOT_CLIPS, is_clip
from wah_server.schemas.clips import ClipUpdate, MetadataPage, MetadataResult
from wah_server.services import audit, event_feed
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.issues import IssueSpec, auto_clear, raise_issue
from wah_server.services.job_files import in_job
from wah_server.services.upload_streams import PageRef, record_page, stream_for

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
FRAME_MAP = {"firstFrame": "first_frame", "lastFrame": "last_frame", "frames": "frame_count"}
STATUS = {
    "extracted": MetadataStatus.EXTRACTED,
    "partial": MetadataStatus.EXTRACTED,
    "unsupported": MetadataStatus.UNSUPPORTED,
    "failed": MetadataStatus.FAILED,
}
EDITABLE = list(ClipUpdate.model_fields)


def add_page(db: Session, uuid: str, page: MetadataPage) -> MetadataResult:
    """Apply one page of wah-metadata/1 records; the summary page settles the rest."""
    job = get_by_uuid(db, CopyJob, uuid)
    offload = job.offload
    header = next((line for line in page.lines if "schema" in line), None)
    if header is not None and header.get("schema") != SCHEMA:
        raise AppError(422, "unknown_metadata", f"Expected {SCHEMA}.")
    stream = stream_for(db, offload, f"clip_metadata:{job.id}", _identity(header))
    if not record_page(db, offload, PageRef(InboxKind.CLIP_METADATA, stream, page.page)):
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
    _finish(db, job)
    return MetadataResult(result="completed", matched=matched, unmatched=unmatched)


def get_clip(db: Session, uuid: str) -> Asset:
    """A clip by uuid; 404 for other kinds of asset."""
    clip = get_by_uuid(db, Asset, uuid)
    if clip.grouping_rule in {None, *NOT_CLIPS}:
        raise AppError(404, "not_found", "No clips with that id.")
    return clip


def update_clip(
    db: Session, actor: Actor, uuid: str, data: ClipUpdate, expected_version: int | None
) -> Asset:
    """Manual metadata: marks the clip `manual` so a later probe upload leaves it alone."""
    clip = get_clip(db, uuid)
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


def rematch_records(old_clips: list[Asset], clip_at: dict[str, Asset]) -> int:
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


def _clip_for(db: Session, offload: Offload, path: str) -> Asset | None:
    media = db.scalar(
        select(AssetFile).where(
            AssetFile.offload_id == offload.id, AssetFile.card_relative_path == path
        )
    )
    return db.scalar(select(Asset).where(Asset.id == media.asset_id, is_clip())) if media else None


def _apply_record(clip: Asset, record: dict[str, Any]) -> None:
    clip.metadata_json = record
    _apply_frames(clip, record.get("sequence"))
    if clip.metadata_source is MetadataSource.MANUAL:
        return  # people's corrections win
    fields = record.get("fields") or {}
    for source_key, column in FIELD_MAP.items():
        if fields.get(source_key) is not None:
            setattr(clip, column, fields[source_key])
    clip.metadata_status = STATUS.get(str(record.get("status")), MetadataStatus.FAILED)
    is_header = record.get("source") == "header"
    clip.metadata_source = MetadataSource.HEADER if is_header else MetadataSource.WAH_PROBE


def _apply_frames(clip: Asset, sequence: object) -> None:
    if not isinstance(sequence, dict):
        return
    for source_key, column in FRAME_MAP.items():
        if isinstance(sequence.get(source_key), int):
            setattr(clip, column, sequence[source_key])


def _finish(db: Session, job: CopyJob) -> None:
    """Clips with no record failed; one warning per copy job if anything couldn't be read."""
    planned = select(AssetFile.asset_id).where(
        in_job(job), AssetFile.plan_state != PlanState.NOT_PLANNED
    )
    clips = db.scalars(select(Asset).where(Asset.id.in_(planned), is_clip())).all()
    for clip in clips:
        if clip.metadata_status is MetadataStatus.PENDING:
            clip.metadata_status = MetadataStatus.FAILED
    unreadable = [
        c.name
        for c in clips
        if c.metadata_status in {MetadataStatus.FAILED, MetadataStatus.UNSUPPORTED}
    ]
    if not unreadable:
        auto_clear(db, job, {IssueKind.METADATA_FAILED})
        return
    message = f"No metadata for {len(unreadable)} clip(s): fill it in by hand"
    spec = IssueSpec(
        IssueKind.METADATA_FAILED, Severity.WARNING, message, details={"clips": unreadable[:50]}
    )
    raise_issue(db, job, spec)
