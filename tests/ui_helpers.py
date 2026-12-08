"""Helpers for driving the admin pages like a browser: cookie jar + CSRF token from the form."""

import re

from fastapi.testclient import TestClient
from httpx2 import Response

from tests.conftest import PASSWORD

CSRF = re.compile(r'name="csrf_token" value="([^"]+)"')


def csrf_from(html: str) -> str:
    match = CSRF.search(html)
    assert match, "no CSRF field on the page"
    return match.group(1)


def ui_login(client: TestClient, username: str, password: str = PASSWORD) -> Response:
    token = csrf_from(client.get("/admin/login").text)
    form = {"username": username, "password": password, "csrf_token": token}
    return client.post("/admin/login", data=form, follow_redirects=False)


def post_form(client: TestClient, page: str, action: str, data: dict[str, str]) -> Response:
    """Open `page`, then submit `data` to `action` with that page's CSRF token."""
    token = csrf_from(client.get(page).text)
    return client.post(action, data={**data, "csrf_token": token}, follow_redirects=False)
