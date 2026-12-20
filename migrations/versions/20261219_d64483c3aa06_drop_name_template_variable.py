"""drop the {name} template variable

Revision ID: d64483c3aa06
Revises: a4d8e1b6c207
Create Date: 2026-12-19 12:00:00.000000

`{name}` was a second spelling of `{title}` (both the project name). It is gone, so saved
templates that used it are rewritten to `{title}`: path profiles (global and per project),
Resolve project names and job recipe steps. Jobs already sent keep the steps they ran with.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "d64483c3aa06"
down_revision: str | None = "a4d8e1b6c207"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (table, column) pairs holding templates. job_recipes.steps is JSON stored as text.
COLUMNS = [
    ("path_profiles", "folder_template"),
    ("path_profiles", "filename_template"),
    ("resolve_projects", "project_name"),
    ("job_recipes", "steps"),
]


def upgrade() -> None:
    # `{name}` and `{name:03}`-style specs; `{name.x}` was never valid, so nothing else matches.
    for table, column in COLUMNS:
        for old, new in (("{name}", "{title}"), ("{name:", "{title:")):
            op.execute(
                f"UPDATE {table} SET {column} = replace({column}, '{old}', '{new}') "  # noqa: S608 — fixed names
                f"WHERE {column} LIKE '%{old}%'"
            )


def downgrade() -> None:
    # {title} has the same value, so rewritten templates keep working after a downgrade.
    pass
