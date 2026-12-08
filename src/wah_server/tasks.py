"""Background work inside the server process (dev-docs/01 Process model)."""

import asyncio
import logging

from starlette.concurrency import run_in_threadpool

from wah_server.db.engine import transaction
from wah_server.services.watchdog import run_watchdog

log = logging.getLogger(__name__)


async def watchdog_loop(interval_s: int) -> None:
    """Run the offload watchdog every `interval_s` seconds until cancelled."""
    while True:
        await asyncio.sleep(interval_s)
        try:
            counts = await run_in_threadpool(_watchdog_pass)
        except Exception:  # keep the loop alive; the next pass retries
            log.exception("watchdog pass failed")
            continue
        if any(counts.values()):
            log.info("watchdog: %s", counts)


def _watchdog_pass() -> dict[str, int]:
    with transaction(write=True) as db:
        return run_watchdog(db)
