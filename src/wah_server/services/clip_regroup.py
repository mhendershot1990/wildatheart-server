"""Regrouping a roll's registered files into clips with the current rules (dev-docs/03).

Clips are made when an offload is committed; after a rule change this re-runs grouping over
the card's files. Same-named clips are reused (their metadata stays), new ones are
created, and old clips left empty are deleted unless someone edited their metadata or
something uses them: those keep their files and are reported. Copy plans are not touched.
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import bindparam, delete, select, update
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.models import (
    Asset,
    AssetFile,
    AssetType,
    CardFormat,
    FileRole,
    Issue,
    MetadataSource,
    Offload,
    ResolveJobItem,
)
from wah_server.models.media import LOOSE
from wah_server.services import audit
from wah_server.services.automatic_tags import AutomaticTags, load_automatic_tags
from wah_server.services.card_assets import assets_by_name, put_clip, put_loose
from wah_server.services.clip_grouping import RULE_VERSION, ClipGroup, Grouping, group_files
from wah_server.services.clip_metadata import rematch_records
from wah_server.services.common import get_by_uuid
from wah_server.services.file_status import recompute_assets
from wah_server.services.file_types import load_file_types
from wah_server.services.offload_status import recompute_card
from wah_server.services.shoot_columns import shoot_columns
from wah_server.services.verified_copies import follow_sources

BATCH = 1000
# A clip in use: an issue is about it, a Resolve job has it, or something was made from it.
USES = (Issue.asset_id, ResolveJobItem.asset_id, Asset.source_asset_id)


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
    """Re-run clip grouping over the roll's card files; idempotent."""
    offload = get_by_uuid(db, Offload, roll_uuid)
    files = _card_files(db, offload)
    old = assets_by_name(db, offload)
    types = load_file_types(db)
    grouping = group_files(files, types)
    kept = _kept(db, [c for name, c in old.items() if name not in _names(grouping)])
    if kept:
        kept_ids = {c.id for c in kept}
        held = {path for path, (asset_id, _) in files.items() if asset_id in kept_ids}
        grouping = group_files(set(files) - held, types)
    result = Regrouped(offload.name, grouping.card_format, len(old), 0)
    result.kept = sorted(c.name for c in kept)
    clip_at = _attach(db, offload, grouping, old, files)
    names = _names(grouping)
    result.created = [clip.name for clip in grouping.clips if clip.name not in old]
    gone = [c for name, c in old.items() if name not in names and c not in kept]
    result.rematched = rematch_records(gone, clip_at)
    result.removed = sorted(c.name for c in gone)
    _delete(db, [c.id for c in gone])
    if not grouping.loose:
        _delete_loose(db, offload)
    offload.card_format = CardFormat(grouping.card_format)
    result.clips_after = len(old) - len(gone) + len(result.created)
    recompute_assets(db, offload)
    recompute_card(db, offload)
    _audit(db, actor, offload, result)
    return result


def _card_files(db: Session, offload: Offload) -> dict[str, tuple[int, int | None]]:
    """Each card path's asset and asset type."""
    rows = db.execute(
        select(AssetFile.card_relative_path, AssetFile.asset_id, AssetFile.asset_type_id).where(
            AssetFile.offload_id == offload.id, AssetFile.source_file_id.is_(None)
        )
    )
    return {path: (asset_id, type_id) for path, asset_id, type_id in rows if path}


def _names(grouping: Grouping) -> set[str]:
    return {clip.name for clip in grouping.clips}


def _kept(db: Session, vanishing: list[Asset]) -> list[Asset]:
    """Clips that would vanish but must stay: manual metadata, or used elsewhere."""
    used = _used(db, [c.id for c in vanishing])
    return [c for c in vanishing if c.metadata_source is MetadataSource.MANUAL or c.id in used]


def _used(db: Session, ids: list[int]) -> set[int]:
    used: set[int] = set()
    for column in USES:
        for start in range(0, len(ids), BATCH):
            rows = db.scalars(select(column).where(column.in_(ids[start : start + BATCH])))
            used |= {asset_id for asset_id in rows if asset_id is not None}
    return used


def _attach(
    db: Session,
    offload: Offload,
    grouping: Grouping,
    old: dict[str, Asset],
    files: dict[str, tuple[int, int | None]],
) -> dict[str, Asset]:
    """Find or create each grouped clip and point its files (and the loose files) at it.
    Returns the clip each grouped path now belongs to."""
    clip_at: dict[str, Asset] = {}
    rows: list[dict[str, Any]] = []
    automatic = load_automatic_tags(db)
    types = {t.key: t.id for t in db.scalars(select(AssetType))}
    for group in grouping.clips:
        lead = next((p for p, role in group.members if role is not FileRole.SIDECAR), None)
        asset_id, type_id = files[lead or group.members[0][0]]
        clip = put_clip(db, offload, old, group)
        if group.name not in old:
            _take_details(clip, db.get_one(Asset, asset_id))
        clip.asset_type_id = type_id
        db.flush()
        sidecar = _sidecar_type(automatic, group, types, type_id)
        clip_at |= dict.fromkeys((p for p, _ in group.members), clip)
        for path, role in group.members:
            rows.append(_row(path, role, clip.id, sidecar if role is FileRole.SIDECAR else type_id))
    if grouping.loose:
        loose_id = put_loose(db, offload).id
        rows += [_row(p, role, loose_id, files[p][1]) for p, role in grouping.loose.items()]
    _update_files(db, offload, rows)
    return clip_at


def _sidecar_type(
    automatic: AutomaticTags, group: ClipGroup, types: dict[str, int], type_id: int | None
) -> int | None:
    """The tag its clip's sidecars get, by id."""
    key = next((key for key, known in types.items() if known == type_id), None)
    found = automatic.for_sidecars(group, key)
    return types[found] if found else None


def _row(path: str, role: FileRole, asset_id: int, type_id: int | None) -> dict[str, Any]:
    return {"_path": path, "asset_id": asset_id, "role": role, "asset_type_id": type_id}


def _take_details(clip: Asset, before: Asset) -> None:
    """A new clip was shot like the asset its main file came from."""
    clip.roll = before.roll
    for name, value in shoot_columns(before).items():
        setattr(clip, name, value)


def _update_files(db: Session, offload: Offload, rows: list[dict[str, Any]]) -> None:
    stmt = (
        update(AssetFile)
        .where(
            AssetFile.offload_id == offload.id, AssetFile.card_relative_path == bindparam("_path")
        )
        .values({name: bindparam(name) for name in ("asset_id", "role", "asset_type_id")})
        .execution_options(synchronize_session=False)
    )
    for start in range(0, len(rows), BATCH):
        db.connection().execute(stmt, rows[start : start + BATCH])
    follow_sources(db, offload)


def _delete(db: Session, ids: list[int]) -> None:
    db.flush()
    for start in range(0, len(ids), BATCH):
        db.execute(delete(Asset).where(Asset.id.in_(ids[start : start + BATCH])))
    db.expire_all()


def _delete_loose(db: Session, offload: Offload) -> None:
    """The loose-files asset, once every file is in a clip and nothing refers to it."""
    ids = list(
        db.scalars(
            select(Asset.id).where(Asset.offload_id == offload.id, Asset.grouping_rule == LOOSE)
        )
    )
    if not _used(db, ids):
        _delete(db, ids)


def _audit(db: Session, actor: Actor, offload: Offload, result: Regrouped) -> None:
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
    audit.record(db, actor, "roll.regroup", offload, change)
