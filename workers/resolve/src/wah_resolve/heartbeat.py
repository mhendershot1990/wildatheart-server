"""Heartbeat a running job from a side thread; a canceled job stops at the next check.

The server answers a heartbeat for a canceled job with 409 `job_canceled` (and a job the
sweeper took back with 409 `job_not_active` or 403 `not_your_job`). Any of those means: stop.
"""

from __future__ import annotations

import logging
import threading
from types import TracebackType

from wah_resolve.server import Server, ServerError

log = logging.getLogger(__name__)
STOP_CODES = {"job_canceled", "job_not_active", "not_your_job"}


class JobStoppedError(RuntimeError):
    """The server canceled the job, or took it away from this worker."""


def is_stop(error: ServerError) -> bool:
    return error.code in STOP_CODES


class Heartbeat:
    """`with Heartbeat(server, job, 60) as beat:` heartbeats until the block ends."""

    def __init__(self, server: Server, job: str, interval: float) -> None:
        self.server, self.job, self.interval = server, job, interval
        self.stop_reason: str | None = None
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._run, name=f"heartbeat-{job}", daemon=True)

    def __enter__(self) -> Heartbeat:
        self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._done.set()
        self._thread.join(timeout=self.interval + 5)

    def check(self) -> None:
        """Raise JobStoppedError once a heartbeat was refused."""
        if self.stop_reason is not None:
            raise JobStoppedError(self.stop_reason)

    def stopped(self, error: ServerError) -> None:
        """A report was refused the same way: stop too."""
        self.stop_reason = self.stop_reason or error.code

    def _run(self) -> None:
        while not self._done.wait(self.interval):
            try:
                self.server.heartbeat(self.job)
            except ServerError as error:
                if is_stop(error):
                    self.stopped(error)
                    return
                log.warning("heartbeat for %s failed: %s", self.job, error)
