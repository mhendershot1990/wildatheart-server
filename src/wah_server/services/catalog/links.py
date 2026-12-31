"""What an asset was made from, and where it is used."""

from collections.abc import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import CatalogAsset, CatalogLink, CatalogLinkKind
from wah_server.services.catalog.drafts import refused


def set_links(
    db: Session, asset: CatalogAsset, kind: CatalogLinkKind, others: Iterable[CatalogAsset]
) -> None:
    """Make these the asset's only links of this kind. 422 if it would be made from itself."""
    wanted = {other.id: other for other in others}
    if kind is CatalogLinkKind.MADE_FROM and _comes_from(db, set(wanted), asset.id):
        raise refused(f"'{asset.name}' can't be made from itself.")
    kept = [link for link in asset.links if link.kind is not kind or link.other_id in wanted]
    known = {link.other_id for link in kept if link.kind is kind}
    added = [CatalogLink(kind=kind, other=other) for i, other in wanted.items() if i not in known]
    asset.links = [*kept, *added]


def link_ids(
    db: Session, assets: Sequence[CatalogAsset]
) -> dict[tuple[int, CatalogLinkKind], list[str]]:
    """The public ids of everything these assets are linked to, in one query."""
    stmt = (
        select(CatalogLink.asset_id, CatalogLink.kind, CatalogAsset.uuid)
        .join(CatalogAsset, CatalogAsset.id == CatalogLink.other_id)
        .where(CatalogLink.asset_id.in_([asset.id for asset in assets]))
        .order_by(CatalogAsset.id)
    )
    found: dict[tuple[int, CatalogLinkKind], list[str]] = {}
    for asset_id, kind, uuid in db.execute(stmt):
        found.setdefault((asset_id, kind), []).append(uuid)
    return found


def _comes_from(db: Session, start: set[int], target: int) -> bool:
    """Whether `target` is one of these assets, or something they were made from."""
    seen: set[int] = set()
    todo = start
    while todo:
        if target in todo:
            return True
        seen |= todo
        stmt = select(CatalogLink.other_id).where(
            CatalogLink.kind == CatalogLinkKind.MADE_FROM, CatalogLink.asset_id.in_(todo)
        )
        todo = set(db.scalars(stmt)) - seen
    return False
