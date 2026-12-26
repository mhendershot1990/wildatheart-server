"""Where a Resolve job runs: one workstation, someone's open Resolve, or any render node."""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from wah_server.auth import permissions
from wah_server.auth.principal import Principal
from wah_server.errors import AppError
from wah_server.models import JobTarget, User, Workstation
from wah_server.schemas.resolve_jobs import TargetIn
from wah_server.services.common import get_by_uuid


@dataclass(frozen=True)
class Target:
    kind: JobTarget
    workstation: Workstation | None = None
    user: User | None = None


def pick_target(db: Session, principal: Principal, wanted: TargetIn) -> Target:
    """The target asked for, if the caller may send to it."""
    if wanted.kind is JobTarget.ANY_RENDER_NODE:
        return Target(wanted.kind)
    if wanted.kind is JobTarget.SESSION:
        user_uuid = wanted.user or principal.user_uuid
        if user_uuid is None:
            raise AppError(422, "user_required", "A `session` job needs a user.")
        if user_uuid != principal.user_uuid:
            permissions.check(principal, "resolve_jobs.send_others")
        user = get_by_uuid(db, User, user_uuid)
        if not user.is_active:
            raise AppError(422, "user_inactive", f"{user.username} is deactivated.")
        return Target(wanted.kind, user=user)
    station = _workstation(db, principal, wanted.workstation)
    if not station.is_render_node:
        raise AppError(
            422,
            "not_a_render_node",
            f"{station.display_name} doesn't run headless Resolve jobs (render node).",
            {"workstation": station.uuid},
        )
    return Target(wanted.kind, workstation=station)


def _workstation(db: Session, principal: Principal, uuid: str | None) -> Workstation:
    if uuid is not None:
        return get_by_uuid(db, Workstation, uuid)
    if principal.actor.workstation_id is None:
        raise AppError(422, "workstation_required", "Name a workstation or send X-WAH-Workstation.")
    return db.get_one(Workstation, principal.actor.workstation_id)
