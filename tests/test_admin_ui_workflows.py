"""The admin pages for workflows and automatic tags: add, edit the rows, try, archive."""

import html
import re

import pytest
from fastapi.testclient import TestClient

from tests.conftest import PASSWORD
from tests.offload_helpers import RED_CARD, Setup, make_setup, register
from tests.ui_helpers import post_form, ui_login

H = dict[str, str]
LIST = "/admin/workflows"
AUTOMATIC = "/admin/automatic-tags"


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    setup = make_setup(client, admin_headers)
    assert ui_login(client, "pat", PASSWORD).status_code == 303
    return setup


def _saved(client: TestClient, setup: Setup, key: str) -> dict:
    listed = client.get("/api/v1/workflows", headers=setup.producer).json()
    return next(w for w in listed if w["key"] == key)


def _row(name: str, order: int, **fields: str) -> dict[str, str]:
    """A table row as the form sends it; `match_path` is the field `match-path`."""
    cells = {f"{name}-{field.replace('_', '-', 1)}": value for field, value in fields.items()}
    return {f"{name}-order": str(order), **cells}


def test_add_edit_and_archive_a_workflow(client: TestClient, setup: Setup) -> None:
    added = post_form(client, LIST, LIST, {"key": "podcast", "label": "Podcast", "project": ""})
    assert (added.status_code, "Now fill in its steps" in added.text) == (200, True)
    workflow = _saved(client, setup, "podcast")
    assert workflow["steps"] == [{"type": "tag", "rows": []}, {"type": "copy", "rows": []}]
    page = f"{LIST}/{workflow['uuid']}"
    edit = {
        "label": "Podcast day",
        "destinations": "NAS, Shuttle 1",
        "verify_mode": workflow["verify_mode"],
        "version": str(workflow["version"]),
        "filter-match-path": "Card/**",
        **_row("tag-0", 2, match_path="**/*.wav", tag="ocf"),
        **_row("tag-1", 1, match_role="still", tag="-"),
        **_row("tag-2", 3, tag=""),
        **_row("copy-0", 1, match_asset_type="ocf", to="ocf", keep="together"),
        **_row("copy-1", 2, match_path="Docs/**", to="-", keep="all"),
    }
    saved = post_form(client, page, page, edit)
    assert (saved.status_code, "Saved." in saved.text) == (200, True)
    after = _saved(client, setup, "podcast")
    tags, copies = (step["rows"] for step in after["steps"])
    assert [r["skip"] for r in tags] == [True, False], "by number, no blank row"
    assert [(r["path_template"], r["keep"], r["in_place"]) for r in copies] == [
        ("ocf", "together", False),
        (None, "all", True),
    ]
    assert (after["filter"]["path"], after["destinations"]) == ("Card/**", ["NAS", "Shuttle 1"])

    wrong = {**edit, "version": str(after["version"]), "tag-0-tag": ""}
    refused = post_form(client, page, page, wrong)
    assert refused.status_code == 422
    assert "Tag table, row 2: choose what to do." in refused.text
    assert "**/*.wav" in refused.text, "what was typed stays"

    archive = {"version": str(after["version"])}
    assert "Archived." in post_form(client, page, f"{page}/archive", archive).text


def test_trying_a_workflow_on_files(client: TestClient, setup: Setup) -> None:
    page = f"{LIST}/{setup.workflow['uuid']}"
    files = "\n".join([*(path for path, _ in RED_CARD), "Docs/plan.xyz"])
    pasted = {"project": setup.project["uuid"], "paths": files}
    tried = post_form(client, page, f"{page}/try", pasted)
    assert tried.status_code == 200
    assert "Footage/D03/A/A001/SOUND/T001.WAV" in html.unescape(tried.text)
    assert "needs a tag" in tried.text

    offload = register(client, setup)["offload"]
    tried = post_form(client, page, f"{page}/try", {"offload": offload["uuid"]})
    assert "Footage/D03/A/A001/SOUND/T001.WAV" in tried.text
    assert post_form(client, page, f"{page}/try", {}).status_code == 422

    empty = post_form(client, LIST, LIST, {"key": "empty", "label": "Empty", "project": ""})
    assert empty.status_code == 200
    page = f"{LIST}/{_saved(client, setup, 'empty')['uuid']}"
    tried = post_form(client, page, f"{page}/try", pasted)
    assert "Tags without a path: <strong>ocf</strong>" in tried.text


def test_editing_the_automatic_tags(client: TestClient, setup: Setup) -> None:
    shown = client.get(AUTOMATIC).text
    version = re.search(r'name="version" value="(\d+)"', shown)
    assert version is not None
    form = {
        "version": version.group(1),
        **_row("tag-0", 2, match_role="sidecar", match_asset_type="ocf", tag="ocf_sidecar"),
        **_row("tag-1", 1, match_path="**/*.mov", tag="ocf"),
    }
    assert "Saved." in post_form(client, AUTOMATIC, AUTOMATIC, form).text
    url = "/api/v1/settings/automatic-tags"
    rows = client.get(url, headers=setup.producer).json()["rows"]
    assert [r["asset_type"] for r in rows] == ["ocf", "ocf_sidecar"]
    assert post_form(client, AUTOMATIC, AUTOMATIC, form).status_code == 409, "an old version"
