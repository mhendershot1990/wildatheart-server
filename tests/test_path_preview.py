"""Path template help: token list and sample preview."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import make_user
from tests.ui_helpers import post_form, ui_login
from wah_server.db.engine import transaction
from wah_server.models import Role
from wah_server.services.path_preview import (
    Preview,
    TemplateDraft,
    load_samples,
    preview_path_template,
)

PAGE = "/admin/path-templates"


@pytest.fixture
def admin(client: TestClient) -> TestClient:
    make_user("root", Role.ADMIN)
    assert ui_login(client, "root").status_code == 303
    return client


def _preview(**changes: str) -> Preview:
    fields = {
        "type": "render",
        "folder": "{project_path}/Review/{session}",
        "file_name": "{project_code}_v{version:02}.{ext}",
        "storage_root": "primary",
        **changes,
    }
    with transaction(write=False) as db:
        return preview_path_template(TemplateDraft(**fields), load_samples(db))


def test_preview_fills_the_whole_path(client: TestClient) -> None:
    result = _preview()
    assert result.folder == "Projects/WAH-001/Review/S01"
    assert result.filename == "WAH-001_v01.mov"
    assert result.used["session"] == "S01"
    assert result.problems == []
    assert result.warnings == []


def test_preview_explains_mistakes(client: TestClient) -> None:
    result = _preview(folder="Review/{sesion}/{version}", file_name="cut.mov")
    assert any("Not a token: {sesion}" in p for p in result.problems)
    assert any("{version} can only go in the file name" in p for p in result.problems)
    assert any("same name" in w for w in result.warnings)


def test_preview_warns_what_would_stop_a_copy(client: TestClient) -> None:
    result = _preview(type="copy", folder="Stills/{clip}", file_name="")
    assert any("start with {project_path}/" in w for w in result.warnings)
    assert any("Copied files have no {clip}" in w for w in result.warnings)
    assert result.problems == []


def test_list_page_shows_tokens_and_examples(admin: TestClient) -> None:
    page = admin.get(PAGE).text
    assert 'id="tokens"' in page
    assert "{project_path}" in page
    assert "{name}" not in page
    assert "Projects/WAH-001/Footage/D01/A/A001" in page  # the seeded ocf path template's example


def test_preview_button_does_not_save(admin: TestClient) -> None:
    form = {
        "intent": "preview",
        "key": "stills",
        "label": "Stills",
        "type": "copy",
        "asset_type": "",
        "folder": "{project_path}/Stills/{camera}",
        "storage_root": "primary",
    }
    shown = post_form(admin, PAGE, PAGE, form)
    assert "Preview only: nothing was saved." in shown.text
    assert "Projects/WAH-001/Stills/A" in shown.text
    assert ">stills<" not in admin.get(PAGE).text
