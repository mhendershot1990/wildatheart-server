"""Which paged-upload stream a transfer-log or metadata page belongs to (dev-docs/03 §5, §7).

A wah-copyd result file names itself only in its header, which travels on page 1. Every file
(one log per run of a job, one metadata file per probe) gets its own stream, keyed by a digest
of that header identity; a headerless page continues the stream its page 1 opened.
"""

import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import Offload, UploadPage


def stream_for(db: Session, offload: Offload, prefix: str, identity: str | None) -> str:
    """The stream for a page: its header's identity, else the newest stream under `prefix`."""
    if identity is not None:
        return f"{prefix}:{digest(identity)}"
    newest = db.scalar(
        select(UploadPage.stream)
        .where(UploadPage.offload_id == offload.id, UploadPage.stream.startswith(f"{prefix}:"))
        .order_by(UploadPage.id.desc())
        .limit(1)
    )
    return newest or f"{prefix}:{digest('')}"


def digest(text: str) -> str:
    """A short, stable digest that keeps stream names inside their 80-character column."""
    return hashlib.sha256(text.encode()).hexdigest()[:24]
