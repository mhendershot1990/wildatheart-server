"""Traffic-light status and which notifications to show. Pure: no rumps, no network."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from wah_server.menubar.client import Poll

MAX_BACKUP_AGE = timedelta(hours=2)  # same threshold as `wah-server selfcheck`


class Level(StrEnum):
    GREEN = "green"
    YELLOW = "yellow"
    RED = "red"


ICONS = {Level.GREEN: "🟢", Level.YELLOW: "🟡", Level.RED: "🔴"}


@dataclass(frozen=True)
class Status:
    level: Level
    problems: tuple[str, ...] = ()
    backup_stale: bool = False
    backup_failed: bool = False
    backup_error: str | None = None

    @property
    def server_ok(self) -> bool:
        return self.level != Level.RED


@dataclass(frozen=True)
class Notification:
    title: str
    message: str


def _unreachable(previous: Status | None, problem: str | None) -> Status:
    """Backup flags are unknown while the server is down; keep the last known ones."""
    known = previous or Status(Level.GREEN)
    return Status(
        Level.RED,
        (problem or "Server unreachable",),
        backup_stale=known.backup_stale,
        backup_failed=known.backup_failed,
        backup_error=known.backup_error,
    )


def _backup_stale(last_backup_at: datetime | None, now: datetime) -> bool:
    return last_backup_at is None or now - last_backup_at > MAX_BACKUP_AGE


def compute_status(poll: Poll, now: datetime, previous: Status | None = None) -> Status:
    """Red: server unreachable or DB check failing. Yellow: last backup failed or over 2 h old."""
    health = poll.health
    if health is None:
        return _unreachable(previous, poll.problem)
    stale = _backup_stale(health.last_backup_at, now)
    failed = health.last_backup_ok is False
    problems = [] if health.db_ok else ["Database check failing"]
    if failed:
        problems.append("Last backup failed")
    if stale:
        problems.append("No successful backup in the last 2 h")
    level = Level.RED if not health.db_ok else Level.YELLOW if problems else Level.GREEN
    error = poll.summary.last_backup_error if poll.summary else None
    return Status(level, tuple(problems), stale, failed, error)


def notifications(previous: Status | None, current: Status) -> list[Notification]:
    """Notify on transitions only. Before the first poll everything counts as healthy."""
    before = previous or Status(Level.GREEN)
    found: list[Notification] = []
    if before.server_ok and not current.server_ok:
        found.append(Notification("WAH server down", "; ".join(current.problems)))
    if not before.server_ok and current.server_ok:
        found.append(Notification("WAH server back up", "The server is responding again."))
    if current.backup_failed and not before.backup_failed:
        found.append(Notification("WAH backup failed", current.backup_error or "See backup.log."))
    if current.backup_stale and not before.backup_stale:
        message = "No successful backup in the last 2 hours."
        found.append(Notification("WAH backups are stale", message))
    return found
