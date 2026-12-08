"""Password hashing (argon2id) and password rules (dev-docs/05 Authentication)."""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from wah_server.errors import AppError

_hasher = PasswordHasher()
# Verified against when the username doesn't exist, so timing doesn't reveal valid usernames.
_DUMMY_HASH = _hasher.hash("not-a-real-password")

MIN_LENGTH = 12
MIN_LENGTH_ADMIN = 14
COMMON_PASSWORDS = frozenset(
    {
        "password1234",
        "123456789012",
        "qwertyuiop12",
        "letmein12345",
        "welcome12345",
        "iloveyou1234",
        "administrator",
        "password12345",
        "changeme1234",
        "wildatheart1",
    }
)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except VerificationError, InvalidHashError:
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def validate_password(password: str, *, username: str, is_admin: bool) -> None:
    """Raise a 422 if the password breaks the rules."""
    min_length = MIN_LENGTH_ADMIN if is_admin else MIN_LENGTH
    problem = None
    if len(password) < min_length:
        problem = f"Password must be at least {min_length} characters."
    elif password.lower() in COMMON_PASSWORDS or username.lower() in password.lower():
        problem = "Password is too common or contains the username."
    if problem:
        raise AppError(422, "weak_password", problem)
