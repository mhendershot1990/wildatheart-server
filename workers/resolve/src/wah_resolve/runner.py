"""Run a job's recipe, step by step, stopping at the first step that can't continue."""

from __future__ import annotations

from wah_resolve.results import JobResult, JobState, StepError, StepResult
from wah_resolve.session import ResolveSession, ResolveUnavailableError
from wah_resolve.spec import Job, SpecError
from wah_resolve.steps import STEPS
from wah_resolve.timecode import TimecodeError

STOPPING_ERRORS = (StepError, SpecError, ResolveUnavailableError, TimecodeError)


def run_job(session: ResolveSession, job: Job) -> JobResult:
    """Run every recipe step in order, then save the project."""
    result = JobResult(job.id)
    state = JobState()
    for step in job.steps:
        try:
            step_result = STEPS[step.type](session, job, step.options, state)
        except STOPPING_ERRORS as exc:
            result.steps.append(StepResult(step.type, ok=False, error=str(exc)))
            break
        result.steps.append(step_result)
    _save(session, result)
    return result


def _save(session: ResolveSession, result: JobResult) -> None:
    if session.project_manager.GetCurrentProject() is None:
        return
    if not session.project_manager.SaveProject():
        result.steps.append(StepResult("save_project", ok=False, error="SaveProject failed"))
