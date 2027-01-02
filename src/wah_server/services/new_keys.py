"""Making the permanent key of a new location from its name."""

import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import StorageRoot

MAX_LENGTH = 32


def free_key(db: Session, name: str) -> str:
    """`Other storage` gives `other_storage`, or `other_storage_2` if that is taken or archived."""
    taken = set(db.scalars(select(StorageRoot.key)))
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
