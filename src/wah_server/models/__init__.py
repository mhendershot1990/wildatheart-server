"""All models, imported here so Alembic and the app see the full schema."""

from wah_server.models.assets import AssetType, PathProfile, ProjectAsset
from wah_server.models.audit import AuditLog
from wah_server.models.copy_rules import CopyRule
from wah_server.models.enums import (
    ApiKeyKind,
    AssetStatus,
    CardFormat,
    ClipStatus,
    CopyStatus,
    DestinationState,
    FileRole,
    IssueKind,
    MetadataSource,
    MetadataStatus,
    OffloadStatus,
    PlanAction,
    PlanState,
    ProfileApp,
    ProjectStatus,
    Resolution,
    Role,
    RollStatus,
    Severity,
    SoftwarePackage,
    SoftwareStatus,
    WorkstationOS,
)
from wah_server.models.identity import ApiKey, AuthSession, User, Workstation
from wah_server.models.issues import OffloadIssue, TransferEvent
from wah_server.models.media import Clip, FileCopy, MediaFile
from wah_server.models.offloads import ManifestLine, Offload, OffloadDestination, UploadPage
from wah_server.models.projects import Camera, Project, Roll, ShootDay
from wah_server.models.software import SoftwareRelease

__all__ = [
    "ApiKey",
    "ApiKeyKind",
    "AssetStatus",
    "AssetType",
    "AuditLog",
    "AuthSession",
    "Camera",
    "CardFormat",
    "Clip",
    "ClipStatus",
    "CopyRule",
    "CopyStatus",
    "DestinationState",
    "FileCopy",
    "FileRole",
    "IssueKind",
    "ManifestLine",
    "MediaFile",
    "MetadataSource",
    "MetadataStatus",
    "Offload",
    "OffloadDestination",
    "OffloadIssue",
    "OffloadStatus",
    "PathProfile",
    "PlanAction",
    "PlanState",
    "ProfileApp",
    "Project",
    "ProjectAsset",
    "ProjectStatus",
    "Resolution",
    "Role",
    "Roll",
    "RollStatus",
    "Severity",
    "ShootDay",
    "SoftwarePackage",
    "SoftwareRelease",
    "SoftwareStatus",
    "TransferEvent",
    "UploadPage",
    "User",
    "Workstation",
    "WorkstationOS",
]
