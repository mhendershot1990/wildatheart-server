"""Response shapes shared by every router."""

from pydantic import AfterValidator, BaseModel


class Page[T](BaseModel):
    """One page of a cursor-paginated list (dev-docs/04 Pagination)."""

    items: list[T]
    next_cursor: str | None


def _reject_null[T](value: T | None) -> T:
    if value is None:
        raise ValueError("may be left out, but not set to null")
    return value


# For PATCH fields whose column is NOT NULL: leaving the field out means "unchanged"
# (dropped by exclude_unset), but an explicit null is a 422 rather than a database error.
NotNull = AfterValidator(_reject_null)
