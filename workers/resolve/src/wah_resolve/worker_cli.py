"""wah-resolve-worker: claim Resolve jobs from the wah-server and run them in local Resolve.

Configuration comes from the environment (the API key never goes on the command line):
  WAH_SERVER_URL    e.g. http://127.0.0.1:8000
  WAH_API_KEY       an API key with scopes resolve:work and projects:read
  WAH_WORKSTATION   this machine's workstation uuid (a render node)
  WAH_CLOUD_READY   1 when this Resolve is signed in to Blackmagic Cloud (else cloud jobs
                    are left for another worker)
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from wah_resolve.presets import PresetCache
from wah_resolve.server import HttpServer
from wah_resolve.session import ResolveSession
from wah_resolve.worker import DEFAULT_CACHE, Worker, WorkerConfig, run_forever

REQUIRED = ("WAH_SERVER_URL", "WAH_API_KEY", "WAH_WORKSTATION")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="wah-resolve-worker",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="claim and plan jobs; never call Resolve"
    )
    parser.add_argument("--max-jobs", type=int, help="exit after running this many jobs")
    parser.add_argument("--poll-seconds", type=float, default=10.0)
    parser.add_argument("--heartbeat-seconds", type=float, default=60.0)
    parser.add_argument("--preset-cache", type=Path, default=DEFAULT_CACHE)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    missing = [name for name in REQUIRED if not os.environ.get(name)]
    if missing:
        print(f"error: set {', '.join(missing)}", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    server = HttpServer(
        os.environ["WAH_SERVER_URL"], os.environ["WAH_API_KEY"], os.environ["WAH_WORKSTATION"]
    )
    config = WorkerConfig(
        cloud_ready=os.environ.get("WAH_CLOUD_READY", "") in {"1", "true", "yes"},
        dry_run=args.dry_run,
        poll_seconds=args.poll_seconds,
        heartbeat_seconds=args.heartbeat_seconds,
        preset_cache=PresetCache(args.preset_cache),
    )
    try:
        run_forever(Worker(server, ResolveSession.connect, config), args.max_jobs)
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
