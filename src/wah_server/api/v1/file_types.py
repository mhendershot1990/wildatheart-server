"""File-type list endpoint (dev-docs/04 File types): read-only; admins edit on the admin page."""

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas.file_types import FileTypesOut
from wah_server.services.file_types import load_file_types

router = APIRouter(tags=["pipeline"])
Reader = Annotated[Principal, Depends(require("projects.read"))]


@router.get("/file-types", response_model=FileTypesOut)
def get_file_types(_: Reader) -> FileTypesOut:
    with transaction(write=False) as db:
        lists = asdict(load_file_types(db))
    return FileTypesOut(**{kind: sorted(entries) for kind, entries in lists.items()})
