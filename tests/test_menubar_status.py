"""Menu bar status, notification transitions and menu text (no rumps, no network)."""

from datetime import UTC, datetime, timedelta

from wah_server.menubar.client import Health, Poll, Summary
from wah_server.menubar.display import age, menu_text
from wah_server.menubar.status import Level, Status, compute_status, notifications

NOW = datetime(2026, 12, 7, 15, 0, tzinfo=UTC)


def _health(*, db_ok: bool = True, backup_minutes_ago: int | None = 30, ok: bool = True) -> Health:
    last = NOW - timedelta(minutes=backup_minutes_ago) if backup_minutes_ago is not None else None
    return Health("0.1.0", "b21d88aa", db_ok, last, ok if last else None)


def _summary(error: str | None = None) -> Summary:
    return Summary(NOW - timedelta(hours=26), error, 3, 2, 4)


def _status(poll: Poll, previous: Status | None = None) -> Status:
    return compute_status(poll, NOW, previous)


def _titles(previous: Status | None, current: Status) -> list[str]:
    return [n.title for n in notifications(previous, current)]


def test_healthy_server_is_green() -> None:
    status = _status(Poll(_health(), _summary()))
    assert status == Status(Level.GREEN)


def test_unreachable_server_is_red() -> None:
    status = _status(Poll(None, problem="Server unreachable: timed out"))
    assert status.level == Level.RED
    assert status.problems == ("Server unreachable: timed out",)


def test_failing_database_is_red() -> None:
    assert _status(Poll(_health(db_ok=False))).level == Level.RED


def test_old_backup_is_yellow() -> None:
    assert _status(Poll(_health(backup_minutes_ago=121))).level == Level.YELLOW
    assert _status(Poll(_health(backup_minutes_ago=119))).level == Level.GREEN


def test_no_backup_yet_is_yellow() -> None:
    status = _status(Poll(_health(backup_minutes_ago=None)))
    assert status.level == Level.YELLOW and status.backup_stale


def test_failed_backup_is_yellow_and_carries_the_error() -> None:
    status = _status(Poll(_health(ok=False), _summary("NAS unreachable")))
    assert status.level == Level.YELLOW
    assert status.backup_failed and status.backup_error == "NAS unreachable"


def test_unreachable_keeps_last_known_backup_flags() -> None:
    stale = _status(Poll(_health(backup_minutes_ago=500)))
    down = _status(Poll(None), previous=stale)
    assert down.level == Level.RED and down.backup_stale


def test_first_poll_notifies_only_about_problems() -> None:
    assert _titles(None, _status(Poll(_health()))) == []
    assert _titles(None, _status(Poll(None))) == ["WAH server down"]


def test_server_down_then_up_notifies_once_each() -> None:
    up = _status(Poll(_health()))
    down = _status(Poll(None), up)
    assert _titles(up, down) == ["WAH server down"]
    assert _titles(down, _status(Poll(None), down)) == []
    assert _titles(down, _status(Poll(_health()), down)) == ["WAH server back up"]


def test_backup_stale_and_failed_notify_on_transition_only() -> None:
    good = _status(Poll(_health()))
    stale = _status(Poll(_health(backup_minutes_ago=200)), good)
    assert _titles(good, stale) == ["WAH backups are stale"]
    assert _titles(stale, stale) == []
    failed = _status(Poll(_health(ok=False), _summary("disk full")), good)
    notes = notifications(good, failed)
    assert [(n.title, n.message) for n in notes] == [("WAH backup failed", "disk full")]


def test_server_coming_back_with_known_stale_backup_does_not_renotify() -> None:
    stale = _status(Poll(_health(backup_minutes_ago=200)))
    down = _status(Poll(None), stale)
    back = _status(Poll(_health(backup_minutes_ago=215)), down)
    assert _titles(down, back) == ["WAH server back up"]


def test_menu_text_for_a_healthy_server() -> None:
    poll = Poll(_health(), _summary())
    text = menu_text(poll, _status(poll), NOW)
    assert text.headline == "All good"
    assert text.server == "wah-server 0.1.0 · schema b21d88aa"
    assert text.uptime == "Up for 1 d 2 h"
    assert text.backup == "Last backup: 30 min ago"
    assert text.counts == "Users 3 · API keys 2 · Workstations 4"


def test_menu_text_when_down_or_without_key() -> None:
    down = Poll(None, problem="Server unreachable: refused")
    text = menu_text(down, _status(down), NOW)
    assert (text.server, text.backup) == ("wah-server: no answer", "Last backup: unknown")
    no_key = Poll(_health(ok=False), problem="No API key")
    text = menu_text(no_key, _status(no_key), NOW)
    assert text.counts == "No API key" and text.uptime == "Uptime unknown"
    assert text.backup == "Last good backup: 30 min ago (latest attempt failed)"


def test_age() -> None:
    assert age(timedelta(seconds=20)) == "<1 min"
    assert age(timedelta(minutes=12)) == "12 min"
    assert age(timedelta(hours=3, minutes=5)) == "3 h 5 min"


def test_menu_text_software_line() -> None:
    builds = Poll(_health(), _summary(), software={"resolve_plugin": "0.3.1", "launcher": "0.6.0"})
    assert menu_text(builds, _status(builds), NOW).software == (
        "Software: launcher 0.6.0 · plugin 0.3.1"
    )
    none = Poll(_health(), _summary(), software={})
    assert menu_text(none, _status(none), NOW).software == "Software: nothing promoted"
    unknown = Poll(_health(), _summary())
    assert menu_text(unknown, _status(unknown), NOW).software == "Software: unknown"
