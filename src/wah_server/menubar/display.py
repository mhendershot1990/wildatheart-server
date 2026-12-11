"""The text of the menu's info lines. Pure: no rumps, no network."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from wah_server.menubar.client import Poll
from wah_server.menubar.status import Status


@dataclass(frozen=True)
class MenuText:
    headline: str
    server: str
    uptime: str
    backup: str
    counts: str
    software: str


def age(delta: timedelta) -> str:
    """Rough, human: "<1 min", "12 min", "3 h 5 min", "4 d 2 h"."""
    minutes = max(int(delta.total_seconds() // 60), 0)
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f"{days} d {hours} h"
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min" if minutes else "<1 min"


def _backup_line(poll: Poll, status: Status, now: datetime) -> str:
    if poll.health is None:
        return "Last backup: unknown"
    last = poll.health.last_backup_at
    when = f"{age(now - last)} ago" if last else "never"
    if status.backup_failed:
        return f"Last good backup: {when} (latest attempt failed)"
    return f"Last backup: {when}"


def _counts_line(poll: Poll) -> str:
    summary = poll.summary
    if summary is None:
        return poll.problem or "Counts unavailable"
    return (
        f"Users {summary.active_users} · API keys {summary.active_api_keys}"
        f" · Workstations {summary.workstations}"
    )


def _uptime_line(poll: Poll, now: datetime) -> str:
    started = poll.summary.started_at if poll.summary else None
    return f"Up for {age(now - started)}" if started else "Uptime unknown"


def _software_line(poll: Poll) -> str:
    if poll.software is None:
        return "Software: unknown"
    if not poll.software:
        return "Software: nothing promoted"
    names = {"launcher": "launcher", "resolve_plugin": "plugin"}
    builds = [f"{names.get(p, p)} {v}" for p, v in sorted(poll.software.items())]
    return "Software: " + " · ".join(builds)


def menu_text(poll: Poll, status: Status, now: datetime) -> MenuText:
    """Everything the menu shows besides the actions."""
    health = poll.health
    server = (
        f"wah-server {health.version} · schema {health.schema_revision or '?'}"
        if health
        else "wah-server: no answer"
    )
    return MenuText(
        headline="; ".join(status.problems) or "All good",
        server=server,
        uptime=_uptime_line(poll, now),
        backup=_backup_line(poll, status, now),
        counts=_counts_line(poll),
        software=_software_line(poll),
    )
