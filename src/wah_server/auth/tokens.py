"""Session tokens and API keys. Only sha256 hashes are ever stored."""

import hashlib
import hmac
import secrets
from dataclasses import dataclass

API_KEY_PREFIX = "wah"


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


@dataclass(frozen=True)
class NewApiKey:
    full_key: str  # shown to the admin once, never stored
    prefix: str
    token_hash: str


def new_api_key() -> NewApiKey:
    prefix = secrets.token_hex(4)
    full_key = f"{API_KEY_PREFIX}_{prefix}_{secrets.token_urlsafe(32)}"
    return NewApiKey(full_key=full_key, prefix=prefix, token_hash=sha256_hex(full_key))


def api_key_prefix(token: str) -> str | None:
    """The prefix of a `wah_<prefix>_<secret>` key, or None if it isn't one."""
    parts = token.split("_", 2)
    if len(parts) != 3 or parts[0] != API_KEY_PREFIX or len(parts[1]) != 8:
        return None
    return parts[1]


def hashes_match(token: str, stored_hash: str) -> bool:
    return hmac.compare_digest(sha256_hex(token), stored_hash)


def new_temporary_password() -> str:
    return secrets.token_urlsafe(15)
