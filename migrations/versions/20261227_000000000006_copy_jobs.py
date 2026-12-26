"""several copy jobs per offload, and verification none

Revision ID: 000000000006
Revises: 000000000005
Create Date: 2026-12-27 12:00:00
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from alembic.operations import BatchOperations

from wah_server.db.base import new_uuid
from wah_server.db.types import UTCDateTime, utcnow

revision: str = "000000000006"
down_revision: str | None = "000000000005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = (
    "registering",
    "pending",
    "queued",
    "not_started",
    "copying",
    "suspended",
    "stalled",
    "reconciling",
    "completed",
    "completed_with_warnings",
    "failed",
    "canceled",
)
PLAN_STATES = "'planned', 'not_planned', 'in_place'"
COPY_STATUSES = (
    "'expected', 'copied', 'secured', 'failed', 'missing', 'unexpected', 'not_planned',"
    " 'pending_index', 'indexed'"
)
# What an offload kept about its one job.
MOVED = (
    "planned_file_count",
    "planned_bytes",
    "copyd_version",
    "started_at",
    "completed_at",
    "last_event_at",
)


def upgrade() -> None:
    _create_copy_jobs()
    _one_job_per_attempt()
    _change_destinations()
    _change_asset_files()
    _change_issues()
    _change_offloads()
    with op.batch_alter_table("inbox") as batch:
        batch.drop_index("ix_inbox_copy_job_id")
        batch.alter_column("copy_job_id", new_column_name="copyd_job_id")
    op.create_index("ix_inbox_copyd_job_id", "inbox", ["copyd_job_id"])
    _set_verify_modes("verified_with_source")


def _create_copy_jobs() -> None:
    op.create_table(
        "copy_jobs",
        sa.Column("offload_id", sa.Integer(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("workflow_id", sa.Integer(), nullable=True),
        sa.Column("verify_mode", sa.String(length=32), nullable=False),
        sa.Column("extra_checksums", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("planned_file_count", sa.Integer(), nullable=False),
        sa.Column("planned_bytes", sa.Integer(), nullable=False),
        sa.Column("copyd_job_id", sa.String(length=64), nullable=True),
        sa.Column("copyd_version", sa.String(length=64), nullable=True),
        sa.Column("committed_at", UTCDateTime(), nullable=True),
        sa.Column("started_at", UTCDateTime(), nullable=True),
        sa.Column("completed_at", UTCDateTime(), nullable=True),
        sa.Column("last_event_at", UTCDateTime(), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.CheckConstraint(f"status IN ({_quoted(STATUSES)})", name="offloadstatus"),
        sa.CheckConstraint(
            "verify_mode IN ('none', 'verified', 'verified_with_source')", name="verifymode"
        ),
        sa.ForeignKeyConstraint(["offload_id"], ["offloads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workflow_id"], ["config.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("uuid"),
    )
    op.create_index("ix_copy_jobs_offload_id", "copy_jobs", ["offload_id"])
    op.create_index("ix_copy_jobs_status", "copy_jobs", ["status"])


def _one_job_per_attempt() -> None:
    """The current attempt's job takes over the offload's fields; older ones only have
    destinations."""
    now = utcnow().isoformat(timespec="milliseconds").replace("+00:00", "Z")
    db = op.get_bind()
    attempts = db.execute(
        sa.text(
            "SELECT offload_id, offload_attempt FROM offload_destinations"
            " UNION SELECT id, attempt FROM offloads ORDER BY 1, 2"
        )
    ).fetchall()
    for offload_id, attempt in attempts:
        db.execute(
            sa.text(
                "INSERT INTO copy_jobs (offload_id, attempt, verify_mode, extra_checksums, status,"
                " planned_file_count, planned_bytes, uuid, created_at, updated_at) VALUES"
                " (:offload, :attempt, 'verified_with_source', '[]', 'canceled', 0, 0,"
                " :uuid, :now, :now)"
            ).bindparams(offload=offload_id, attempt=attempt, uuid=new_uuid(), now=now)
        )
    taken = ", ".join((*MOVED, "workflow_id", "status", "committed_at"))
    db.execute(
        sa.text(
            f"UPDATE copy_jobs SET (copyd_job_id, {taken}) ="
            f" (SELECT copy_job_id, {taken} FROM offloads WHERE id = offload_id)"
            " WHERE attempt = (SELECT attempt FROM offloads WHERE id = offload_id)"
        )
    )
    # A card being offloaded again kept its last finished attempt as JSON.
    kept = ", ".join(f"json_extract(previous_attempt, '$.{name}')" for name in taken.split(", "))
    db.execute(
        sa.text(
            f"UPDATE copy_jobs SET (copyd_job_id, {taken}) ="
            f" (SELECT json_extract(previous_attempt, '$.copy_job_id'), {kept}"
            " FROM offloads WHERE id = offload_id)"
            " WHERE attempt = (SELECT json_extract(previous_attempt, '$.attempt')"
            " FROM offloads WHERE id = offload_id)"
        )
    )


def _change_destinations() -> None:
    with op.batch_alter_table("offload_destinations") as batch:
        batch.drop_index("ix_offload_destinations_copy_ids")
        batch.alter_column("copy_job_id", new_column_name="copyd_job_id")
        batch.alter_column("copy_destination_id", new_column_name="copyd_destination_id")
    op.add_column("offload_destinations", sa.Column("copy_job_id", sa.Integer(), nullable=True))
    op.execute(
        "UPDATE offload_destinations SET copy_job_id = (SELECT j.id FROM copy_jobs j"
        " WHERE j.offload_id = offload_destinations.offload_id"
        " AND j.attempt = offload_destinations.offload_attempt)"
    )
    with op.batch_alter_table("offload_destinations") as batch:
        batch.drop_index("ix_offload_destinations_offload_id")
        batch.drop_constraint("fk_offload_destinations_offload_id_offloads", type_="foreignkey")
        for unused in (
            "offload_id",
            "offload_attempt",
            "verify_mode",
            "hash_algos",
            "bytes_copied",
            "completed_at",
        ):
            batch.drop_column(unused)
        batch.alter_column("copy_job_id", nullable=False)
        batch.create_foreign_key(
            "fk_offload_destinations_copy_job_id_copy_jobs",
            "copy_jobs",
            ["copy_job_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_index("ix_offload_destinations_copy_job_id", ["copy_job_id"])


def _change_asset_files() -> None:
    with op.batch_alter_table("asset_files") as batch:
        batch.add_column(sa.Column("before_attempt", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("copy_job_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_asset_files_copy_job_id_copy_jobs",
            "copy_jobs",
            ["copy_job_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_asset_files_copy_job_id", ["copy_job_id"])
        _set_checks(batch, f"{PLAN_STATES}, 'waiting'", f"{COPY_STATUSES}, 'waiting'")
    op.execute(
        "UPDATE asset_files SET copy_job_id = (SELECT j.id FROM copy_jobs j"
        " WHERE j.offload_id = asset_files.offload_id AND j.attempt = asset_files.attempt)"
        " WHERE plan_state IN ('planned', 'in_place')"
    )


def _set_checks(batch: BatchOperations, plan_states: str, copy_statuses: str) -> None:
    batch.drop_constraint("planstate", type_="check")
    batch.create_check_constraint("planstate", f"plan_state IN ({plan_states})")
    batch.drop_constraint("copystatus", type_="check")
    batch.create_check_constraint("copystatus", f"copy_status IN ({copy_statuses})")


def _change_issues() -> None:
    """An issue goes to its destination's job, else its file's, else the current attempt's."""
    op.drop_index("uq_issues_open", "issues")
    op.add_column("issues", sa.Column("copy_job_id", sa.Integer(), nullable=True))
    op.execute(
        "UPDATE issues SET copy_job_id = coalesce("
        "(SELECT d.copy_job_id FROM offload_destinations d WHERE d.id = offload_destination_id),"
        " (SELECT j.id FROM copy_jobs j JOIN asset_files f ON f.offload_id = j.offload_id"
        " AND f.attempt = j.attempt WHERE f.id = asset_file_id),"
        " (SELECT j.id FROM copy_jobs j JOIN offloads o ON o.id = j.offload_id"
        " WHERE o.id = issues.offload_id AND j.attempt = o.attempt))"
    )
    with op.batch_alter_table("issues") as batch:
        batch.alter_column("copy_job_id", nullable=False)
        batch.create_foreign_key(
            "fk_issues_copy_job_id_copy_jobs",
            "copy_jobs",
            ["copy_job_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    _index_open_issues("copy_job_id")


def _index_open_issues(owner: str) -> None:
    op.create_index(
        "uq_issues_open",
        "issues",
        [
            owner,
            "kind",
            sa.text("coalesce(offload_destination_id, 0)"),
            sa.text("coalesce(asset_file_id, 0)"),
        ],
        unique=True,
        sqlite_where=sa.text("resolved_at IS NULL"),
    )


def _change_offloads() -> None:
    with op.batch_alter_table("offloads") as batch:
        batch.drop_index("ix_offloads_copy_job_id")
        batch.drop_constraint("fk_offloads_workflow_id_config", type_="foreignkey")
        for moved in (*MOVED, "copy_job_id", "past_copy_job_ids", "workflow_id"):
            batch.drop_column(moved)
        batch.add_column(
            sa.Column("waiting_file_count", sa.Integer(), nullable=False, server_default="0")
        )
    with op.batch_alter_table("offloads") as batch:
        batch.alter_column("waiting_file_count", server_default=None)


def _set_verify_modes(mode: str) -> None:
    """Nobody has picked one yet, so every workflow gets the default."""
    rows = op.get_bind().execute(sa.text("SELECT id, body FROM config WHERE kind = 'workflow'"))
    for row_id, body in rows.fetchall():
        changed = json.dumps({**json.loads(body), "verify_mode": mode})
        op.execute(
            sa.text("UPDATE config SET body = :body WHERE id = :id").bindparams(
                body=changed, id=row_id
            )
        )


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def downgrade() -> None:
    """Back to one job per offload: it keeps the details of the current attempt's first job."""
    _set_verify_modes("standard")
    _restore_offloads()
    _restore_destinations()
    _restore_issues()
    op.execute(
        "UPDATE asset_files SET plan_state = 'not_planned', copy_status = 'not_planned'"
        " WHERE plan_state = 'waiting' OR copy_status = 'waiting'"
    )
    with op.batch_alter_table("asset_files") as batch:
        batch.drop_index("ix_asset_files_copy_job_id")
        batch.drop_constraint("fk_asset_files_copy_job_id_copy_jobs", type_="foreignkey")
        batch.drop_column("before_attempt")
        batch.drop_column("copy_job_id")
        _set_checks(batch, PLAN_STATES, COPY_STATUSES)
    with op.batch_alter_table("inbox") as batch:
        batch.drop_index("ix_inbox_copyd_job_id")
        batch.alter_column("copyd_job_id", new_column_name="copy_job_id")
    op.create_index("ix_inbox_copy_job_id", "inbox", ["copy_job_id"])
    op.drop_table("copy_jobs")


def _restore_offloads() -> None:
    with op.batch_alter_table("offloads") as batch:
        batch.drop_column("waiting_file_count")
        for count in ("planned_file_count", "planned_bytes"):
            batch.add_column(sa.Column(count, sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("copyd_version", sa.String(length=64), nullable=True))
        for time in ("started_at", "completed_at", "last_event_at"):
            batch.add_column(sa.Column(time, UTCDateTime(), nullable=True))
        batch.add_column(sa.Column("copy_job_id", sa.String(length=64), nullable=True))
        batch.add_column(
            sa.Column("past_copy_job_ids", sa.JSON(), nullable=False, server_default="[]")
        )
        batch.add_column(sa.Column("workflow_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_offloads_workflow_id_config", "config", ["workflow_id"], ["id"], ondelete="RESTRICT"
        )
        batch.create_index("ix_offloads_copy_job_id", ["copy_job_id"])
    taken = ", ".join((*MOVED, "workflow_id"))
    op.execute(
        f"UPDATE offloads SET (copy_job_id, {taken}) = (SELECT copyd_job_id, {taken}"
        " FROM copy_jobs j WHERE j.offload_id = offloads.id AND j.attempt = offloads.attempt"
        " ORDER BY j.id LIMIT 1) WHERE EXISTS (SELECT 1 FROM copy_jobs j"
        " WHERE j.offload_id = offloads.id AND j.attempt = offloads.attempt)"
    )
    op.execute("UPDATE offloads SET previous_attempt = NULL")
    with op.batch_alter_table("offloads") as batch:
        for column in ("planned_file_count", "planned_bytes", "past_copy_job_ids"):
            batch.alter_column(column, server_default=None)


def _restore_destinations() -> None:
    with op.batch_alter_table("offload_destinations") as batch:
        batch.add_column(sa.Column("offload_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("offload_attempt", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("verify_mode", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("hash_algos", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("bytes_copied", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("completed_at", UTCDateTime(), nullable=True))
    op.execute(
        "UPDATE offload_destinations SET (offload_id, offload_attempt) ="
        " (SELECT j.offload_id, j.attempt FROM copy_jobs j WHERE j.id = copy_job_id)"
    )
    with op.batch_alter_table("offload_destinations") as batch:
        batch.drop_index("ix_offload_destinations_copy_job_id")
        batch.drop_constraint("fk_offload_destinations_copy_job_id_copy_jobs", type_="foreignkey")
        batch.drop_column("copy_job_id")
        batch.alter_column("offload_id", nullable=False)
        batch.alter_column("offload_attempt", nullable=False)
        batch.create_foreign_key(
            "fk_offload_destinations_offload_id_offloads",
            "offloads",
            ["offload_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_index("ix_offload_destinations_offload_id", ["offload_id"])
    with op.batch_alter_table("offload_destinations") as batch:
        batch.alter_column("copyd_job_id", new_column_name="copy_job_id")
        batch.alter_column("copyd_destination_id", new_column_name="copy_destination_id")
    op.create_index(
        "ix_offload_destinations_copy_ids",
        "offload_destinations",
        ["copy_job_id", "copy_destination_id"],
    )


def _restore_issues() -> None:
    op.drop_index("uq_issues_open", "issues")
    # The same problem open in two jobs is one problem again.
    op.execute(
        "UPDATE issues SET resolved_at = detected_at, resolution = 'auto_cleared'"
        " WHERE resolved_at IS NULL AND id NOT IN (SELECT min(id) FROM issues"
        " WHERE resolved_at IS NULL GROUP BY offload_id, kind,"
        " coalesce(offload_destination_id, 0), coalesce(asset_file_id, 0))"
    )
    with op.batch_alter_table("issues") as batch:
        batch.drop_constraint("fk_issues_copy_job_id_copy_jobs", type_="foreignkey")
        batch.drop_column("copy_job_id")
    _index_open_issues("offload_id")
