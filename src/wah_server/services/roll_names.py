"""Naming a roll nobody named: an `as_is` offload of a drive (dev-docs/03 §2)."""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import Offload, Project

MAX_LENGTH = 64
NOT_ALLOWED = re.compile(r"[^A-Za-z0-9_.-]+")
FALLBACK = "ROLL"


def derived_roll_name(
    db: Session, project: Project, volume_name: str | None, volume_uuid: str | None, source: str
) -> str:
    """The same card's roll if known, else the volume (or folder) name, unique in the project."""
    if volume_uuid:
        known = db.scalar(
            select(Offload.name).where(
                Offload.project_id == project.id, Offload.volume_uuid == volume_uuid
            )
        )
        if known is not None:
            return known
    base = sanitize(volume_name or source.rstrip("/").rsplit("/", 1)[-1])
    taken = set(db.scalars(select(Offload.name).where(Offload.project_id == project.id)))
    return unique_name(base, taken)


def sanitize(raw: str) -> str:
    """Fit a volume or folder name to the roll name pattern (letters, digits, `_.-`)."""
    cleaned = NOT_ALLOWED.sub("_", raw).strip("_.-")[:MAX_LENGTH]
    return cleaned or FALLBACK


def unique_name(base: str, taken: set[str]) -> str:
    """`base`, else `base_2`, `base_3`…, cut to fit the length limit."""
    if base not in taken:
        return base
    number = 2
    while True:
        suffix = f"_{number}"
        name = base[: MAX_LENGTH - len(suffix)] + suffix
        if name not in taken:
            return name
        number += 1
