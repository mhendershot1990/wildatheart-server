"""All models, imported here so Alembic and the app see the full schema."""

from sqlalchemy import Exists, or_, select
from sqlalchemy.orm import column_property

from wah_server.models.app_settings import AppSetting
from wah_server.models.assets import AssetType, PathProfile, ProjectAsset, ProjectAssetSource
from wah_server.models.audit import AuditLog
from wah_server.models.copy_rules import CopyRule
from wah_server.models.enums import (
    ApiKeyKind,
    AssetStatus,
    CardFormat,
    ClipStatus,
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
    RollStatus,
    Severity,
    SoftwarePackage,
    SoftwareStatus,
    WorkstationOS,
)
from wah_server.models.file_types import FileTypeList
from wah_server.models.identity import ApiKey, AuthSession, User, Workstation
from wah_server.models.issues import OffloadIssue, TransferEvent
from wah_server.models.media import Clip, FileCopy, MediaFile
from wah_server.models.offloads import ManifestLine, Offload, OffloadDestination, UploadPage
from wah_server.models.project_fields import (
    ProjectField,
    ProjectFieldGroup,
    ProjectFieldOption,
    ProjectFieldValue,
)
from wah_server.models.projects import Camera, Project, Roll, ShootDay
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
from wah_server.models.resolve_jobs import Proxy, ResolveJob, ResolveJobItem, WorkerCloudLoad
from wah_server.models.software import SoftwareRelease
from wah_server.models.storage import PRIMARY_ROOT, StorageRoot, WorkstationMount


# A project "has files" once anything was offloaded or written into it; until then its code
# and folder can still change (services/project_refile.py).
def _any(model: type[Offload | Clip | ProjectAsset]) -> Exists:
    return select(model.id).where(model.project_id == Project.id).correlate_except(model).exists()


Project.has_files = column_property(or_(_any(Offload), _any(Clip), _any(ProjectAsset)))

__all__ = [
    "PRIMARY_ROOT",
    "ApiKey",
    "ApiKeyKind",
    "AppSetting",
    "AssetStatus",
    "AssetType",
    "AudioMatch",
    "AudioSources",
    "AuditLog",
    "AuthSession",
    "Camera",
    "CardFormat",
    "Clip",
    "ClipStatus",
    "CloudSyncMode",
    "CopyRule",
    "CopyStatus",
    "DestinationState",
    "FieldType",
    "FileCopy",
    "FileRole",
    "FileTypeList",
    "IssueKind",
    "JobItemRole",
    "JobItemStatus",
    "JobRecipe",
    "JobTarget",
    "ManifestLine",
    "MediaFile",
    "MetadataSource",
    "MetadataStatus",
    "Offload",
    "OffloadDestination",
    "OffloadIssue",
    "OffloadLayout",
    "OffloadStatus",
    "PathProfile",
    "PlanAction",
    "PlanSource",
    "PlanState",
    "ProfileApp",
    "ProfileScope",
    "Project",
    "ProjectAsset",
    "ProjectAssetSource",
    "ProjectField",
    "ProjectFieldGroup",
    "ProjectFieldOption",
    "ProjectFieldValue",
    "ProjectStatus",
    "Proxy",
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
    "Roll",
    "RollStatus",
    "Severity",
    "ShootDay",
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
