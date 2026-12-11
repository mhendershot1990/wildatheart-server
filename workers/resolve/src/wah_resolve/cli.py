"""wah-resolve-run JOB.json [--dry-run]: run one Resolve job against the local Resolve."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from wah_resolve.plan import plan_job
from wah_resolve.runner import run_job
from wah_resolve.session import ResolveSession, ResolveUnavailableError
from wah_resolve.spec import Job, SpecError, parse_job
from wah_resolve.timecode import TimecodeError


def load_job(path: Path) -> Job:
    try:
        return parse_job(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError) as exc:
        raise SpecError(f"can't read {path}: {exc}") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wah-resolve-run", description=__doc__)
    parser.add_argument("job", type=Path, help="job spec JSON (see job.example.json)")
    parser.add_argument("--dry-run", action="store_true", help="print the plan; don't call Resolve")
    args = parser.parse_args(argv)
    try:
        job = load_job(args.job)
        if args.dry_run:
            print("\n".join(plan_job(job)))
            return 0
        result = run_job(ResolveSession.connect(), job)
    except (SpecError, TimecodeError, ResolveUnavailableError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result.to_json(), indent=2))
    return 0 if result.status == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
