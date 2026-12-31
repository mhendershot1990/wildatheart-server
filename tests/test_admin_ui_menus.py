"""The Settings page, the All tokens page, and keys made from names."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import make_user
from tests.ui_helpers import ui_login
from wah_server.admin_ui.navigation import SETTINGS
from wah_server.db.engine import transaction
from wah_server.models import AssetType, ProjectField, Role
from wah_server.services.new_keys import free_key


@pytest.mark.parametrize("group", SETTINGS)
def test_settings_links_to_pages_that_open(client: TestClient, group: str) -> None:
    make_user("root", Role.ADMIN)
    ui_login(client, "root")
    settings = client.get("/admin/settings").text
    for url in SETTINGS[group]:
        assert f'<a href="{url}">' in settings
        page = client.get(url)
        assert page.status_code == 200
        assert '<a href="/admin/settings" aria-current="page">' in page.text


def test_all_tokens_are_on_one_page(client: TestClient) -> None:
    make_user("root", Role.ADMIN)
    ui_login(client, "root")
    page = client.get("/admin/tokens").text
    assert "{project_path}" in page
    assert "{seq}" in page


def test_a_key_is_made_from_the_name(client: TestClient) -> None:
    with transaction(write=True) as db:
        assert free_key(db, AssetType, "  Café & Bar ") == "cafe_bar"
        assert free_key(db, AssetType, "OCF") == "ocf_2", "ocf is built in"
        assert free_key(db, AssetType, "4K") == "item_4k"
        assert len(free_key(db, AssetType, "long " * 20)) <= 32
        assert free_key(db, ProjectField, "Day") == "day_2", "{day} is built in"
