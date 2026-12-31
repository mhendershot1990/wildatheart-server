"""Finding names that are nearly the same, before a second one is added."""

import re
from difflib import SequenceMatcher
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import CatalogAsset, CatalogAssetStatus
from wah_server.services.catalog.patterns import compare_key, path_safe

ALIKE = 0.85  # 1 is the same name


def similar(db: Session, type_key: str, belongs_to: UUID | None, name: str) -> list[CatalogAsset]:
    """Assets of this type in the same place whose name is close to this one."""
    stmt = select(CatalogAsset).where(
        CatalogAsset.type == type_key, CatalogAsset.status == CatalogAssetStatus.ACTIVE
    )
    if belongs_to is not None:
        stmt = stmt.where(CatalogAsset.home.has(CatalogAsset.uuid == str(belongs_to)))
    return [asset for asset in db.scalars(stmt) if _alike(name, asset.name)]


def _alike(one: str, other: str) -> bool:
    if re.findall(r"\d+", one) != re.findall(r"\d+", other):  # "Episode 134" and "Episode 135"
        return False
    return SequenceMatcher(None, _plain(one), _plain(other)).ratio() >= ALIKE


def _plain(name: str) -> str:
    return compare_key(path_safe(name)).replace("-", "")
