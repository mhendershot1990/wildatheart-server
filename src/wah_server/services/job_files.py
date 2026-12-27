"""The files a copy job takes: those it copies, and those it leaves in place."""

from sqlalchemy import ColumnElement, Select, delete, select, update
from sqlalchemy.orm import Session, aliased

from wah_server.models import AssetFile, CopyJob, CopyStatus, OffloadDestination

COPY = aliased(AssetFile)


def in_job(job: CopyJob) -> ColumnElement[bool]:
    """The card files the job takes."""
    in_place = AssetFile.copy_job_id.is_not_distinct_from(job.id)  # also false when null
    return in_place | AssetFile.id.in_(_sources(job))


def none_copied(job: CopyJob) -> ColumnElement[bool]:
    """The card files the job should copy but made no copy of."""
    made = _sources(job).where(COPY.copy_status != CopyStatus.EXPECTED)
    return AssetFile.id.in_(_sources(job)) & AssetFile.id.not_in(made)


def forget_planned(db: Session, job: CopyJob) -> None:
    """Drop the copies a job that ends won't make."""
    planned = AssetFile.copy_status == CopyStatus.EXPECTED
    db.execute(
        delete(AssetFile)
        .where(AssetFile.offload_destination_id.in_(_destinations(job)), planned)
        .execution_options(synchronize_session=False)
    )
    db.expire_all()


def move_copies(db: Session, old: OffloadDestination, new: OffloadDestination) -> None:
    """A retry makes what is missing, and stands for what the earlier try made."""
    db.execute(
        update(AssetFile)
        .where(AssetFile.offload_destination_id == old.id)
        .values(offload_destination_id=new.id)
        .execution_options(synchronize_session=False)
    )


def _sources(job: CopyJob) -> Select[int | None]:
    """The card files its copies are of."""
    return select(COPY.source_file_id).where(COPY.offload_destination_id.in_(_destinations(job)))


def _destinations(job: CopyJob) -> Select[int]:
    return select(OffloadDestination.id).where(OffloadDestination.copy_job_id == job.id)
