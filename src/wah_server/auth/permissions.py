"""Capability table: which roles and API-key scopes may do what (dev-docs/05 Roles, Scopes).

Endpoints declare a capability; they never check roles directly.
"""

from dataclasses import dataclass

from wah_server.auth.principal import Principal
from wah_server.errors import AppError
from wah_server.models.enums import Role

KNOWN_SCOPES = frozenset(
    {
        "hooks:transfer",
        "proxy:work",
        "projects:read",
        "admin:read",
        "admin:backup",
        "assets:write",
        "resolve:work",
    }
)
ALL_ROLES = frozenset(Role)


@dataclass(frozen=True)
class Rule:
    roles: frozenset[Role] = frozenset()
    scopes: frozenset[str] = frozenset()  # an API key needs at least one of these
    any_key: bool = False  # any valid API key may use it
    any_user: bool = False  # anyone signed in, whatever roles schema.yml has


ADMIN_ONLY = Rule(roles=frozenset({Role.ADMIN}))
PRODUCERS = frozenset({Role.PRODUCER, Role.ADMIN})

CAPABILITIES: dict[str, Rule] = {
    "me": Rule(any_user=True, any_key=True),
    "session.self": Rule(any_user=True),
    "users.manage": ADMIN_ONLY,
    "api_keys.manage": ADMIN_ONLY,
    "workstations.manage": ADMIN_ONLY,
    # Setting up the workstation you sign in on: everyone who works with files.
    "workstation.own": Rule(roles=PRODUCERS | {Role.EDITOR, Role.ASSISTANT}),
    "audit.read": ADMIN_ONLY,
    "admin.read": Rule(roles=frozenset({Role.ADMIN}), scopes=frozenset({"admin:read"})),
    "admin.backup": Rule(roles=frozenset({Role.ADMIN}), scopes=frozenset({"admin:backup"})),
    "projects.read": Rule(roles=ALL_ROLES, scopes=frozenset({"projects:read"})),
    "projects.manage": Rule(roles=PRODUCERS),
    # Typing a project's folder instead of its path template naming it.
    "projects.root_path": ADMIN_ONLY,
    "shoot_metadata.write": Rule(roles=PRODUCERS | {Role.ASSISTANT}),
    # Asset types, path templates and offload templates: how the studio organises files.
    "pipeline.manage": Rule(roles=PRODUCERS),
    # Exporting/importing the whole pipeline config in one go.
    "pipeline.config": ADMIN_ONLY,
    # Registering, cancelling and retrying offloads (dev-docs/05 Roles).
    "offloads.write": Rule(roles=PRODUCERS | {Role.ASSISTANT}),
    "issues.accept": Rule(roles=PRODUCERS),
    "clips.edit": Rule(roles=PRODUCERS | {Role.EDITOR}),
    # Software distribution (dev-docs/07): any user or tool may ask what to install.
    "software.read": Rule(any_user=True, any_key=True),
    # The live event stream: anyone signed in; each event is filtered by what they may read.
    "events.read": Rule(any_user=True, any_key=True),
    "software.sync": Rule(roles=frozenset({Role.ADMIN}), scopes=frozenset({"admin:backup"})),
    "software.manage": ADMIN_ONLY,
    "issues.ignore": ADMIN_ONLY,
    # wah-copyd events and transfer-log/clip-metadata uploads, sent by the launcher.
    "transfer.report": Rule(
        roles=PRODUCERS | {Role.ASSISTANT}, scopes=frozenset({"hooks:transfer"})
    ),
    # Resolving versioned paths and registering tool outputs (dev-docs/05 Scopes).
    "assets.write": Rule(roles=PRODUCERS | {Role.EDITOR}, scopes=frozenset({"assets:write"})),
    # Sending clips to Resolve (dev-docs/10); a `session` job for someone else needs
    # `resolve_jobs.send_others`.
    "resolve_jobs.send": Rule(roles=PRODUCERS | {Role.EDITOR, Role.ASSISTANT}),
    "resolve_jobs.send_others": Rule(roles=PRODUCERS),
    # Resolve workers: the headless worker's key, or the plugin signed in as its user.
    # `proxy:work` is the scope's earlier name.
    "resolve.work": Rule(
        roles=PRODUCERS | {Role.EDITOR, Role.ASSISTANT},
        scopes=frozenset({"resolve:work", "proxy:work"}),
    ),
    # Render presets and their files: everyone who reads projects, and workers.
    "render_presets.read": Rule(
        roles=ALL_ROLES, scopes=frozenset({"projects:read", "resolve:work", "proxy:work"})
    ),
    # Admin pages of the generic asset system. Its API uses the roles in schema.yml instead
    # (services/catalog/roles.py).
    "catalog.manage": ADMIN_ONLY,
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
        return rule.any_user or principal.role in rule.roles
    return rule.any_key or bool(rule.scopes & principal.scopes)


def check(principal: Principal, capability: str) -> None:
    """Raise 403 unless the principal may use the capability."""
    if capability not in ALLOWED_BEFORE_PASSWORD_CHANGE:
        check_password_set(principal)
    if not is_allowed(principal, capability):
        raise AppError(403, "forbidden", "Not allowed.", {"required": capability})
