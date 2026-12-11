"""Render presets, render jobs and waiting for them; plus finding what Resolve wrote."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from wah_resolve.api import Project
from wah_resolve.results import StepError
from wah_resolve.session import ResolveSession
from wah_resolve.spec import RenderPreset

SINGLE_CLIP = 1  # SetCurrentRenderMode: 0 individual clips, 1 single clip
COMPLETE = "Complete"


@dataclass(frozen=True)
class RenderRange:
    """Timeline frames to render; None renders the whole timeline."""

    mark_in: int | None = None
    mark_out: int | None = None


def load_preset(session: ResolveSession, project: Project, preset: RenderPreset) -> bool:
    """Make `preset` current; import its file first if forced or if Resolve lacks it.

    Returns whether the preset file was imported.
    """
    imported = False
    if preset.force_import and preset.preset_file:
        imported = _import(session, preset.preset_file)
    if project.LoadRenderPreset(preset.resolve_preset_name):
        return imported
    if not preset.preset_file or imported:
        raise StepError(f"render preset {preset.resolve_preset_name!r} not found in Resolve")
    _import(session, preset.preset_file)
    if not project.LoadRenderPreset(preset.resolve_preset_name):
        raise StepError(
            f"imported {preset.preset_file} but no preset is named {preset.resolve_preset_name!r}"
        )
    return True


def _import(session: ResolveSession, path: str) -> bool:
    if not session.app.ImportRenderPreset(path):
        raise StepError(f"Resolve couldn't import render preset {path}")
    return True


def add_job(project: Project, output_path: str, frames: RenderRange) -> str:
    """Queue a single-file render of the current timeline to `output_path` (its extension is
    the preset's; the directory and file stem are what we control)."""
    target = Path(output_path)
    settings: dict[str, object] = {"TargetDir": str(target.parent), "CustomName": target.stem}
    if frames.mark_in is None:
        settings["SelectAllFrames"] = True
    else:
        settings |= {"SelectAllFrames": False, "MarkIn": frames.mark_in, "MarkOut": frames.mark_out}
    project.SetCurrentRenderMode(SINGLE_CLIP)
    if not project.SetRenderSettings(settings):
        raise StepError(f"Resolve rejected render settings for {output_path}")
    job_id = project.AddRenderJob()
    if not job_id:
        raise StepError(f"Resolve didn't queue a render job for {output_path}")
    return job_id


def wait_for(session: ResolveSession, project: Project, poll: float, timeout: float) -> None:
    waited = 0.0
    while project.IsRenderingInProgress():
        if waited >= timeout:
            raise StepError(f"rendering still running after {timeout:.0f} s")
        session.sleep(poll)
        waited += poll


def job_status(project: Project, job_id: str) -> str:
    return str((project.GetRenderJobStatus(job_id) or {}).get("JobStatus", "Unknown"))


def written_file(output_path: str) -> Path | None:
    """The rendered file: `output_path` itself, else the same stem with Resolve's extension."""
    target = Path(output_path)
    if target.exists():
        return target
    matches = sorted(target.parent.glob(f"{target.stem}.*")) if target.parent.is_dir() else []
    return matches[0] if matches else None
