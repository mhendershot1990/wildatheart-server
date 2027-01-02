"""The Settings page, and keys made from names."""

import pytest
from fastapi.testclient import TestClient

from tests.catalog_helpers import EVENTS, load
from tests.conftest import make_user
from tests.ui_helpers import ui_login
from wah_server.admin_ui.navigation import SETTINGS
from wah_server.db.engine import transaction
from wah_server.models import ADMIN_ROLE
from wah_server.services.new_keys import free_key


@pytest.mark.parametrize("group", SETTINGS)
def test_settings_links_to_pages_that_open(client: TestClient, group: str) -> None:
    make_user("root", ADMIN_ROLE)
    ui_login(client, "root")
    settings = client.get("/admin/settings").text
    for url in SETTINGS[group]:
        assert f'<a href="{url}">' in settings
        page = client.get(url)
        assert page.status_code == 200
        assert '<a href="/admin/settings" aria-current="page">' in page.text


def test_a_key_is_made_from_the_name(client: TestClient) -> None:
    load(EVENTS)
    with transaction(write=True) as db:
        assert free_key(db, "  Café & Bar ") == "cafe_bar"
        assert free_key(db, "Video server") == "video_server_2"
        assert free_key(db, "4K") == "item_4k"
        assert len(free_key(db, "long " * 20)) <= 32
