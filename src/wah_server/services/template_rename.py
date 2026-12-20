"""Rename a template variable everywhere it is saved (dev-docs/02 project_fields).

A field key or group token can be renamed until a project uses it; saved templates that
mention it are rewritten so they keep filling. Jobs already sent keep the steps they ran with.
"""

from sqlalchemy import text
from sqlalchemy.orm import Session

# (table, column) pairs holding templates. job_recipes.steps is JSON stored as text.
TEMPLATE_COLUMNS = [
    ("path_profiles", "folder_template"),
    ("path_profiles", "filename_template"),
    ("projects", "destination_template"),
    ("resolve_projects", "project_name"),
    ("job_recipes", "steps"),
]


def rename_variable(db: Session, old: str, new: str, *, dotted: bool) -> int:
    """Rewrite `{old}`, `{old:…}` (and `{old.x}` when dotted) to `new`; rows changed."""
    suffixes = ["}", ":"] + (["."] if dotted else [])
    changed = 0
    for table, column in TEMPLATE_COLUMNS:
        for suffix in suffixes:
            before, after = "{" + old + suffix, "{" + new + suffix
            result = db.execute(
                text(
                    f"UPDATE {table} SET {column} = replace({column}, :b, :a) "  # noqa: S608 — fixed names
                    f"WHERE instr({column}, :b) > 0"
                ),
                {"b": before, "a": after},
            )
            changed += result.rowcount  # type: ignore[attr-defined]
    return changed
