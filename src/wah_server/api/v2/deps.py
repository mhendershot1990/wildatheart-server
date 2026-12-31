"""Who may use /api/v2: the roles come from schema.yml."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends

from wah_server.api.deps import current_principal
from wah_server.auth.permissions import check_password_set
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.services.catalog.roles import require_action
from wah_server.services.catalog.schema_file import Action


def allowed(action: Action) -> Callable[..., Principal]:
    """Dependency factory: the caller's role can do this."""

    def dependency(principal: Annotated[Principal, Depends(current_principal)]) -> Principal:
        check_password_set(principal)
        with transaction(write=False) as db:
            require_action(db, principal.role, action)
        return principal

    return dependency
