"""All models, imported here so Alembic and the app see the full schema."""

from sqlalchemy import Exists, or_, select
from sqlalchemy.orm import column_property

from wah_server.models.app_settings import AppSetting
from wah_server.models.assets import AssetType, PathProfile
from wah_server.models.audit import AuditLog
from wah_server.models.copy_rules import CopyRule
from wah_server.models.enums import (
    ApiKeyKind,
    AssetStatus,
    CardFormat,
    CardStatus,
    CopyStatus,
    DestinationState,
    FieldType,
    FileRole,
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
    WorkstationOS,
)
from wah_server.models.file_types import FileTypeList
from wah_server.models.identity import ApiKey, AuthSession, User, Workstation
from wah_server.models.issues import Issue, TransferEvent
from wah_server.models.media import Asset, AssetFile
from wah_server.models.offloads import ManifestLine, Offload, OffloadDestination, UploadPage
from wah_server.models.project_fields import (
    ProjectField,
    ProjectFieldGroup,
    ProjectFieldOption,
    ProjectFieldValue,
)
from wah_server.models.projects import Project
from wah_server.models.resolve import JobRecipe, RenderPreset, ResolveProject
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
from wah_server.models.resolve_jobs import ResolveJob, ResolveJobItem, WorkerCloudLoad
from wah_server.models.shoot import Camera, ProjectDay
from wah_server.models.software import SoftwareRelease
from wah_server.models.storage import PRIMARY_ROOT, StorageRoot, WorkstationMount


# A project "has files" once anything was offloaded or written into it; until then its code
# and folder can still change (services/project_refile.py).
def _any(model: type[Offload | Asset]) -> Exists:
    return select(model.id).where(model.project_id == Project.id).correlate_except(model).exists()


Project.has_files = column_property(or_(_any(Offload), _any(Asset)))

__all__ = [
    "PRIMARY_ROOT",
    "ApiKey",
    "ApiKeyKind",
    "AppSetting",
    "Asset",
    "AssetFile",
    "AssetStatus",
    "AssetType",
    "AudioMatch",
    "AudioSources",
    "AuditLog",
    "AuthSession",
    "Camera",
    "CardFormat",
    "CardStatus",
    "CloudSyncMode",
    "CopyRule",
    "CopyStatus",
    "DestinationState",
    "FieldType",
    "FileRole",
    "FileTypeList",
    "Issue",
    "IssueKind",
    "JobItemRole",
    "JobItemStatus",
    "JobRecipe",
    "JobTarget",
    "ManifestLine",
    "MetadataSource",
    "MetadataStatus",
    "Offload",
    "OffloadDestination",
    "OffloadLayout",
    "OffloadStatus",
    "PathProfile",
    "PlanAction",
    "PlanSource",
    "PlanState",
    "ProfileApp",
    "ProfileScope",
    "Project",
    "ProjectDay",
    "ProjectField",
    "ProjectFieldGroup",
    "ProjectFieldOption",
    "ProjectFieldValue",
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
    "TransferEvent",
    "UploadPage",
    "User",
    "WorkerCloudLoad",
    "WorkerKind",
    "Workstation",
    "WorkstationMount",
    "WorkstationOS",
]
