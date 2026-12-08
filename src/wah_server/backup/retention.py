"""Which backups to keep (dev-docs/06 Retention). Pure functions, easy to test."""

from collections.abc import Callable
from datetime import datetime, timedelta

from wah_server.backup.manifest import BackupRecord

HOURLY = 48
DAILY = 30
WEEKLY = 12
MONTHLY = 12
PRE_MIGRATION_DAYS = 90
ALWAYS_KEEP_NEWEST = 3


def _first_per_bucket(
    records: list[BackupRecord], bucket: Callable[[datetime], object], limit: int
) -> set[str]:
    """The oldest backup in each of the newest `limit` buckets (days, weeks, months)."""
    firsts: dict[object, BackupRecord] = {}
    for record in sorted(records, key=lambda r: r.created):
        firsts.setdefault(bucket(record.created), record)
    newest_buckets = sorted(firsts, key=lambda b: firsts[b].created, reverse=True)[:limit]
    return {firsts[b].file for b in newest_buckets}


def files_to_keep(records: list[BackupRecord], now: datetime) -> set[str]:
    newest = sorted(records, key=lambda r: r.created, reverse=True)
    keep = {r.file for r in newest[:ALWAYS_KEEP_NEWEST]}
    keep |= {r.file for r in newest[:HOURLY]}
    keep |= _first_per_bucket(records, lambda t: t.date(), DAILY)
    keep |= _first_per_bucket(records, lambda t: t.isocalendar()[:2], WEEKLY)
    keep |= _first_per_bucket(records, lambda t: (t.year, t.month), MONTHLY)
    keep |= {r.file for r in records if r.kind == "manual"}
    cutoff = now - timedelta(days=PRE_MIGRATION_DAYS)
    keep |= {r.file for r in records if r.kind == "pre_migration" and r.created >= cutoff}
    return keep
