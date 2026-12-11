"""Published launcher/plugin builds: record, promote, retire, serve (dev-docs/07)."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server import API_VERSION
from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import SoftwarePackage, SoftwareRelease, SoftwareStatus
from wah_server.services import audit
from wah_server.services.common import get_by_uuid

AUDITED_FIELDS = ["package", "version", "sha256", "status", "min_server_api"]


@dataclass(frozen=True)
class Imported:
    """A build already downloaded and verified on the NAS, ready to record."""

    package: SoftwarePackage
    version: str
    artifact_name: str
    nas_relative_path: str
    sha256: str
    size_bytes: int
    min_server_api: str


def known_versions(db: Session) -> set[tuple[SoftwarePackage, str]]:
    """(package, version) pairs already recorded, so sync skips them."""
    return set(db.execute(select(SoftwareRelease.package, SoftwareRelease.version)).tuples())


def record(db: Session, actor: Actor, imported: list[Imported]) -> list[SoftwareRelease]:
    """Add synced builds as `available` (nothing installs until an admin promotes one)."""
    rows = [SoftwareRelease(**vars(item), synced_at=utcnow()) for item in imported]
    db.add_all(rows)
    db.flush()
    for row in rows:
        after = audit.snapshot(row, AUDITED_FIELDS)
        audit.record(db, actor, "software.sync", row, audit.Change(after=after))
    return rows


def list_releases(db: Session) -> list[SoftwareRelease]:
    """Every synced build, newest first."""
    return list(db.scalars(select(SoftwareRelease).order_by(SoftwareRelease.id.desc())))


def promoted(db: Session) -> list[SoftwareRelease]:
    """What workstations should be running, one per package."""
    stmt = select(SoftwareRelease).where(SoftwareRelease.status == SoftwareStatus.PROMOTED)
    return list(db.scalars(stmt.order_by(SoftwareRelease.package)))


def promote(db: Session, actor: Actor, uuid: str) -> SoftwareRelease:
    """Make a build the one workstations install; the previous one goes back to available."""
    release = get_by_uuid(db, SoftwareRelease, uuid)
    if release.status is SoftwareStatus.RETIRED:
        raise AppError(409, "release_retired", "A retired build can't be promoted.")
    if version_tuple(release.min_server_api) > version_tuple(API_VERSION):
        raise AppError(
            409,
            "incompatible_release",
            f"{release.package.value} {release.version} needs server API "
            f"{release.min_server_api}; this server is {API_VERSION}.",
        )
    current = db.scalar(
        select(SoftwareRelease).where(
            SoftwareRelease.package == release.package,
            SoftwareRelease.status == SoftwareStatus.PROMOTED,
        )
    )
    if current is not None and current.id != release.id:
        current.status = SoftwareStatus.AVAILABLE
        db.flush()  # free the one-promoted-per-package slot first
    _set_status(db, actor, release, SoftwareStatus.PROMOTED)
    release.promoted_by = actor.user_id
    release.promoted_at = utcnow()
    return release


def retire(db: Session, actor: Actor, uuid: str) -> SoftwareRelease:
    """Withdraw a build; if it was promoted, nothing is promoted for that package any more."""
    release = get_by_uuid(db, SoftwareRelease, uuid)
    _set_status(db, actor, release, SoftwareStatus.RETIRED)
    return release


def version_tuple(version: str) -> tuple[int, ...]:
    """`1.10.2` -> (1, 10, 2); non-numeric parts count as 0."""
    return tuple(int(part) if part.isdigit() else 0 for part in version.split("."))


def _set_status(
    db: Session, actor: Actor, release: SoftwareRelease, status: SoftwareStatus
) -> None:
    before = audit.snapshot(release, AUDITED_FIELDS)
    release.status = status
    db.flush()
    change = audit.diff(before, audit.snapshot(release, AUDITED_FIELDS))
    audit.record(db, actor, f"software.{status.value}", release, change)
