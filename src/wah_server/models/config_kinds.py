"""The kinds of config row, and the attributes each body offers (dev-docs/02 config)."""

from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import JSON, func, select, type_coerce
from sqlalchemy.orm import Mapped, column_property

from wah_server.models.assets import AssetType
from wah_server.models.config import BodyValue, Config, ConfigKind
from wah_server.models.config_bodies import (
    AppSettingBody,
    CopyRuleBody,
    FieldGroup,
    FieldOption,
    FileTypesBody,
    JobRecipeBody,
    PathProfileBody,
    ProjectFieldBody,
    RenderPresetBody,
    ResolveProjectBody,
)
from wah_server.models.enums import (
    CardFormat,
    FieldType,
    FileRole,
    PlanAction,
    ProfileApp,
    ProfileScope,
)
from wah_server.models.projects import Project
from wah_server.models.resolve_enums import CloudSyncMode, ResolveDbType, ResolveProjectKind
from wah_server.models.storage import StorageRoot


class PathProfile(Config):
    """Where one kind of file is written: a folder (and file name) template on a root."""

    KIND = ConfigKind.PATH_PROFILE
    Body = PathProfileBody

    label = BodyValue[str]()
    # Null for folder-only profiles (the project folder, skeleton folders): no files are
    # registered through them, so they can't have a file name template.
    asset_type_key = BodyValue[str | None]("asset_type")
    folder_template = BodyValue[str]()
    filename_template = BodyValue[str | None]()
    version_padding = BodyValue[int]()
    app = BodyValue[ProfileApp]()
    storage_root_key = BodyValue[str]("storage_root")
    scope = BodyValue[ProfileScope]()
    create_on_project_start = BodyValue[bool]()

    @property
    def asset_type(self) -> AssetType | None:
        return self.referenced(AssetType, self.asset_type_key) if self.asset_type_key else None

    @property
    def storage_root(self) -> StorageRoot:
        return self.referenced(StorageRoot, self.storage_root_key)


class CopyRule(Config):
    """What happens to each clip of a registered card it matches; its key is its position."""

    KIND = ConfigKind.COPY_RULE
    Body = CopyRuleBody

    name = BodyValue[str]()
    match_card_format = BodyValue[CardFormat | None]()
    match_glob = BodyValue[str | None]()
    match_role = BodyValue[FileRole | None]()
    action = BodyValue[PlanAction]()
    asset_type_key = BodyValue[str]("asset_type")
    path_profile_key = BodyValue[str | None]("path_profile")

    @property
    def position(self) -> int:
        return int(self.key)

    @property
    def asset_type(self) -> AssetType:
        return self.referenced(AssetType, self.asset_type_key)


class FieldGroupView(FieldGroup):
    projects_using: int


class FieldOptionView(FieldOption):
    projects_using: int
    field_key: str
    extras: dict[str, str]  # its dotted template values: attributes, and its group's code


class ProjectField(Config):
    """An admin-defined project field. Nothing here knows what a field means: a "program"
    whose options are grouped by "category" is data."""

    KIND = ConfigKind.PROJECT_FIELD
    Body = ProjectFieldBody

    label = BodyValue[str]()
    field_type = BodyValue[FieldType]()
    required = BodyValue[bool]()
    pattern = BodyValue[str | None]()
    sort_order = BodyValue[int]()
    group_key = BodyValue[str | None]()
    group_label = BodyValue[str | None]()

    # This field's value in every project that has one, so codes and keys lock once used.
    used_values: Mapped[list[str]] = column_property(
        select(
            type_coerce(
                func.json_group_array(func.json_extract(Project.fields, '$."' + Config.key + '"')),
                JSON,
            )
        )
        .where(func.json_extract(Project.fields, '$."' + Config.key + '"').is_not(None))
        .correlate(Config.__table__)
        .scalar_subquery()
    )

    @property
    def projects_using(self) -> int:
        return len(self.used_values)

    @property
    def options(self) -> list[FieldOptionView]:
        """A choice field's options in form order (archived ones too)."""
        found = sorted(
            cast(ProjectFieldBody, self.data).options, key=lambda o: (o.sort_order, o.value)
        )
        return [
            FieldOptionView(
                **option.model_dump(),
                projects_using=self.used_values.count(option.value),
                field_key=self.key,
                extras=self._extras(option),
            )
            for option in found
        ]

    @property
    def groups(self) -> list[FieldGroupView]:
        """The groups its options can belong to, in form order (archived ones too)."""
        body = cast(ProjectFieldBody, self.data)
        used = [o.group for o in body.options for _ in range(self.used_values.count(o.value))]
        return [
            FieldGroupView(**group.model_dump(), projects_using=used.count(group.code))
            for group in sorted(body.groups, key=lambda g: (g.sort_order, g.code))
        ]

    def _extras(self, option: FieldOption) -> dict[str, str]:
        group = {self.group_key: option.group} if self.group_key and option.group else {}
        return {**option.attributes, **group}


class RenderPreset(Config):
    """A Resolve render preset, where its output goes and what the output is."""

    KIND = ConfigKind.RENDER_PRESET
    Body = RenderPresetBody

    label = BodyValue[str]()
    resolve_preset_name = BodyValue[str]()
    asset_type_key = BodyValue[str]("asset_type")
    # A profile key, resolved per project (a project may override the profile).
    path_profile = BodyValue[str]()
    link_as_proxy = BodyValue[bool]()
    preset_file = BodyValue[str | None]()  # base64
    preset_file_name = BodyValue[str | None]()
    preset_file_sha256 = BodyValue[str | None]()


class JobRecipe(Config):
    """A named, ordered list of steps; the step types are code, the list is data."""

    KIND = ConfigKind.JOB_RECIPE
    Body = JobRecipeBody

    label = BodyValue[str]()
    description = BodyValue[str | None]()

    @property
    def steps(self) -> list[dict[str, Any]]:
        """[{type, …options}] as plain data."""
        return self.body["steps"]


class ResolveProject(Config):
    """Where one wah project's Resolve work happens: a local or a Blackmagic Cloud project."""

    KIND = ConfigKind.RESOLVE_PROJECT
    Body = ResolveProjectBody

    label = BodyValue[str]()
    kind = BodyValue[ResolveProjectKind]()
    is_main = BodyValue[bool]()
    # A template over the project's variables, filled when a job is sent.
    project_name = BodyValue[str]()
    create_if_missing = BodyValue[bool]()
    db_type = BodyValue[ResolveDbType | None]()
    db_name = BodyValue[str | None]()
    db_ip = BodyValue[str | None]()
    folder_path = BodyValue[str | None]()
    # A path profile key, resolved on each worker from its own mounts, so each machine
    # points at its own copy of the media.
    cloud_media_profile = BodyValue[str | None]()
    cloud_sync_mode = BodyValue[CloudSyncMode]()
    cloud_is_collab = BodyValue[bool]()

    if TYPE_CHECKING:
        project: Mapped[Project]  # type: ignore[assignment] — it always has one


class AppSetting(Config):
    """One studio-wide setting, e.g. `project_code_template`; the keys are fixed in code."""

    KIND = ConfigKind.APP_SETTING
    Body = AppSettingBody

    value = BodyValue[Any]()


class FileTypeList(Config):
    """One list clip grouping uses, e.g. key `video` → mov, mp4 …"""

    KIND = ConfigKind.FILE_TYPES
    Body = FileTypesBody

    entries = BodyValue[list[str]]()
