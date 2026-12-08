"""wah-copyd transfer events and transfer-log pages (dev-docs/04 Transfer events)."""

import datetime as dt
from typing import Any, Literal

from pydantic import BaseModel, Field

from wah_server.schemas.offloads import PAGE_LINES
from wah_server.schemas.users import Strict

EventType = Literal[
    "job.accepted", "job.state", "job.completed", "file.failed", "volume.removed", "metadata.ready"
]


class TransferEventIn(BaseModel):
    """One spool file, as wah-copyd wrote it (unknown extra keys are ignored)."""

    spool_id: str = Field(min_length=1, max_length=64)
    type: EventType
    occurred_at: dt.datetime
    source: str | None = Field(default=None, max_length=64)
    payload: dict[str, Any]


IngestResult = Literal["processed", "duplicate", "stored_unmatched"]
LogPageResult = Literal["stored", "duplicate", "reconciled"]


class TransferEventResult(BaseModel):
    result: IngestResult


class TransferLogPage(Strict):
    job_id: str = Field(min_length=1, max_length=64)
    page: int = Field(ge=1)
    lines: list[dict[str, Any]] = Field(max_length=PAGE_LINES + 2)  # + header/summary


class TransferLogResult(BaseModel):
    result: LogPageResult
