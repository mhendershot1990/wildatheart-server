"""Copy jobs: one per workflow picked for an offload, or for what was picked by hand
(dev-docs/02 copy_jobs). Each has its own files, destinations, verification and status."""

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin
from wah_server.db.types import str_enum
from wah_server.models.config_kinds import PathTemplate, Workflow
from wah_server.models.enums import DestinationState, OffloadStatus, VerifyMode
from wah_server.models.resolve_enums import ResolvePart

if TYPE_CHECKING:
    from wah_server.models.offloads import Offload

BY_HAND = "By hand"
COPYD_VERIFY_MODES = {
    VerifyMode.NONE: "none",
    VerifyMode.VERIFIED: "standard",
    VerifyMode.VERIFIED_WITH_SOURCE: "paranoid",
}


class CopyJob(IdMixin, PublicIdMixin, TimestampMixin, Base):
    """One wah-copyd job: the launcher starts it with this uuid as `externalRef`."""

    __tablename__ = "copy_jobs"

    offload_id: Mapped[int] = mapped_column(
        ForeignKey("offloads.id", ondelete="CASCADE"), index=True
    )
    # The offload's attempt it belongs to. 0: of an attempt withdrawn before it copied.
    attempt: Mapped[int]
    workflow_id: Mapped[int | None] = mapped_column(ForeignKey("config.id", ondelete="RESTRICT"))
    verify_mode: Mapped[VerifyMode] = mapped_column(str_enum(VerifyMode))
    extra_checksums: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Copies each file to the locations of its paths. The commit adds those destinations.
    to_locations: Mapped[bool]
    status: Mapped[OffloadStatus] = mapped_column(
        str_enum(OffloadStatus), default=OffloadStatus.REGISTERING, index=True
    )
    # A Full workflow's Resolve part: how to send it, for whom, and how far it is. Null: none.
    resolve_options: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    resolve_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    resolve_part: Mapped[ResolvePart | None] = mapped_column(str_enum(ResolvePart), index=True)
    resolve_error: Mapped[str | None] = mapped_column(String(1000))
    planned_file_count: Mapped[int] = mapped_column(default=0)
    planned_bytes: Mapped[int] = mapped_column(default=0)
    copyd_job_id: Mapped[str | None] = mapped_column(String(64))
    copyd_version: Mapped[str | None] = mapped_column(String(64))
    committed_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    last_event_at: Mapped[datetime | None]

    offload: Mapped[Offload] = relationship(back_populates="all_jobs")
    workflow: Mapped[Workflow | None] = relationship()
    destinations: Mapped[list[OffloadDestination]] = relationship(
        back_populates="job", order_by="OffloadDestination.id", cascade="all, delete-orphan"
    )

    @property
    def is_current(self) -> bool:
        """Of the offload's current attempt; what an older job still sends is ignored."""
        return self.attempt == self.offload.attempt

    @property
    def workflow_uuid(self) -> str | None:
        return self.workflow.uuid if self.workflow else None

    @property
    def label(self) -> str:
        return self.workflow.label if self.workflow else BY_HAND

    @property
    def offload_uuid(self) -> str:
        return self.offload.uuid

    @property
    def copyd_options(self) -> dict[str, Any]:
        """The verification as wah-copyd's `startJob` takes it."""
        algorithms = ["xxh64", *self.extra_checksums]
        return {"verifyMode": COPYD_VERIFY_MODES[self.verify_mode], "hashAlgos": algorithms}


class OffloadDestination(IdMixin, TimestampMixin, Base):
    """One destination root per try; a retry adds a row and keeps the old one."""

    __tablename__ = "offload_destinations"

    copy_job_id: Mapped[int] = mapped_column(
        ForeignKey("copy_jobs.id", ondelete="CASCADE"), index=True
    )
    label: Mapped[str] = mapped_column(String(100))
    # Null for a shuttle drive.
    storage_root_id: Mapped[int | None] = mapped_column(
        ForeignKey("storage_roots.id", ondelete="RESTRICT")
    )
    # Where on the location ("": its top), or `shuttle:<volume>`; and where the workstation sees it.
    destination_path: Mapped[str] = mapped_column(String(500))
    absolute_destination_path: Mapped[str] = mapped_column(String(1000))
    # Picked for this shuttle drive. Null: the drive gets one folder per location.
    path_template_id: Mapped[int | None] = mapped_column(
        ForeignKey("config.id", ondelete="RESTRICT")
    )
    # wah-copyd's own ids. A retry reuses them.
    copyd_job_id: Mapped[str | None] = mapped_column(String(64))
    copyd_destination_id: Mapped[str | None] = mapped_column(String(64))
    attempt: Mapped[int] = mapped_column(default=1)  # tries within the job
    state: Mapped[DestinationState | None] = mapped_column(str_enum(DestinationState))
    transfer_log_received_at: Mapped[datetime | None]

    job: Mapped[CopyJob] = relationship(back_populates="destinations")
    path_template: Mapped[PathTemplate | None] = relationship()

    @property
    def path_template_key(self) -> str | None:
        return self.path_template.key if self.path_template else None

    def path_of(self, target: str) -> str:
        """The whole path of a file, as its copy's row has it."""
        return f"{self.destination_path}/{target}" if self.destination_path else target

    def target_of(self, path: str) -> str:
        """A copy's path below this destination."""
        return path.removeprefix(f"{self.destination_path}/") if self.destination_path else path
