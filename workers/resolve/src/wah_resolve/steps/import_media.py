"""import: put every clip of the day into the bin mirroring its NAS folder, reusing clips there."""

from __future__ import annotations

from collections import defaultdict

from wah_resolve.bins import clips_by_path, ensure_bin, find_clip, import_into
from wah_resolve.clipinfo import usable_timecode
from wah_resolve.results import NO_TIMECODE, JobState, StepResult
from wah_resolve.session import ResolveSession
from wah_resolve.spec import AudioClip, Clip, Job, Json, check_options


def import_media(session: ResolveSession, job: Job, options: Json, state: JobState) -> StepResult:
    check_options("import", options, set())
    pool = session.project().GetMediaPool()
    result = StepResult("import")
    created: list[str] = []
    for folder, clips in _by_folder(job).items():
        bin_folder = ensure_bin(pool, folder, created)
        existing = clips_by_path(bin_folder)
        new = [c for c in clips if find_clip(existing, c.path) is None]
        imported = import_into(pool, bin_folder, [c.path for c in new])
        for clip in clips:
            reused = find_clip(existing, clip.path)
            item = reused or find_clip(imported, clip.path)
            if item is None:
                result.fail_item(clip.id, f"Resolve didn't import {clip.path}")
                continue
            state.media[clip.id] = item
            _report(result, clip, reused=reused is not None)
    result.info["bins_created"] = created
    return result


def _by_folder(job: Job) -> dict[str, list[Clip | AudioClip]]:
    groups: dict[str, list[Clip | AudioClip]] = defaultdict(list)
    for clip in (*job.clips, *job.audio_clips):
        groups[clip.folder].append(clip)
    return dict(groups)


def _report(result: StepResult, clip: Clip | AudioClip, *, reused: bool) -> None:
    row = result.item(clip.id)
    row.detail = "reused" if reused else "imported"
    if usable_timecode(clip) is None:
        row.flags.append(NO_TIMECODE)
