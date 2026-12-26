"""The admin pages for offload templates: add, edit the rules, try them, archive."""

import html

import pytest
from fastapi.testclient import TestClient

from tests.conftest import PASSWORD
from tests.offload_helpers import RED_CARD, Setup, make_setup, register
from tests.ui_helpers import post_form, ui_login

H = dict[str, str]
LIST = "/admin/offload-templates"


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    setup = make_setup(client, admin_headers)
    assert ui_login(client, "pat", PASSWORD).status_code == 303
    return setup


def _saved(client: TestClient, setup: Setup, key: str) -> dict:
    listed = client.get("/api/v1/offload-templates", headers=setup.producer).json()
    return next(t for t in listed if t["key"] == key)


def test_add_edit_and_archive_a_template(client: TestClient, setup: Setup) -> None:
    form = {"key": "podcast", "label": "Podcast", "layout": "sort", "project": ""}
    added = post_form(client, LIST, LIST, form)
    assert (added.status_code, "Now give it its rules" in added.text) == (200, True)
    template = _saved(client, setup, "podcast")
    page = f"{LIST}/{template['uuid']}"
    edit = {
        "label": "Podcast day",
        "layout": "rules",
        "destinations": "NAS, Shuttle 1",
        "verify_mode": template["verify_mode"],
        "version": str(template["version"]),
        "rows": "3",
        "rule-0-order": "2",
        "rule-0-match_glob": "**/*.wav",
        "rule-0-action": "copy",
        "rule-0-asset_type": "ocf",
        "rule-1-order": "1",
        "rule-1-match_role": "still",
        "rule-1-action": "skip",
        "rule-2-order": "3",
        "rule-2-action": "copy",
    }
    saved = post_form(client, page, page, edit)
    assert (saved.status_code, "Saved." in saved.text) == (200, True)
    after = _saved(client, setup, "podcast")
    assert [r["action"] for r in after["rules"]] == ["skip", "copy"], "by number, no blank row"
    assert (after["layout"], after["destinations"]) == ("rules", ["NAS", "Shuttle 1"])

    wrong = {**edit, "version": str(after["version"]), "rule-1-asset_type": "ocf"}
    refused = post_form(client, page, page, wrong)
    assert refused.status_code == 422
    assert "a skip rule has no asset type" in refused.text
    assert "**/*.wav" in refused.text, "what was typed stays"

    archive = {"version": str(after["version"])}
    archived = post_form(client, page, f"{page}/archive", archive)
    assert "Archived." in archived.text


def test_trying_a_template_on_files(client: TestClient, setup: Setup) -> None:
    page = f"{LIST}/{setup.template['uuid']}"
    files = "\n".join([*(path for path, _ in RED_CARD), "Docs/plan.xyz"])
    pasted = {"project": setup.project["uuid"], "paths": files}
    tried = post_form(client, page, f"{page}/try", pasted)
    assert tried.status_code == 200
    assert "Footage/D03/A/A001/SOUND/T001.WAV" in html.unescape(tried.text)

    offload = register(client, setup)["offload"]
    tried = post_form(client, page, f"{page}/try", {"offload": offload["uuid"]})
    assert "Footage/D03/A/A001/SOUND/T001.WAV" in tried.text
    assert post_form(client, page, f"{page}/try", {}).status_code == 422
