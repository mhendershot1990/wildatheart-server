"""Render outputs: where the server says to write them, and what to report once rendered.

Before a render step the worker loads the preset (its format gives the file extension), then
asks POST /resolve-jobs/{job}/outputs for each clip's (or the day's) path. The server reserves
each as a project asset with its source clips; reporting it written registers it, and a
`link_as_proxy` step makes it the clip's proxy.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from wah_resolve.render_queue import load_preset, written_file
from wah_resolve.results import JobState, StepResult
from wah_resolve.server import Json, Server
from wah_resolve.session import ResolveSession
from wah_resolve.spec import Job, RenderOutputs, RenderPreset
from wah_resolve.steps.render import DAY, parse_options

DEFAULT_EXT = "mov"


@dataclass(frozen=True)
class Reserved:
    """One render step's outputs: the job with their paths, and each one's asset uuid."""

    job: Job
    assets: dict[str, str]  # item uuid (or DAY) -> asset uuid


def render_extension(session: ResolveSession, preset: RenderPreset) -> str:
    """Load the preset (importing its file if needed) and read the file extension it makes."""
    project = session.project()
    load_preset(session, project, preset)
    found = (project.GetCurrentRenderFormatAndCodec() or {}).get("format") or DEFAULT_EXT
    # Format ids like "mxf_op1a" share the "mxf" extension.
    return str(found).split("_")[0].lower()


def reserve(
    server: Server, session: ResolveSession, job: Job, step: tuple[int, Json], state: JobState
) -> Reserved:
    """Ask the server where each render of step `index` goes; returns the job carrying them."""
    index, options = step
    opts = parse_options(options)
    key = opts.preset
    preset = job.render_presets[key]
    ext = render_extension(session, preset)
    if opts.output == "timeline":
        paths = {DAY: _request(server, job.id, {"step": index, "ext": ext})}
    else:
        wanted = [c.id for c in job.clips if c.id in state.media and opts.takes(c.id)]
        paths = {
            cid: _request(server, job.id, {"step": index, "item": cid, "ext": ext})
            for cid in wanted
        }
    outputs = RenderOutputs(
        clips={cid: out["absolute_path"] for cid, out in paths.items() if cid != DAY},
        timeline=paths[DAY]["absolute_path"] if DAY in paths else None,
    )
    # The preset is loaded (and imported if it was stale) now; don't import it again.
    presets = {**job.render_presets, key: dataclasses.replace(preset, force_import=False)}
    changed = dataclasses.replace(
        job, outputs={**job.outputs, key: outputs}, render_presets=presets
    )
    return Reserved(changed, {cid: out["asset_uuid"] for cid, out in paths.items()})


def _request(server: Server, job_id: str, body: Json) -> Json:
    out = server.request_output(job_id, body)
    Path(out["absolute_path"]).parent.mkdir(parents=True, exist_ok=True)
    return out


def output_done(
    reserved: Reserved, result: StepResult, index: int, link: bool
) -> dict[str, list[Json]]:
    """What to report per item uuid (DAY: the step itself): written or failed, and linked."""
    rows = {row.id: row for row in result.items}
    done: dict[str, list[Json]] = {}
    for item_id, asset in reserved.assets.items():
        row = rows.get(item_id)
        written = written_file(row.output) if row is not None and row.output else None
        report: dict[str, Any] = {"asset": asset, "step": index, "failed": written is None}
        if written is not None:
            report["size_bytes"] = written.stat().st_size
            report["linked_in_resolve"] = link and row is not None and row.status == "ok"
        done[item_id] = [report]
    return done
