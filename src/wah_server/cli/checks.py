"""`wah-server selfcheck`: is this installation healthy? (dev-docs/07 First-run verification)"""

import argparse
import stat
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select, text

from wah_server.backup.state import read_state
from wah_server.config import Settings, get_settings
from wah_server.db.engine import transaction
from wah_server.db.migrate import current_revision, head_revision
from wah_server.models import ADMIN_ROLE, User

Result = tuple[str, str]  # (PASS | WARN | FAIL, detail)
MAX_BACKUP_AGE = timedelta(hours=2)


def check_pragmas(_: Settings) -> Result:
    with transaction(write=False) as db:
        journal = db.execute(text("PRAGMA journal_mode")).scalar()
        foreign_keys = db.execute(text("PRAGMA foreign_keys")).scalar()
        quick = db.execute(text("PRAGMA quick_check")).scalar()
    ok = journal == "wal" and foreign_keys == 1 and quick == "ok"
    return (
        "PASS" if ok else "FAIL",
        f"journal={journal} foreign_keys={foreign_keys} quick_check={quick}",
    )


def check_schema(_: Settings) -> Result:
    current, head = current_revision(), head_revision()
    return ("PASS" if current == head else "FAIL", f"current={current} head={head}")


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def check_permissions(settings: Settings) -> Result:
    db_mode, dir_mode = _mode(settings.db_path), _mode(settings.data_dir)
    ok = db_mode == 0o600 and dir_mode == 0o700
    level = "PASS" if ok else ("FAIL" if settings.env == "production" else "WARN")
    return (level, f"db={db_mode:o} (want 600) data dir={dir_mode:o} (want 700)")


def check_backup(settings: Settings) -> Result:
    state = read_state(settings.backup_state_path)
    if not state.last_success_at:
        return ("FAIL" if settings.env == "production" else "WARN", "no successful backup yet")
    age = datetime.now(UTC) - datetime.fromisoformat(state.last_success_at)
    fresh = age <= MAX_BACKUP_AGE and state.last_ok
    return (
        "PASS" if fresh else "FAIL",
        f"last success {state.last_success_at}, ok={state.last_ok}",
    )


def check_admins(_: Settings) -> Result:
    with transaction(write=False) as db:
        count = (
            db.scalar(
                select(func.count())
                .select_from(User)
                .where(User.role == ADMIN_ROLE, User.is_active)
            )
            or 0
        )
    level = "PASS" if count >= 2 else ("WARN" if count == 1 else "FAIL")
    return (level, f"{count} active admin(s) (2+ recommended)")


CHECKS: dict[str, Callable[[Settings], Result]] = {
    "database": check_pragmas,
    "schema": check_schema,
    "permissions": check_permissions,
    "backup": check_backup,
    "admins": check_admins,
}


def selfcheck(_: argparse.Namespace) -> int:
    settings = get_settings()
    failed = False
    for name, check in CHECKS.items():
        try:
            level, detail = check(settings)
        except Exception as exc:  # a broken check is a failed check
            level, detail = "FAIL", f"{type(exc).__name__}: {exc}"
        failed |= level == "FAIL"
        print(f"{level:<5} {name:<12} {detail}")
    return 1 if failed else 0
