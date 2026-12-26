"""All models, imported here so Alembic and the app see the full schema."""

from sqlalchemy import Exists, or_, select
from sqlalchemy.orm import column_property

from wah_server.models.assets import AssetType
from wah_server.models.audit import AuditLog
from wah_server.models.config import Config
from wah_server.models.config_kinds import (
    AppSetting,
    FileTypeList,
    JobRecipe,
    OffloadTemplate,
    PathProfile,
    ProjectField,
    RenderPreset,
    ResolveProject,
)
from wah_server.models.enums import (
    AssetStatus,
    CardFormat,
    CardStatus,
    CopyStatus,
    DestinationState,
    FieldType,
    FileRole,
    InboxKind,
    IssueKind,
    MetadataSource,
    MetadataStatus,
    OffloadLayout,
    OffloadStatus,
    PlanAction,
    PlanSource,
    PlanState,
    ProfileApp,
    ProfileScope,
    ProjectStatus,
    Resolution,
    Role,
    Severity,
    SoftwarePackage,
    SoftwareStatus,
    TokenKind,
    WorkstationOS,
)
from wah_server.models.identity import AccessToken, User, Workstation
from wah_server.models.inbox import InboxItem
from wah_server.models.issues import Issue
from wah_server.models.media import Asset, AssetFile
from wah_server.models.offloads import Offload, OffloadDestination
from wah_server.models.projects import Project
from wah_server.models.resolve_enums import (
    AudioMatch,
    AudioSources,
    CloudSyncMode,
    JobItemRole,
    JobItemStatus,
    JobTarget,
    RenderPer,
    ResolveDbType,
    ResolveJobStatus,
    ResolveProjectKind,
    StepStatus,
    StepType,
    SyncMode,
    WorkerKind,
)
from wah_server.models.resolve_jobs import ResolveJob, ResolveJobItem
from wah_server.models.shoot import Camera, ProjectDay
from wah_server.models.software import SoftwareRelease
from wah_server.models.storage import PRIMARY_ROOT, StorageRoot


# A project "has files" once anything was offloaded or written into it; until then its code
# and folder can still change (services/project_refile.py).
def _any(model: type[Offload | Asset]) -> Exists:
    return select(model.id).where(model.project_id == Project.id).correlate_except(model).exists()


Project.has_files = column_property(or_(_any(Offload), _any(Asset)))

__all__ = [
    "PRIMARY_ROOT",
    "AccessToken",
    "AppSetting",
    "Asset",
    "AssetFile",
    "AssetStatus",
    "AssetType",
    "AudioMatch",
    "AudioSources",
    "AuditLog",
    "Camera",
    "CardFormat",
    "CardStatus",
    "CloudSyncMode",
    "Config",
    "CopyStatus",
    "DestinationState",
    "FieldType",
    "FileRole",
    "FileTypeList",
    "InboxItem",
    "InboxKind",
    "Issue",
    "IssueKind",
    "JobItemRole",
    "JobItemStatus",
    "JobRecipe",
    "JobTarget",
    "MetadataSource",
    "MetadataStatus",
    "Offload",
    "OffloadDestination",
    "OffloadLayout",
    "OffloadStatus",
    "OffloadTemplate",
    "PathProfile",
    "PlanAction",
    "PlanSource",
    "PlanState",
    "ProfileApp",
    "ProfileScope",
    "Project",
    "ProjectDay",
    "ProjectField",
    "ProjectStatus",
    "RenderPer",
    "RenderPreset",
    "Resolution",
    "ResolveDbType",
    "ResolveJob",
    "ResolveJobItem",
    "ResolveJobStatus",
    "ResolveProject",
    "ResolveProjectKind",
    "Role",
    "Severity",
    "SoftwarePackage",
    "SoftwareRelease",
    "SoftwareStatus",
    "StepStatus",
    "StepType",
    "StorageRoot",
    "SyncMode",
    "TokenKind",
    "User",
    "WorkerKind",
    "Workstation",
    "WorkstationOS",
]
