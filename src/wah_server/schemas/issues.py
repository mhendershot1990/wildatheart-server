"""Offload issues and actions on offloads (dev-docs/04 Offloads)."""

import datetime as dt
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from wah_server.models.enums import IssueKind, Resolution, Severity
from wah_server.schemas.users import Strict


class IssueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    kind: IssueKind
    severity: Severity
    message: str
    details_json: dict[str, Any] | None
    detected_at: dt.datetime
    acknowledged_at: dt.datetime | None
    resolved_at: dt.datetime | None
    resolution: Resolution | None
    resolution_note: str | None


class ResolveIssue(Strict):
    note: str = Field(min_length=1, max_length=2000)


class RetryRequest(Strict):
    destination_label: str | None = Field(default=None, max_length=100)


class TransferEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    spool_id: str
    event_type: str
    occurred_at: dt.datetime
    received_at: dt.datetime
    copyd_job_id: str | None
    processed_at: dt.datetime | None
    process_error: str | None
    payload_json: dict[str, Any]
