"""All models, imported here so Alembic and the app see the full schema."""

from wah_server.models.assets import Asset, AssetFile, AssetLink, SchemaCopy
from wah_server.models.audit import AuditLog
from wah_server.models.enums import (
    AssetStatus,
    FileStatus,
    LinkKind,
    SoftwarePackage,
    SoftwareStatus,
    TokenKind,
    WorkstationOS,
)
from wah_server.models.identity import ADMIN_ROLE, AccessToken, User, Workstation
from wah_server.models.settings import Setting
from wah_server.models.software import SoftwareRelease
from wah_server.models.storage import StorageRoot

__all__ = [
    "ADMIN_ROLE",
    "AccessToken",
    "Asset",
    "AssetFile",
    "AssetLink",
    "AssetStatus",
    "AuditLog",
    "FileStatus",
    "LinkKind",
    "SchemaCopy",
    "Setting",
    "SoftwarePackage",
    "SoftwareRelease",
    "SoftwareStatus",
    "StorageRoot",
    "TokenKind",
    "User",
    "Workstation",
    "WorkstationOS",
]
