"""open_project: load (or create) the job's Resolve project, local or Blackmagic Cloud."""

from __future__ import annotations

from wah_resolve.api import Project, ProjectManager, Settings
from wah_resolve.bins import split_bin_path
from wah_resolve.results import JobState, StepError, StepResult
from wah_resolve.session import ResolveSession
from wah_resolve.spec import Job, Json, ResolveProjectRef, check_options

SYNC_MODES = {
    "none": "CLOUD_SYNC_NONE",
    "proxy_only": "CLOUD_SYNC_PROXY_ONLY",
    "proxy_and_orig": "CLOUD_SYNC_PROXY_AND_ORIG",
}


def open_project(session: ResolveSession, job: Job, options: Json, state: JobState) -> StepResult:
    check_options("open_project", options, set())
    ref = job.resolve_project
    result = StepResult("open_project", info={"kind": ref.kind, "project_name": ref.project_name})
    if ref.kind == "cloud":
        project, created = _open_cloud(session, ref)
    else:
        project, created = _open_local(session.project_manager, ref)
    result.info["created"] = created
    state.project = project
    return result


def database_info(ref: ResolveProjectRef) -> dict[str, str]:
    if not ref.db_name:
        raise StepError("local projects need db_name")
    info = {"DbType": ref.db_type, "DbName": ref.db_name}
    if ref.db_type == "PostgreSQL" and ref.db_ip:
        info["IpAddress"] = ref.db_ip
    return info


def _same_database(current: dict[str, object], wanted: dict[str, str]) -> bool:
    return all(str(current.get(key, "")) == value for key, value in wanted.items())


def _open_local(pm: ProjectManager, ref: ResolveProjectRef) -> tuple[Project, bool]:
    wanted = database_info(ref)
    # SetCurrentDatabase closes the open project, so only switch when it's a different database.
    if not _same_database(pm.GetCurrentDatabase() or {}, wanted) and not pm.SetCurrentDatabase(
        wanted
    ):
        raise StepError(f"can't switch to database {wanted}")
    _goto_folder(pm, ref)
    if ref.project_name in (pm.GetProjectListInCurrentFolder() or []):
        return _require(pm.LoadProject(ref.project_name), f"can't load {ref.project_name}"), False
    if not ref.create_if_missing:
        raise StepError(f"project {ref.project_name!r} not found in {ref.folder_path or '/'}")
    return _require(pm.CreateProject(ref.project_name), f"can't create {ref.project_name}"), True


def _goto_folder(pm: ProjectManager, ref: ResolveProjectRef) -> None:
    pm.GotoRootFolder()
    for name in split_bin_path(ref.folder_path):
        if name not in (pm.GetFolderListInCurrentFolder() or []):
            if not ref.create_if_missing:
                raise StepError(f"project folder {ref.folder_path!r} not found")
            pm.CreateFolder(name)
        if not pm.OpenFolder(name):
            raise StepError(f"can't open project folder {name!r}")


def cloud_settings(session: ResolveSession, ref: ResolveProjectRef) -> Settings:
    if not ref.cloud_media_path:
        raise StepError("cloud projects need cloud_media_path (resolved on this worker)")
    return {
        session.const("CLOUD_SETTING_PROJECT_NAME"): ref.project_name,
        session.const("CLOUD_SETTING_PROJECT_MEDIA_PATH"): ref.cloud_media_path,
        session.const("CLOUD_SETTING_IS_COLLAB"): ref.cloud_is_collab,
        session.const("CLOUD_SETTING_SYNC_MODE"): session.const(SYNC_MODES[ref.cloud_sync_mode]),
    }


def _open_cloud(session: ResolveSession, ref: ResolveProjectRef) -> tuple[Project, bool]:
    pm = session.project_manager
    settings = cloud_settings(session, ref)
    project = pm.LoadCloudProject(settings)
    if project is not None:
        return project, False
    if not ref.create_if_missing:
        raise StepError(f"cloud project {ref.project_name!r} not found")
    return _require(pm.CreateCloudProject(settings), f"can't create {ref.project_name}"), True


def _require(project: Project | None, message: str) -> Project:
    if project is None:
        raise StepError(message)
    return project
