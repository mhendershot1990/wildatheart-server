"""Capability table: who may run the server (dev-docs/05 Roles, Scopes).

Endpoints declare a capability; they never check roles directly. Admins may do everything. What
other roles may do with assets is in schema.yml (services/catalog/roles.py).
"""

from dataclasses import dataclass

from wah_server.auth.principal import Principal
from wah_server.errors import AppError
from wah_server.models import ADMIN_ROLE

KNOWN_SCOPES = frozenset({"admin:read", "admin:backup"})


@dataclass(frozen=True)
class Rule:
    scopes: frozenset[str] = frozenset()  # an API key needs at least one of these
    any_key: bool = False  # any valid API key may use it
    any_user: bool = False  # anyone signed in, whatever their role


ADMIN_ONLY = Rule()
ANYONE = Rule(any_user=True, any_key=True)

CAPABILITIES: dict[str, Rule] = {
    "me": ANYONE,
    "session.self": Rule(any_user=True),
    "users.manage": ADMIN_ONLY,
    "api_keys.manage": ADMIN_ONLY,
    "workstations.manage": ADMIN_ONLY,
    "locations.read": ANYONE,
    "locations.manage": ADMIN_ONLY,
    "audit.read": ADMIN_ONLY,
    "admin.read": Rule(scopes=frozenset({"admin:read"})),
    "admin.backup": Rule(scopes=frozenset({"admin:backup"})),
    # Software distribution (dev-docs/07): any user or tool may ask what to install.
    "software.read": ANYONE,
    "software.sync": Rule(scopes=frozenset({"admin:backup"})),
    "software.manage": ADMIN_ONLY,
    # The live event stream: each event is filtered by what the caller may read.
    "events.read": ANYONE,
    "catalog.manage": ADMIN_ONLY,  # the admin pages of the asset system
}

# The only things a user who must change their password may do.
ALLOWED_BEFORE_PASSWORD_CHANGE = frozenset({"me", "session.self"})


def check_password_set(principal: Principal) -> None:
    """Raise 403 for someone who still has to set their own password."""
    if principal.must_change_password:
        raise AppError(403, "password_change_required", "Change your password first.")


def is_allowed(principal: Principal, capability: str) -> bool:
    rule = CAPABILITIES[capability]
    if principal.is_user:
        return rule.any_user or principal.role == ADMIN_ROLE
    return rule.any_key or bool(rule.scopes & principal.scopes)


def check(principal: Principal, capability: str) -> None:
    """Raise 403 unless the principal may use the capability."""
    if capability not in ALLOWED_BEFORE_PASSWORD_CHANGE:
        check_password_set(principal)
    if not is_allowed(principal, capability):
        raise AppError(403, "forbidden", "Not allowed.", {"required": capability})
