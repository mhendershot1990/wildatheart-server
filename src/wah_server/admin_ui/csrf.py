"""CSRF tokens for the admin pages' forms (dev-docs/05 People).

Signed-in forms carry a token derived from the session token. A cross-site page can't read
the HttpOnly session cookie, so it can't compute the token. The login form has no session yet,
so it uses a double-submit cookie instead.
"""

import hashlib
import hmac
import secrets

FIELD = "csrf_token"
LOGIN_COOKIE = "wah_login_csrf"
_LABEL = b"wah-admin-ui-csrf-v1"


def token_for(session_token: str) -> str:
    return hmac.new(session_token.encode(), _LABEL, hashlib.sha256).hexdigest()


def is_valid(session_token: str, submitted: str | None) -> bool:
    return bool(submitted) and hmac.compare_digest(token_for(session_token), str(submitted))


def new_login_token() -> str:
    return secrets.token_urlsafe(32)


def login_token_matches(cookie: str | None, submitted: str | None) -> bool:
    if not cookie or not submitted:
        return False
    return hmac.compare_digest(cookie, str(submitted))
