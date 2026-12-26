"""Matching wah-copyd's destinations to a copy job's destination rows (dev-docs/03 §4)."""

from typing import Any

from wah_server.models import CopyJob, DestinationState, OffloadDestination

STATES = {"completed": DestinationState.COMPLETED, "failed": DestinationState.FAILED}


def newest_tries(job: CopyJob) -> list[OffloadDestination]:
    """The newest try of each destination label."""
    latest: dict[str, OffloadDestination] = {}
    for destination in job.destinations:
        kept = latest.get(destination.label)
        if kept is None or destination.attempt > kept.attempt:
            latest[destination.label] = destination
    return list(latest.values())


def attach(job: CopyJob, copyd_id: str, reported: list[dict[str, Any]]) -> None:
    """Record wah-copyd's ids (and final states, if given) on the matching rows."""
    by_root = {_root(d.absolute_destination_path): d for d in newest_tries(job)}
    for item in reported:
        destination = by_root.get(_root(str(item.get("rootPath", ""))))
        if destination is None or destination.copyd_job_id not in {None, copyd_id}:
            continue
        destination.copyd_job_id = copyd_id
        destination.copyd_destination_id = str(item.get("id"))
        state = STATES.get(str(item.get("status")))
        if state is not None:
            destination.state = state


def for_run(job: CopyJob, copyd_id: str) -> dict[str, OffloadDestination]:
    """The rows this wah-copyd job writes to, by its destination id."""
    return {
        d.copyd_destination_id: d
        for d in newest_tries(job)
        if d.copyd_job_id == copyd_id and d.copyd_destination_id is not None
    }


def try_number(job: CopyJob) -> int:
    """The newest try across the job's destinations (1 before any retry)."""
    return max((d.attempt for d in job.destinations), default=1)


def _root(path: str) -> str:
    return path.rstrip("/")
