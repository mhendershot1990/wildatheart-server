"""Path profile help: token list, sample preview, and the {name} → {title} migration."""

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.conftest import make_user
from tests.ui_helpers import post_form, ui_login
from wah_server.db.engine import transaction
from wah_server.db.migrate import alembic_config
from wah_server.models import Role
from wah_server.services.path_preview import Preview, ProfileDraft, load_samples, preview_profile

PAGE = "/admin/path-profiles"


@pytest.fixture
def admin(client: TestClient) -> TestClient:
    make_user("root", Role.ADMIN)
    assert ui_login(client, "root").status_code == 303
    return client


def _preview(**changes: str) -> Preview:
    fields = {
        "key": "review",
        "folder_template": "Review/{session}",
        "filename_template": "{project_code}_v{version}.{ext}",
        "storage_root": "primary",
        "scope": "project",
        "app": "resolve",
        **changes,
    }
    with transaction(write=False) as db:
        return preview_profile(ProfileDraft(**fields, version_padding=2), load_samples(db))


def test_preview_fills_the_whole_path(client: TestClient) -> None:
    result = _preview()
    assert result.project_folder == "Projects/WAH-001"
    assert result.folder == "Review/S01"
    assert result.filename == "WAH-001_v01.mov"
    assert result.used["session"] == "S01"
    assert result.problems == []
    assert result.warnings == []


def test_preview_explains_mistakes(client: TestClient) -> None:
    result = _preview(folder_template="Review/{sesion}/{version}", filename_template="cut.mov")
    assert any("Not a token: {sesion}" in p for p in result.problems)
    assert any("{version} can only go in the file name" in p for p in result.problems)
    assert any("same name" in w for w in result.warnings)


def test_preview_warns_about_offload_tokens(client: TestClient) -> None:
    result = _preview(app="launcher", folder_template="Stills/{clip}", filename_template="")
    assert result.warnings == ["Offloads don't know {clip}, so copying a card here will stop."]
    assert _preview(key="ocf", folder_template="{clip}", filename_template="").problems


def test_list_page_shows_tokens_and_examples(admin: TestClient) -> None:
    page = admin.get(PAGE).text
    assert 'id="tokens"' in page
    assert "{project_path}" in page
    assert "{name}" not in page
    assert "Projects/WAH-001/Footage/D01/A/A001" in page  # the seeded ocf profile's example


def test_preview_button_does_not_save(admin: TestClient) -> None:
    form = {
        "intent": "preview",
        "key": "stills",
        "label": "Stills",
        "asset_type": "",
        "folder_template": "Stills/{camera}",
        "version_padding": "3",
        "app": "any",
        "storage_root": "primary",
        "scope": "project",
    }
    shown = post_form(admin, PAGE, PAGE, form)
    assert "Preview only: nothing was saved." in shown.text
    assert "Stills/A" in shown.text
    assert ">stills<" not in admin.get(PAGE).text


def test_migration_rewrites_name_to_title(client: TestClient) -> None:
    config = alembic_config()
    command.downgrade(config, "a4d8e1b6c207")
    with transaction(write=True) as db:
        db.execute(
            text(
                "UPDATE path_profiles SET folder_template = 'Projects/{name}/{name:>3}'"
                " WHERE key = 'project_root' AND project_id IS NULL"
            )
        )
    command.upgrade(config, "head")
    with transaction(write=False) as db:
        template = db.scalar(
            text("SELECT folder_template FROM path_profiles WHERE key = 'project_root'")
        )
    assert template == "Projects/{title}/{title:>3}"
