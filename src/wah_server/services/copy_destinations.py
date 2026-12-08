"""Matching wah-copyd's destinations to an offload's destination rows (dev-docs/03 §4)."""

from typing import Any

from wah_server.models import DestinationState, Offload, OffloadDestination

STATES = {"completed": DestinationState.COMPLETED, "failed": DestinationState.FAILED}


def current_attempt(offload: Offload) -> list[OffloadDestination]:
    """The newest attempt of each destination label."""
    latest: dict[str, OffloadDestination] = {}
    for destination in offload.destinations:
        kept = latest.get(destination.label)
        if kept is None or destination.attempt > kept.attempt:
            latest[destination.label] = destination
    return list(latest.values())


def attach(offload: Offload, job_id: str, reported: list[dict[str, Any]]) -> None:
    """Record wah-copyd's ids (and final states, if given) on the matching attempt rows."""
    by_root = {_root(d.absolute_destination_path): d for d in current_attempt(offload)}
    for item in reported:
        destination = by_root.get(_root(str(item.get("rootPath", ""))))
        if destination is None or destination.copy_job_id not in {None, job_id}:
            continue
        destination.copy_job_id = job_id
        destination.copy_destination_id = str(item.get("id"))
        state = STATES.get(str(item.get("status")))
        if state is not None:
            destination.state = state


def for_job(offload: Offload, job_id: str) -> dict[str, OffloadDestination]:
    """This job's current-attempt rows, by wah-copyd destination id."""
    return {
        d.copy_destination_id: d
        for d in current_attempt(offload)
        if d.copy_job_id == job_id and d.copy_destination_id is not None
    }


def attempt_number(offload: Offload) -> int:
    """The newest attempt across the offload's destinations (1 before any retry)."""
    return max((d.attempt for d in offload.destinations), default=1)


def _root(path: str) -> str:
    return path.rstrip("/")
