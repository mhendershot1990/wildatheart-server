"""file type lists

Revision ID: 96bd0b1a20f6
Revises: 085e78467133
Create Date: 2026-12-20 10:11:38.351361

Which extensions are video, audio, stills and frame sequences, and which file and folder
names are system clutter, were constants in clip grouping. They are now rows an admin edits
(File types page), seeded with the same values.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import wah_server.db.types
from wah_server.db.base import new_uuid
from wah_server.db.types import utcnow

revision: str = "96bd0b1a20f6"
down_revision: str | None = "085e78467133"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen copy of the values the code used until now.
SEED = {
    "video": ["avi", "m2ts", "m4v", "mov", "mp4", "mts", "mxf"],
    "audio": ["aif", "aiff", "bwf", "flac", "m4a", "mp3", "wav"],
    "still": [
        "arw",
        "cr3",
        "dng",
        "dpx",
        "exr",
        "heic",
        "jpeg",
        "jpg",
        "nef",
        "png",
        "tif",
        "tiff",
    ],
    "frame": ["ari", "arx", "cin", "dng", "dpx", "exr", "png", "tga", "tif", "tiff"],
    "ignored_file": [".ds_store", "thumbs.db"],
    "ignored_folder": [".fseventsd", ".spotlight-v100", ".temporaryitems", ".trashes"],
}


def upgrade() -> None:
    table = op.create_table(
        "file_type_lists",
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("entries", sa.JSON(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_file_type_lists")),
        sa.UniqueConstraint("kind", name=op.f("uq_file_type_lists_kind")),
        sa.UniqueConstraint("uuid", name=op.f("uq_file_type_lists_uuid")),
    )
    now = utcnow()
    rows = [
        {
            "kind": kind,
            "entries": entries,
            "uuid": new_uuid(),
            "created_at": now,
            "updated_at": now,
            "version": 1,
        }
        for kind, entries in SEED.items()
    ]
    op.bulk_insert(table, rows)


def downgrade() -> None:
    op.drop_table("file_type_lists")
