"""Bodies of Resolve setup: render presets and Resolve project references (dev-docs/10)."""

from pydantic import Field, model_validator

from wah_server.models.config_bodies.base import PATH_TEMPLATE_KEY, Body, Label, Template
from wah_server.models.resolve_enums import CloudSyncMode, ResolveDbType, ResolveProjectKind

DEFAULT_RESOLVE_PROJECT_NAME = "{project_code}_{title}"


class RenderPresetFields(Body):
    label: Label
    resolve_preset_name: str = Field(min_length=1, max_length=200)


class RenderPresetBody(RenderPresetFields):
    """With the exported preset (.xml, as base64), so workers can import it when theirs is
    missing or differs. Small, and in the database so backups include it."""

    preset_file: str | None = None
    preset_file_name: str | None = Field(default=None, max_length=200)
    preset_file_sha256: str | None = Field(default=None, max_length=64)


LOCAL_ONLY = ("db_type", "db_name", "db_ip", "folder_path")


class ResolveProjectBody(Body):
    """Everything but the key; checked as a whole on create and after every update."""

    label: Label
    kind: ResolveProjectKind
    is_main: bool = False
    project_name: Template = Field(
        default=DEFAULT_RESOLVE_PROJECT_NAME,
        description="Resolve project name: a template over the project's variables.",
    )
    create_if_missing: bool = True
    db_type: ResolveDbType | None = Field(default=None, description="Local only.")
    db_name: str | None = Field(default=None, min_length=1, max_length=100)
    db_ip: str | None = Field(default=None, min_length=1, max_length=100)
    folder_path: str | None = Field(
        default=None, min_length=1, max_length=500, description="Project manager folder."
    )
    cloud_media_template: str | None = Field(
        default=None,
        pattern=PATH_TEMPLATE_KEY,
        description="Cloud only: path template whose folder is the media path on each worker.",
    )
    cloud_sync_mode: CloudSyncMode = CloudSyncMode.NONE
    cloud_is_collab: bool = False

    @model_validator(mode="after")
    def _kind_fields(self) -> ResolveProjectBody:
        if self.kind is ResolveProjectKind.LOCAL:
            _check_local(self)
        else:
            _check_cloud(self)
        return self


def _check_local(fields: ResolveProjectBody) -> None:
    if fields.db_type is None or fields.db_name is None:
        raise ValueError("a local Resolve project needs db_type and db_name")
    if fields.db_type is ResolveDbType.POSTGRESQL and fields.db_ip is None:
        raise ValueError("a PostgreSQL project library needs db_ip")
    if fields.cloud_media_template is not None:
        raise ValueError("cloud_media_template is for cloud projects only")


def _check_cloud(fields: ResolveProjectBody) -> None:
    if fields.cloud_media_template is None:
        raise ValueError("a cloud Resolve project needs cloud_media_template")
    local = [name for name in LOCAL_ONLY if getattr(fields, name) is not None]
    if local:
        raise ValueError(f"{', '.join(local)}: local projects only")
