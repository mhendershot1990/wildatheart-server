"""Regrouping a roll's registered files into clips with the current rules (dev-docs/03).

Clips are made when an offload is committed; after a rule change this re-runs grouping over
the roll's media files. Same-named clips are reused (their metadata stays), new ones are
created, and old clips left empty are deleted unless someone edited their metadata or
something uses them: those keep their files and are reported. Copy plans are not touched.
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import bindparam, delete, select, update
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.models import (
    CardFormat,
    Clip,
    MediaFile,
    MetadataSource,
    OffloadIssue,
    ProjectAssetSource,
    Proxy,
    ResolveJobItem,
    Roll,
)
from wah_server.services import audit
from wah_server.services.clip_grouping import RULE_VERSION, Grouping, group_files
from wah_server.services.clip_metadata import rematch_records
from wah_server.services.common import get_by_uuid
from wah_server.services.file_status import recompute_clips
from wah_server.services.file_types import load_file_types
from wah_server.services.offload_status import recompute_roll

BATCH = 1000
USES = (OffloadIssue, ProjectAssetSource, ResolveJobItem, Proxy)


@dataclass
class Regrouped:
    roll: str
    card_format: str
    clips_before: int
    clips_after: int
    created: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)  # would vanish, but edited or in use
    rematched: int = 0


def regroup_roll(db: Session, actor: Actor, roll_uuid: str) -> Regrouped:
    """Re-run clip grouping over the roll's media files; idempotent."""
    roll = get_by_uuid(db, Roll, roll_uuid)
    files = dict(
        db.execute(
            select(MediaFile.card_relative_path, MediaFile.clip_id).where(
                MediaFile.roll_id == roll.id
            )
        ).all()
    )
    old = {c.clip_name: c for c in db.scalars(select(Clip).where(Clip.roll_id == roll.id))}
    types = load_file_types(db)
    grouping = group_files(sorted(files), types)
    kept = _kept(db, [c for name, c in old.items() if name not in _names(grouping)])
    if kept:
        held = {path for path, clip_id in files.items() if clip_id in {c.id for c in kept}}
        grouping = group_files(sorted(set(files) - held), types)
    result = Regrouped(roll.name, grouping.card_format, len(old), 0)
    result.kept = sorted(c.clip_name for c in kept)
    clip_at = _attach(db, roll, grouping, old, result)
    names = _names(grouping)
    gone = [c for name, c in old.items() if name not in names and c not in kept]
    result.rematched = rematch_records(gone, clip_at)
    _delete(db, gone, result)
    roll.card_format = CardFormat(grouping.card_format)
    result.clips_after = len(old) - len(gone) + len(result.created)
    recompute_clips(db, roll)
    recompute_roll(db, roll)
    _audit(db, actor, roll, result)
    return result


def _names(grouping: Grouping) -> set[str]:
    return {clip.name for clip in grouping.clips}


def _kept(db: Session, vanishing: list[Clip]) -> list[Clip]:
    """Clips that would vanish but must stay: manual metadata, or used elsewhere."""
    ids = [c.id for c in vanishing]
    used: set[int | None] = set()
    for model in USES:
        column = model.clip_id
        used |= set(db.scalars(select(column).where(column.in_(ids))))
    return [c for c in vanishing if c.metadata_source is MetadataSource.MANUAL or c.id in used]


def _attach(
    db: Session, roll: Roll, grouping: Grouping, old: dict[str, Clip], result: Regrouped
) -> dict[str, Clip]:
    """Find or create each grouped clip and point its files (and the loose files) at it.
    Returns the clip each grouped path now belongs to."""
    clip_at: dict[str, Clip] = {}
    rows: list[dict[str, Any]] = []
    for group in grouping.clips:
        clip = old.get(group.name)
        if clip is None:
            clip = Clip(project_id=roll.project_id, roll_id=roll.id, clip_name=group.name)
            db.add(clip)
            result.created.append(group.name)
        clip.grouping_rule = group.rule
        clip.rule_version = RULE_VERSION
        db.flush()
        clip_at |= dict.fromkeys((p for p, _ in group.members), clip)
        rows += [{"_path": p, "clip_id": clip.id, "role": role} for p, role in group.members]
    rows += [{"_path": p, "clip_id": None, "role": role} for p, role in grouping.loose.items()]
    _update_files(db, roll, rows)
    return clip_at


def _update_files(db: Session, roll: Roll, rows: list[dict[str, Any]]) -> None:
    stmt = (
        update(MediaFile)
        .where(MediaFile.roll_id == roll.id, MediaFile.card_relative_path == bindparam("_path"))
        .values(clip_id=bindparam("clip_id"), role=bindparam("role"))
        .execution_options(synchronize_session=False)
    )
    for start in range(0, len(rows), BATCH):
        db.connection().execute(stmt, rows[start : start + BATCH])


def _delete(db: Session, gone: list[Clip], result: Regrouped) -> None:
    ids = [c.id for c in gone]
    for start in range(0, len(ids), BATCH):
        db.execute(delete(Clip).where(Clip.id.in_(ids[start : start + BATCH])))
    db.expire_all()
    result.removed = sorted(c.clip_name for c in gone)


def _audit(db: Session, actor: Actor, roll: Roll, result: Regrouped) -> None:
    after = {
        "card_format": result.card_format,
        "rule_version": RULE_VERSION,
        "clips": result.clips_after,
        "created": len(result.created),
        "removed": len(result.removed),
        "kept": result.kept[:50],
        "metadata_rematched": result.rematched,
    }
    change = audit.Change(before={"clips": result.clips_before}, after=after)
    audit.record(db, actor, "roll.regroup", roll, change)
