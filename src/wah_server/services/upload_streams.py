"""Paged uploads: which pages arrived, and which file each belongs to (dev-docs/03 §5, §7).

A wah-copyd result file names itself only in its header, which travels on page 1. Every file
(one log per run of a job, one metadata file per probe) gets its own stream, keyed by a digest
of that header identity; a headerless page continues the stream its page 1 opened.
"""

import hashlib
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import InboxItem, InboxKind, Offload


@dataclass(frozen=True)
class PageRef:
    """One page of one uploaded file."""

    kind: InboxKind
    stream: str
    page: int


def record_page(db: Session, offload: Offload, ref: PageRef, payload: Any = None) -> bool:
    """Put a page in the inbox; False if it already arrived (an idempotent resend)."""
    seen = db.scalar(
        select(InboxItem.id).where(
            InboxItem.offload_id == offload.id,
            InboxItem.stream == ref.stream,
            InboxItem.page == ref.page,
        )
    )
    if seen is not None:
        return False
    db.add(
        InboxItem(
            kind=ref.kind,
            offload_id=offload.id,
            stream=ref.stream,
            page=ref.page,
            payload_json=payload,
        )
    )
    return True


def stream_for(db: Session, offload: Offload, prefix: str, identity: str | None) -> str:
    """The stream for a page: its header's identity, else the newest stream under `prefix`."""
    if identity is not None:
        return f"{prefix}:{digest(identity)}"
    newest = db.scalar(
        select(InboxItem.stream)
        .where(InboxItem.offload_id == offload.id, InboxItem.stream.startswith(f"{prefix}:"))
        .order_by(InboxItem.id.desc())
        .limit(1)
    )
    return newest or f"{prefix}:{digest('')}"


def digest(text: str) -> str:
    """A short, stable digest that keeps stream names inside their 80-character column."""
    return hashlib.sha256(text.encode()).hexdigest()[:24]
