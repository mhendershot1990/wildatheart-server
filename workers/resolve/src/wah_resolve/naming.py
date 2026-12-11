"""Timeline names and bins from templates, and the never-overwrite versioning rule."""

from __future__ import annotations

from wah_resolve.api import Project, Timeline
from wah_resolve.spec import Job, SpecError


def render_template(template: str, job: Job) -> str:
    """Fill {session}, {date}, {project_code}, {job_id} from the job."""
    values = {
        "session": job.session,
        "date": job.date,
        "project_code": job.project_code,
        "job_id": job.id,
    }
    try:
        return template.format_map(values)
    except (KeyError, ValueError) as exc:
        raise SpecError(f"bad template {template!r}: {exc}") from exc


def timeline_names(project: Project) -> set[str]:
    names: set[str] = set()
    for index in range(1, project.GetTimelineCount() + 1):
        timeline = project.GetTimelineByIndex(index)
        if timeline is not None:
            names.add(timeline.GetName())
    return names


def find_timeline(project: Project, name: str) -> Timeline | None:
    for index in range(1, project.GetTimelineCount() + 1):
        timeline = project.GetTimelineByIndex(index)
        if timeline is not None and timeline.GetName() == name:
            return timeline
    return None


def next_version(base: str, taken: set[str]) -> str:
    """`base` if free, else the first free `base_v02`, `base_v03`, ..."""
    if base not in taken:
        return base
    version = 2
    while f"{base}_v{version:02d}" in taken:
        version += 1
    return f"{base}_v{version:02d}"


def latest_version(base: str, taken: set[str]) -> str | None:
    """The newest existing version of `base`, for steps that use a timeline built earlier."""
    if base not in taken:
        return None
    version = 2
    while f"{base}_v{version:02d}" in taken:
        version += 1
    return base if version == 2 else f"{base}_v{version - 1:02d}"
