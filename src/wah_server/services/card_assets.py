"""The assets of a card: one per clip, plus one for the files that belong to no clip."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import Asset, MetadataStatus, Offload
from wah_server.models.assets import CARD_EXTRAS
from wah_server.models.media import LOOSE, is_clip
from wah_server.services.asset_types import get_active_type
from wah_server.services.clip_grouping import RULE_VERSION, ClipGroup
from wah_server.services.clip_grouping.sequences import frame_range
from wah_server.services.shoot_columns import shoot_columns

LOOSE_NAME = "Loose files"


def clips_by_name(db: Session, offload: Offload) -> dict[str, Asset]:
    """The card's clips as registered so far."""
    clips = db.scalars(select(Asset).where(Asset.offload_id == offload.id, is_clip()))
    return {clip.name: clip for clip in clips}


def put_clip(
    db: Session, offload: Offload, known: dict[str, Asset], group: ClipGroup, asset_type_id: int
) -> Asset:
    """The asset for a grouped clip: the one with its name, else a new one."""
    clip = known.get(group.name)
    if clip is None:
        clip = _new_asset(offload, group.name, asset_type_id)
        clip.metadata_status = MetadataStatus.PENDING
        db.add(clip)
    clip.asset_type_id = asset_type_id
    clip.grouping_rule = group.rule
    clip.rule_version = RULE_VERSION
    clip.first_frame, clip.last_frame, clip.frame_count = frame_range(group)
    return clip


def put_loose(db: Session, offload: Offload) -> Asset:
    """The asset holding the card's loose files, made when first needed."""
    loose = db.scalar(
        select(Asset).where(Asset.offload_id == offload.id, Asset.grouping_rule == LOOSE)
    )
    if loose is None:
        loose = _new_asset(offload, LOOSE_NAME, get_active_type(db, CARD_EXTRAS).id)
        loose.grouping_rule = LOOSE
        db.add(loose)
        db.flush()
    return loose


def _new_asset(offload: Offload, name: str, asset_type_id: int) -> Asset:
    return Asset(
        project_id=offload.project_id,
        offload_id=offload.id,
        name=name,
        asset_type_id=asset_type_id,
        **shoot_columns(offload),
    )
