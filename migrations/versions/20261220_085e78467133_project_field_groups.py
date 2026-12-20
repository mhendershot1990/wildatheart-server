"""project field groups (e.g. program categories)

Revision ID: 085e78467133
Revises: d64483c3aa06
Create Date: 2026-12-20 12:00:00.000000

A choice field's options can belong to one group from a defined list (`project_field_groups`),
e.g. a program's category. Until now a category was free text in each option's attributes
(`category=01_EVENTS`), so a typo made a new top folder. Every choice field whose options use
a `category` attribute is converted: its groups are the distinct values, each option points at
its group, and the attribute is removed. `{program.category}` fills the same as before.
"""

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

import wah_server.db.types
from wah_server.db.base import new_uuid
from wah_server.db.types import utcnow

revision: str = "085e78467133"
down_revision: str | None = "d64483c3aa06"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GROUP_KEY = "category"


def upgrade() -> None:
    op.create_table(
        "project_field_groups",
        sa.Column("field_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("archived_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["field_id"],
            ["project_fields.id"],
            name=op.f("fk_project_field_groups_field_id_project_fields"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_field_groups")),
        sa.UniqueConstraint("field_id", "code", name="uq_project_field_groups_field_code"),
        sa.UniqueConstraint("uuid", name=op.f("uq_project_field_groups_uuid")),
    )
    with op.batch_alter_table("project_fields", schema=None) as batch_op:
        batch_op.add_column(sa.Column("group_key", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("group_label", sa.String(length=100), nullable=True))
    with op.batch_alter_table("project_field_options", schema=None) as batch_op:
        batch_op.add_column(sa.Column("group_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            batch_op.f("fk_project_field_options_group_id_project_field_groups"),
            "project_field_groups",
            ["group_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    _convert_categories()


def _convert_categories() -> None:
    bind = op.get_bind()
    fields = bind.execute(
        sa.text("SELECT id, label FROM project_fields WHERE field_type = 'choice'")
    ).all()
    for field_id, label in fields:
        options = bind.execute(
            sa.text("SELECT id, attributes FROM project_field_options WHERE field_id = :f"),
            {"f": field_id},
        ).all()
        attributes = {oid: _attrs(raw) for oid, raw in options}
        codes = sorted({str(a[GROUP_KEY]) for a in attributes.values() if GROUP_KEY in a})
        if not codes:
            continue
        bind.execute(
            sa.text("UPDATE project_fields SET group_key = :k, group_label = :l WHERE id = :f"),
            {"k": GROUP_KEY, "l": f"{label} category", "f": field_id},
        )
        groups = {code: _insert_group(field_id, code, n) for n, code in enumerate(codes, 1)}
        for option_id, attrs in attributes.items():
            if GROUP_KEY not in attrs:
                continue
            code = str(attrs.pop(GROUP_KEY))
            bind.execute(
                sa.text(
                    "UPDATE project_field_options SET group_id = :g, attributes = :a WHERE id = :o"
                ),
                {"g": groups[code], "a": json.dumps(attrs), "o": option_id},
            )


def _attrs(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    return dict(json.loads(raw or "{}"))


def _insert_group(field_id: int, code: str, order: int) -> int:
    now = utcnow()
    table = sa.table(
        "project_field_groups",
        *(sa.column(c) for c in ("field_id", "code", "label", "sort_order", "uuid", "version")),
        sa.column("created_at", wah_server.db.types.UTCDateTime(length=30)),
        sa.column("updated_at", wah_server.db.types.UTCDateTime(length=30)),
    )
    row = {
        "field_id": field_id,
        "code": code,
        "label": code,  # a display name to fill in on the field's page
        "sort_order": order,
        "uuid": new_uuid(),
        "version": 1,
        "created_at": now,
        "updated_at": now,
    }
    bind = op.get_bind()
    bind.execute(table.insert().values(**row))
    found = bind.execute(
        sa.text("SELECT id FROM project_field_groups WHERE uuid = :u"), {"u": row["uuid"]}
    )
    return int(found.scalar_one())


def downgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT o.id, o.attributes, g.code, f.group_key FROM project_field_options o"
            " JOIN project_field_groups g ON g.id = o.group_id"
            " JOIN project_fields f ON f.id = o.field_id"
        )
    ).all()
    for option_id, raw, code, key in rows:
        attrs = _attrs(raw)
        attrs[key or GROUP_KEY] = code
        bind.execute(
            sa.text("UPDATE project_field_options SET attributes = :a WHERE id = :o"),
            {"a": json.dumps(attrs), "o": option_id},
        )
    with op.batch_alter_table("project_field_options", schema=None) as batch_op:
        batch_op.drop_constraint(
            batch_op.f("fk_project_field_options_group_id_project_field_groups"),
            type_="foreignkey",
        )
        batch_op.drop_column("group_id")
    with op.batch_alter_table("project_fields", schema=None) as batch_op:
        batch_op.drop_column("group_label")
        batch_op.drop_column("group_key")
    op.drop_table("project_field_groups")
