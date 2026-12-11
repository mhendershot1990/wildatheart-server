"""Resolve jobs, their items, proxies and workers' cloud loads (dev-docs/02 Resolve jobs)."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin
from wah_server.db.types import str_enum
from wah_server.models.assets import ProjectAsset
from wah_server.models.media import Clip
from wah_server.models.projects import Project, ShootDay
from wah_server.models.resolve import JobRecipe, RenderPreset, ResolveProject
from wah_server.models.resolve_enums import (
    AudioSources,
    JobItemRole,
    JobItemStatus,
    JobTarget,
    ResolveJobStatus,
    WorkerKind,
)


class ResolveJob(IdMixin, PublicIdMixin, TimestampMixin, Base):
    """One recipe run on one shoot day's clips, by one worker (claim/lease/sweeper)."""

    __tablename__ = "resolve_jobs"
    __table_args__ = (
        Index("ix_resolve_jobs_claim", "status", "priority", "id"),
        Index("ix_resolve_jobs_request", "request_key"),
    )

    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), index=True
    )
    shoot_day_id: Mapped[int] = mapped_column(ForeignKey("shoot_days.id", ondelete="RESTRICT"))
    recipe_id: Mapped[int] = mapped_column(ForeignKey("job_recipes.id", ondelete="RESTRICT"))
    resolve_project_id: Mapped[int] = mapped_column(
        ForeignKey("resolve_projects.id", ondelete="RESTRICT")
    )
    target: Mapped[JobTarget] = mapped_column(str_enum(JobTarget))
    target_workstation_id: Mapped[int | None] = mapped_column(
        ForeignKey("workstations.id", ondelete="RESTRICT")
    )
    target_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    status: Mapped[ResolveJobStatus] = mapped_column(
        str_enum(ResolveJobStatus), default=ResolveJobStatus.QUEUED
    )
    # The recipe's steps as sent (options filled in), each with its own status, so editing
    # the recipe later never changes a queued job.
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    current_step: Mapped[int | None]
    audio_sources: Mapped[AudioSources | None] = mapped_column(str_enum(AudioSources))
    primary_recorder: Mapped[str | None] = mapped_column(String(100))
    priority: Mapped[int] = mapped_column(default=0)
    requested_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    requested_by_api_key_id: Mapped[int | None] = mapped_column(
        ForeignKey("api_keys.id", ondelete="RESTRICT")
    )
    # Idempotency-Key of the send request, and a hash of its body.
    request_key: Mapped[str | None] = mapped_column(String(64))
    request_hash: Mapped[str | None] = mapped_column(String(64))
    claimed_by_workstation_id: Mapped[int | None] = mapped_column(
        ForeignKey("workstations.id", ondelete="RESTRICT")
    )
    claimed_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    worker_kind: Mapped[WorkerKind | None] = mapped_column(str_enum(WorkerKind))
    resolve_version: Mapped[str | None] = mapped_column(String(64))
    lease_expires_at: Mapped[datetime | None]
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=3)
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    error: Mapped[str | None] = mapped_column(String(2000))

    project: Mapped[Project] = relationship(lazy="joined")
    shoot_day: Mapped[ShootDay] = relationship(lazy="joined")
    recipe: Mapped[JobRecipe] = relationship(lazy="joined")
    resolve_project: Mapped[ResolveProject] = relationship(lazy="joined")
    items: Mapped[list[ResolveJobItem]] = relationship(
        back_populates="job", order_by="ResolveJobItem.id", cascade="all, delete-orphan"
    )


class ResolveJobItem(IdMixin, PublicIdMixin, TimestampMixin, Base):
    """One clip of a job: a video clip to work on, or an audio clip to sync with."""

    __tablename__ = "resolve_job_items"
    __table_args__ = (UniqueConstraint("job_id", "clip_id", name="uq_resolve_job_items_job_clip"),)

    job_id: Mapped[int] = mapped_column(ForeignKey("resolve_jobs.id", ondelete="CASCADE"))
    clip_id: Mapped[int] = mapped_column(ForeignKey("clips.id", ondelete="RESTRICT"), index=True)
    role: Mapped[JobItemRole] = mapped_column(str_enum(JobItemRole))
    # Which recorder an audio clip came from: its roll's camera label, else the roll name.
    recorder: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[JobItemStatus] = mapped_column(
        str_enum(JobItemStatus), default=JobItemStatus.QUEUED
    )
    progress: Mapped[float | None]
    # e.g. no_timecode, no_audio_match: set when sent, and by the worker.
    flags: Mapped[list[str]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(String(2000))

    job: Mapped[ResolveJob] = relationship(back_populates="items")
    clip: Mapped[Clip] = relationship(lazy="joined")


class Proxy(IdMixin, TimestampMixin, Base):
    """A clip's rendered proxy for one render preset (re-rendering replaces it)."""

    __tablename__ = "proxies"
    __table_args__ = (
        UniqueConstraint("clip_id", "render_preset_id", name="uq_proxies_clip_preset"),
    )

    clip_id: Mapped[int] = mapped_column(ForeignKey("clips.id", ondelete="RESTRICT"))
    render_preset_id: Mapped[int] = mapped_column(
        ForeignKey("render_presets.id", ondelete="RESTRICT")
    )
    project_asset_id: Mapped[int] = mapped_column(
        ForeignKey("project_assets.id", ondelete="RESTRICT")
    )
    job_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("resolve_job_items.id", ondelete="SET NULL")
    )
    linked_in_resolve_at: Mapped[datetime | None]

    clip: Mapped[Clip] = relationship(lazy="joined")
    render_preset: Mapped[RenderPreset] = relationship(lazy="joined")
    project_asset: Mapped[ProjectAsset] = relationship(lazy="joined")


class WorkerCloudLoad(IdMixin, TimestampMixin, Base):
    """The media path a workstation's Resolve used the first time it loaded a cloud project.

    Resolve only honours the media path and sync mode on a machine's first load, so a later
    job that needs a different path there would silently use the old one.
    """

    __tablename__ = "worker_cloud_loads"
    __table_args__ = (
        UniqueConstraint(
            "workstation_id", "resolve_project_id", name="uq_worker_cloud_loads_station_project"
        ),
    )

    workstation_id: Mapped[int] = mapped_column(ForeignKey("workstations.id", ondelete="CASCADE"))
    resolve_project_id: Mapped[int] = mapped_column(
        ForeignKey("resolve_projects.id", ondelete="CASCADE")
    )
    media_path: Mapped[str] = mapped_column(String(1000))
    job_id: Mapped[int | None] = mapped_column(ForeignKey("resolve_jobs.id", ondelete="SET NULL"))
