"""Who is making a request: a person (session) or a tool (API key)."""

from dataclasses import dataclass, field

from wah_server.models.enums import Role


@dataclass(frozen=True)
class Actor:
    """What the audit log records about whoever made a change."""

    label: str  # "user:marshall", "key:1a2b3c4d", "system:cli"
    user_id: int | None = None
    api_key_id: int | None = None
    workstation_id: int | None = None
    request_id: str | None = None
    ip: str | None = None

    @classmethod
    def system(cls, label: str) -> Actor:
        return cls(label=f"system:{label}")


@dataclass(frozen=True)
class Principal:
    actor: Actor
    user_uuid: str | None = None
    role: Role | None = None
    scopes: frozenset[str] = field(default_factory=frozenset)
    session_id: int | None = None
    must_change_password: bool = False

    @property
    def is_user(self) -> bool:
        return self.role is not None
