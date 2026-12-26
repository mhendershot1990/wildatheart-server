"""The assets of a source: one per clip, document or Mac package, plus one for a card's own
index files."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import Asset, MetadataStatus, Offload
from wah_server.models.assets import CARD_EXTRAS
from wah_server.models.media import LOOSE
from wah_server.services.asset_types import get_active_type
from wah_server.services.clip_grouping import RULE_VERSION, ClipGroup
from wah_server.services.clip_grouping.sequences import frame_range
from wah_server.services.copy_plan import Decision
from wah_server.services.shoot_columns import camera_columns, day_columns, shoot_columns

LOOSE_NAME = "Loose files"


def assets_by_name(db: Session, offload: Offload) -> dict[str, Asset]:
    """The source's assets as registered so far, without the loose files."""
    named = Asset.grouping_rule != LOOSE
    assets = db.scalars(select(Asset).where(Asset.offload_id == offload.id, named))
    return {asset.name: asset for asset in assets}


def put_clip(db: Session, offload: Offload, known: dict[str, Asset], group: ClipGroup) -> Asset:
    """The asset for a group: the one with its name, else a new one with the card's details."""
    clip = known.get(group.name)
    if clip is None:
        clip = _new_asset(offload, group.name)
        clip.metadata_status = MetadataStatus.PENDING if group.is_clip else None
        db.add(clip)
    clip.grouping_rule = group.rule
    clip.rule_version = RULE_VERSION
    clip.first_frame, clip.last_frame, clip.frame_count = frame_range(group)
    return clip


def apply_decision(asset: Asset, decision: Decision) -> None:
    """Put the plan's asset type, roll, camera and day on the asset. Details nobody gave
    leave what is there: the clip's own metadata may have filled them in."""
    asset.asset_type_id = decision.asset_type.id if decision.asset_type else None
    asset.roll = decision.shot.roll
    given = camera_columns(decision.shot.camera) | day_columns(decision.shot.day)
    for name, value in given.items():
        if value is not None:
            setattr(asset, name, value)


def put_loose(db: Session, offload: Offload) -> Asset:
    """The asset holding the card's own index files, made when first needed."""
    loose = db.scalar(
        select(Asset).where(Asset.offload_id == offload.id, Asset.grouping_rule == LOOSE)
    )
    if loose is None:
        loose = _new_asset(offload, LOOSE_NAME)
        loose.asset_type_id = get_active_type(db, CARD_EXTRAS).id
        loose.grouping_rule = LOOSE
        db.add(loose)
        db.flush()
    return loose


def _new_asset(offload: Offload, name: str) -> Asset:
    return Asset(
        project_id=offload.project_id,
        offload_id=offload.id,
        name=name,
        roll=offload.name,
        **shoot_columns(offload),
    )
