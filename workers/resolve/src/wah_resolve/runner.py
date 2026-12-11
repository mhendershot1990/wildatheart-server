"""Run a job's recipe, step by step, stopping at the first step that can't continue."""

from __future__ import annotations

from wah_resolve.results import JobResult, JobState, StepError, StepResult
from wah_resolve.session import ResolveSession, ResolveUnavailableError
from wah_resolve.spec import Job, SpecError, Step
from wah_resolve.steps import STEPS
from wah_resolve.timecode import TimecodeError

STOPPING_ERRORS = (StepError, SpecError, ResolveUnavailableError, TimecodeError)


def run_job(session: ResolveSession, job: Job) -> JobResult:
    """Run every recipe step in order, then save the project."""
    result = JobResult(job.id)
    state = JobState()
    for step in job.steps:
        step_result = run_step(session, job, step, state)
        result.steps.append(step_result)
        if not step_result.ok:
            break
    saved = save_project(session)
    if saved is not None:
        result.steps.append(saved)
    return result


def run_step(session: ResolveSession, job: Job, step: Step, state: JobState) -> StepResult:
    """One step; an error that stops the job comes back as a failed StepResult."""
    try:
        return STEPS[step.type](session, job, step.options, state)
    except STOPPING_ERRORS as exc:
        return StepResult(step.type, ok=False, error=str(exc))


def save_project(session: ResolveSession) -> StepResult | None:
    """SaveProject on the open project; a failed StepResult if Resolve refused."""
    if session.project_manager.GetCurrentProject() is None:
        return None
    if not session.project_manager.SaveProject():
        return StepResult("save_project", ok=False, error="SaveProject failed")
    return None
