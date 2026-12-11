"""Resolve job steps: each is fn(session, job, options, state) -> StepResult."""

from __future__ import annotations

from collections.abc import Callable

from wah_resolve.results import JobState, StepResult
from wah_resolve.session import ResolveSession
from wah_resolve.spec import Job, Json
from wah_resolve.steps.build_timeline import build_timeline
from wah_resolve.steps.import_media import import_media
from wah_resolve.steps.open_project import open_project
from wah_resolve.steps.render import render
from wah_resolve.steps.sync_audio import sync_audio

type StepFn = Callable[[ResolveSession, Job, Json, JobState], StepResult]

STEPS: dict[str, StepFn] = {
    "open_project": open_project,
    "import": import_media,
    "sync_audio": sync_audio,
    "build_timeline": build_timeline,
    "render": render,
}
