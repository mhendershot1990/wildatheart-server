"""The headless worker's job loop: claim → run → report → complete, forever.

Claims only what this machine may run (the server picks: jobs targeted at this workstation,
or any render node), and no Blackmagic Cloud project's job unless `cloud_ready`.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from wah_resolve.heartbeat import Heartbeat, JobStoppedError, is_stop
from wah_resolve.jobrun import Run, reporter_for, run_dry, run_in_resolve
from wah_resolve.presets import PresetCache
from wah_resolve.runner import STOPPING_ERRORS
from wah_resolve.server import Json, Server, ServerError
from wah_resolve.session import ResolveSession, ResolveUnavailableError

log = logging.getLogger(__name__)
DRY_RUN_VERSION = "dry-run"
DEFAULT_CACHE = Path.home() / ".wah" / "resolve-worker" / "presets"


@dataclass(frozen=True)
class WorkerConfig:
    cloud_ready: bool = False  # this Resolve is signed in to Blackmagic Cloud
    dry_run: bool = False
    poll_seconds: float = 10.0  # the server's advice when there's nothing to do
    heartbeat_seconds: float = 60.0
    preset_cache: PresetCache | None = None


@dataclass(frozen=True)
class Worker:
    server: Server
    connect: Callable[[], ResolveSession]
    config: WorkerConfig
    sleep: Callable[[float], None] = time.sleep


def run_forever(worker: Worker, max_jobs: int | None = None) -> int:
    """Claim and run jobs until `max_jobs` ran (None: forever); returns how many ran."""
    ran = 0
    while max_jobs is None or ran < max_jobs:
        if work_once(worker):
            ran += 1
        else:
            worker.sleep(worker.config.poll_seconds)
    return ran


def work_once(worker: Worker) -> bool:
    """Claim one job and run it; False when there was nothing to claim (or no Resolve)."""
    try:
        session = None if worker.config.dry_run else worker.connect()
        version = DRY_RUN_VERSION if session is None else session.app.GetVersionString()
        detail = worker.server.claim(claim_body(worker.config, version))
    except ResolveUnavailableError as error:
        log.warning("Resolve isn't reachable, not claiming: %s", error)
        return False
    except ServerError as error:
        log.warning("claim failed: %s", error)
        return False
    if detail is None:
        return False
    run_claimed(worker, session, detail)
    return True


def claim_body(config: WorkerConfig, resolve_version: str) -> Json:
    return {
        "worker_kind": "headless",
        "cloud_ready": config.cloud_ready,
        "resolve_version": resolve_version[:64] or "unknown",
    }


def run_claimed(worker: Worker, session: ResolveSession | None, detail: Json) -> None:
    """Run a claimed job to the end and complete it; stop quietly if it was canceled."""
    uuid = detail["uuid"]
    name = detail["workflow_label"] or "steps picked by hand"
    log.info("claimed job %s (%s, day %s)", uuid, name, detail["day_number"])
    with Heartbeat(worker.server, uuid, worker.config.heartbeat_seconds) as beat:
        run = Run(worker.server, detail, beat, reporter_for(worker.server, detail))
        try:
            error = _run(worker, run, session)
            worker.server.complete(uuid, {"error": error[:2000] if error else None})
        except JobStoppedError as stopped:
            _stop_rendering(session)
            log.info("job %s stopped: %s", uuid, stopped)
            return
        except ServerError as error:
            _stop_rendering(session)
            _server_trouble(worker.server, uuid, error)
            return
    log.info("job %s finished%s", uuid, f": {error}" if error else "")


def _run(worker: Worker, run: Run, session: ResolveSession | None) -> str | None:
    try:
        if session is None:
            return run_dry(run)
        cache = worker.config.preset_cache or PresetCache(DEFAULT_CACHE)
        return run_in_resolve(run, _cancellable(session, run.beat), cache)
    except STOPPING_ERRORS as exc:
        return str(exc)


def _cancellable(session: ResolveSession, beat: Heartbeat) -> ResolveSession:
    """Render polling sleeps through this, so a cancel stops a long render too."""

    def sleep(seconds: float) -> None:
        beat.check()
        session.sleep(seconds)

    return ResolveSession(session.app, sleep=sleep)


def _stop_rendering(session: ResolveSession | None) -> None:
    project = None if session is None else session.project_manager.GetCurrentProject()
    if project is not None and project.IsRenderingInProgress():
        project.StopRendering()


def _server_trouble(server: Server, uuid: str, error: ServerError) -> None:
    """Canceled: just stop. Anything else: try to fail the job; if the server can't be
    reached, its lease runs out and the sweeper requeues it."""
    if is_stop(error):
        log.info("job %s stopped: %s", uuid, error.code)
        return
    log.error("job %s: server refused a report: %s", uuid, error)
    try:
        server.complete(uuid, {"error": f"worker report refused: {error}"[:2000]})
    except ServerError as again:
        log.error("job %s: couldn't fail it either (%s); the lease will requeue it", uuid, again)
