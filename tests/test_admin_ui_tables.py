"""Tables pages: a read-only look at every database table, secrets masked."""

from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.conftest import make_user
from tests.ui_helpers import ui_login
from wah_server.admin_ui import pages_tables
from wah_server.db.engine import transaction
from wah_server.models import AuditLog, Role, User, Workstation, WorkstationOS


@pytest.fixture
def admin(client: TestClient) -> TestClient:
    make_user("admin", Role.ADMIN)
    assert ui_login(client, "admin").status_code == 303
    return client


def _add_stations(count: int) -> None:
    with transaction(write=True) as db:
        for n in range(1, count + 1):
            host = f"edit-{n:02}.local"
            db.add(
                Workstation(
                    hostname=host,
                    display_name=f"Edit {n}",
                    os=WorkstationOS.MACOS,
                    nas_mount_path="/Volumes/Media",
                )
            )


def _password_hash(username: str) -> str:
    with transaction(write=False) as db:
        return db.scalars(select(User.password_hash).where(User.username == username)).one()


def test_admin_sees_every_table_with_its_row_count(admin: TestClient) -> None:
    _add_stations(3)
    response = admin.get("/admin/tables")
    assert response.status_code == 200
    assert '<a href="/admin/tables">Tables</a>' in response.text  # the nav link
    assert '<a href="/admin/tables/workstations">workstations</a></td><td class="num">3<' in (
        response.text
    )
    assert '<a href="/admin/tables/asset_files">asset_files</a>' in response.text


def test_viewers_are_turned_away_and_signed_out_users_sent_to_login(client: TestClient) -> None:
    assert client.get("/admin/tables", follow_redirects=False).headers["location"] == (
        "/admin/login"
    )
    make_user("vic", Role.VIEWER)
    ui_login(client, "vic")
    assert client.get("/admin/tables").status_code == 403
    assert client.get("/admin/tables/users").status_code == 403


def test_view_a_table(admin: TestClient) -> None:
    _add_stations(2)
    response = admin.get("/admin/tables/workstations")
    assert response.status_code == 200
    assert "<th>hostname</th>" in response.text
    assert "edit-01.local" in response.text
    assert response.text.index("edit-02.local") < response.text.index("edit-01.local")
    assert "2 rows" in response.text


@pytest.mark.parametrize("name", ["nope", "users; DROP TABLE users", "sqlite_master"])
def test_unknown_table_is_not_found(admin: TestClient, name: str) -> None:
    assert admin.get(f"/admin/tables/{name}").status_code == 404


@pytest.mark.parametrize("column", ["nope", "password_hash"])
def test_unknown_or_secret_filter_column_is_refused(admin: TestClient, column: str) -> None:
    response = admin.get("/admin/tables/users", params={"column": column, "q": "a"})
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("table", "column"),
    [("users", "password_hash"), ("sessions", "token_hash"), ("api_keys", "key_hash")],
)
def test_secret_columns_are_masked(admin: TestClient, table: str, column: str) -> None:
    response = admin.get(f"/admin/tables/{table}")
    assert response.status_code == 200
    assert f"<th>{column}</th>" in response.text
    assert f'<option value="{column}"' not in response.text


def test_password_hash_never_reaches_the_page(admin: TestClient) -> None:
    password_hash = _password_hash("admin")
    html = admin.get("/admin/tables/users").text
    assert "•••" in html
    assert password_hash not in html
    assert password_hash[-20:] not in html


def test_filter_by_column_text(admin: TestClient) -> None:
    _add_stations(12)
    response = admin.get("/admin/tables/workstations", params={"column": "hostname", "q": "-1"})
    assert "edit-10.local" in response.text
    assert "edit-12.local" in response.text
    assert "edit-01.local" not in response.text
    assert "3 rows where hostname contains" in response.text


def test_filter_wildcards_match_literally(admin: TestClient) -> None:
    _add_stations(2)
    response = admin.get("/admin/tables/workstations", params={"column": "hostname", "q": "%"})
    assert "0 rows" in response.text


def test_paging_across_more_than_fifty_rows(admin: TestClient) -> None:
    _add_stations(55)
    first = admin.get("/admin/tables/workstations").text
    assert "edit-55.local" in first
    assert "edit-05.local" not in first
    assert "page=2" in first
    assert "Newer" not in first
    second = admin.get("/admin/tables/workstations", params={"page": 2}).text
    assert "edit-05.local" in second
    assert "edit-01.local" in second
    assert "edit-06.local" not in second
    assert "Newer" in second
    assert "Older" not in second


def _audit_count() -> int:
    with transaction(write=False) as db:
        return db.scalar(select(func.count()).select_from(AuditLog)) or 0


def test_pages_only_read(admin: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    modes: list[bool] = []

    @contextmanager
    def spy(*, write: bool) -> Iterator[Session]:
        modes.append(write)
        with transaction(write=write) as db:
            yield db

    monkeypatch.setattr(pages_tables, "transaction", spy)
    before = _audit_count()
    for url in ["/admin/tables", "/admin/tables/users", "/admin/tables/audit_log?page=2"]:
        assert admin.get(url).status_code == 200
    assert modes == [False, False, False]
    assert _audit_count() == before
