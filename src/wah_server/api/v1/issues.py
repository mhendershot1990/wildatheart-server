"""Issue and offload action endpoints (dev-docs/04 Offloads, 03 Resolving issues)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import page_request, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.models import Resolution, Severity
from wah_server.schemas.common import Page
from wah_server.schemas.issues import IssueOut, ResolveIssue, RetryRequest
from wah_server.schemas.offloads import OffloadOut
from wah_server.services import issue_actions, offload_actions
from wah_server.services.common import PageRequest
from wah_server.services.issue_actions import IssueFilters

router = APIRouter(tags=["offloads"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Writer = Annotated[Principal, Depends(require("offloads.write"))]
Accepter = Annotated[Principal, Depends(require("issues.accept"))]
Ignorer = Annotated[Principal, Depends(require("issues.ignore"))]
Paging = Annotated[PageRequest, Depends(page_request)]


@router.get("/issues", response_model=Page[IssueOut])
def list_issues(
    _: Reader,
    page: Paging,
    project: str | None = None,
    offload: str | None = None,
    severity: Severity | None = None,
    open: bool = False,
) -> Page[IssueOut]:
    filters = IssueFilters(project, offload, severity, open)
    with transaction(write=False) as db:
        rows, next_cursor = issue_actions.list_issues(db, filters, page)
        items = [IssueOut.model_validate(i) for i in rows]
    return Page[IssueOut](items=items, next_cursor=next_cursor)


@router.post("/issues/{uuid}/acknowledge", response_model=IssueOut)
def acknowledge(uuid: str, principal: Writer) -> IssueOut:
    with transaction(write=True) as db:
        return IssueOut.model_validate(issue_actions.acknowledge(db, principal.actor, uuid))


@router.post("/issues/{uuid}/accept", response_model=IssueOut)
def accept(uuid: str, body: ResolveIssue, principal: Accepter) -> IssueOut:
    with transaction(write=True) as db:
        issue = issue_actions.resolve(db, principal.actor, uuid, Resolution.ACCEPTED, body.note)
        return IssueOut.model_validate(issue)


@router.post("/issues/{uuid}/ignore", response_model=IssueOut)
def ignore(uuid: str, body: ResolveIssue, principal: Ignorer) -> IssueOut:
    with transaction(write=True) as db:
        issue = issue_actions.resolve(db, principal.actor, uuid, Resolution.IGNORED, body.note)
        return IssueOut.model_validate(issue)


@router.post("/offloads/{uuid}/cancel", response_model=OffloadOut)
def cancel_offload(uuid: str, principal: Writer) -> OffloadOut:
    with transaction(write=True) as db:
        return OffloadOut.model_validate(offload_actions.cancel_offload(db, principal.actor, uuid))


@router.post("/offloads/{uuid}/retry", response_model=OffloadOut)
def retry_offload(uuid: str, body: RetryRequest, principal: Writer) -> OffloadOut:
    with transaction(write=True) as db:
        offload = offload_actions.retry_offload(db, principal.actor, uuid, body.destination_label)
        return OffloadOut.model_validate(offload)
