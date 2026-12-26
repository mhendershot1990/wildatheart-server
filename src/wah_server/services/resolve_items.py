"""The clips in a job, and which of its steps use each one (dev-docs/10 Jobs)."""

from collections.abc import Sequence
from dataclasses import dataclass

from wah_server.models import JobItemRole, RenderPer, ResolveJobItem
from wah_server.models.config_bodies.resolve_steps import (
    BuildTimelineStep,
    ImportStep,
    RenderStep,
    ResolveStep,
    SyncAudioStep,
)
from wah_server.services.resolve_audio import NO_TIMECODE, DayAudio, video_flags
from wah_server.services.resolve_clips import ClipInfo
from wah_server.services.resolve_steps import find_step


@dataclass(frozen=True)
class DayClips:
    """One day's clips, once the import and sync steps have chosen theirs."""

    video: list[ClipInfo]
    unsynced: list[ClipInfo]  # audio that is only imported
    audio: DayAudio | None  # what the sync step uses; None without one


def choose(
    steps: Sequence[ResolveStep], picked: list[ClipInfo], audio: DayAudio | None
) -> DayClips:
    """Split what the import step takes into video and audio."""
    importing = find_step(steps, ImportStep)
    syncing = find_step(steps, SyncAudioStep)
    synced = {info.clip.id for info in audio.clips} if audio else set()
    video, unsynced = [], []
    for info in picked:
        if info.clip.id in synced or not info.fits(importing.match if importing else None):
            continue
        is_sound = info.is_audio or (syncing is not None and info.fits(syncing.match))
        (unsynced if is_sound else video).append(info)
    return DayClips(video, unsynced, audio)


def job_items(steps: Sequence[ResolveStep], clips: DayClips) -> list[ResolveJobItem]:
    """The job's items; [] when its steps need video and the day has none."""
    if not clips.video and any(_needs_video(step) for step in steps):
        return []
    synced = clips.audio.clips if clips.audio else []
    sync_index = [i for i, step in enumerate(steps) if isinstance(step, SyncAudioStep)]
    return [
        *(_video_item(steps, info, clips.audio) for info in clips.video),
        *(_audio_item(info, sync_index) for info in synced),
        *(_audio_item(info, []) for info in clips.unsynced),
    ]


def _needs_video(step: ResolveStep) -> bool:
    return isinstance(step, SyncAudioStep) or _per_clip(step)


def _per_clip(step: ResolveStep) -> bool:
    return isinstance(step, RenderStep) and step.per is RenderPer.CLIP


def _video_item(
    steps: Sequence[ResolveStep], info: ClipInfo, audio: DayAudio | None
) -> ResolveJobItem:
    renders = [
        i
        for i, step in enumerate(steps)
        if isinstance(step, RenderStep) and _per_clip(step) and info.fits(step.match)
    ]
    flags = video_flags(info.clip, audio.clips) if audio else _flags(steps, info)
    return ResolveJobItem(asset=info.clip, role=JobItemRole.VIDEO, steps=renders, flags=flags)


def _flags(steps: Sequence[ResolveStep], info: ClipInfo) -> list[str]:
    needs_timecode = find_step(steps, BuildTimelineStep) is not None
    return [NO_TIMECODE] if needs_timecode and info.clip.start_tc is None else []


def _audio_item(info: ClipInfo, steps: list[int]) -> ResolveJobItem:
    return ResolveJobItem(
        asset=info.clip, role=JobItemRole.AUDIO, recorder=info.recorder, steps=steps, flags=[]
    )
