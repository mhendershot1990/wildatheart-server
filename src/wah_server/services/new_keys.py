"""Making the permanent key of a new setup item from its name."""

import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import (
    AssetType,
    PathTemplate,
    ProjectField,
    RenderPreset,
    ResolveProject,
    StorageRoot,
    Workflow,
)
from wah_server.templates import BUILTIN_FIELDS

type Keyed = (
    type[AssetType]
    | type[StorageRoot]
    | type[PathTemplate]
    | type[Workflow]
    | type[RenderPreset]
    | type[ProjectField]
)
MAX_LENGTH = 32


def free_key(db: Session, model: Keyed, name: str) -> str:
    """`Other audio` gives `other_audio`, or `other_audio_2` if that is taken or archived."""
    taken = set(db.scalars(select(model.key)))
    return _first_free(name, taken | BUILTIN_FIELDS if model is ProjectField else taken)


def free_resolve_project_key(db: Session, project_uuid: str, name: str) -> str:
    """Free in its project only: every project can have an `edit`, which workflows name."""
    in_project = ResolveProject.project.has(uuid=project_uuid)
    return _first_free(name, set(db.scalars(select(ResolveProject.key).where(in_project))))


def _first_free(name: str, taken: set[str]) -> str:
    base = _plain(name)
    key = base
    number = 2
    while key in taken:
        key = f"{base[: MAX_LENGTH - 4]}_{number}"
        number += 1
    return key


def _plain(name: str) -> str:
    """Lowercase letters, digits and `_`, starting with a letter."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    plain = re.sub(r"[^a-z0-9]+", "_", ascii_name.lower()).strip("_")
    if len(plain) < 2 or plain[0].isdigit():
        plain = f"item_{plain}"
    return plain[:MAX_LENGTH].strip("_")
