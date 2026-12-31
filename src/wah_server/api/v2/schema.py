"""The schema in use. Nothing here can change it (dev-docs/17 Changing the schema)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.v2.deps import allowed
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.services.catalog.schema_file import Schema
from wah_server.services.catalog.schema_store import current_schema

router = APIRouter(tags=["catalog"])


@router.get("/schema", response_model=Schema)
def get_schema(_: Annotated[Principal, Depends(allowed("read"))]) -> Schema:
    with transaction(write=False) as db:
        return current_schema(db)
