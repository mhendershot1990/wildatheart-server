"""Changing schema.yml once there are assets."""

from typing import Any

import pytest

from tests.catalog_helpers import EVENTS, SCHEMAS, Studio, load
from tests.conftest import make_user
from wah_server.backup.manifest import read_manifest
from wah_server.cli import main
from wah_server.config import get_settings
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.services.catalog.schema_store import current_schema

NEW_REVIEW = EVENTS.replace('"{parent.folder}/REVIEW"', '"{parent.folder}/CUTS"')


def refusal(text: str) -> str:
    with pytest.raises(AppError) as caught:
        load(text)
    return caught.value.message


def test_a_new_project_follows_the_new_layout_though_its_program_has_a_folder(
    events: Studio,
) -> None:
    placed = EVENTS.replace(
        "paths:\n", "paths:\n  program:\n    location: video_server\n    folder: '{code}'\n"
    ).replace('"{category}/{parent.code}/', '"{parent.folder}/')
    load(placed)
    program = events.add("program", name="Retreats", fields={"code": "RET"})
    load(placed.replace("{date}_{code}", "{code}"))
    fields = {"category": "01_EVENTS", "date": "2026-03-14"}
    made = events.add("project", program["id"], name="Camp", fields=fields)
    assert made["folder"] == "RET/2026/RET_Camp"


def test_a_project_keeps_the_layout_it_started_with(
    events: Studio, project: dict[str, Any]
) -> None:
    events.reserve("review", project["id"], "Trailer", "e.mov")
    assert load(EVENTS) == [], "loading the same file changes nothing"
    changes = load(NEW_REVIEW)
    assert changes == [
        f"paths: 'review' changes (1 assets), new ones go to e.g. {project['folder']}/CUTS"
    ]
    kept = events.reserve("review", project["id"], "Trailer", "e.mov").json()
    assert "/REVIEW/" in kept["files"][0]["path"]
    fields = {"category": "01_EVENTS"}
    fresh = events.add("project", project["belongs_to"], name="Camp", fields=fields)
    new = events.reserve("review", fresh["id"], "Trailer", "e.mov").json()
    assert "/CUTS/" in new["files"][0]["path"]


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("choices: [01_EVENTS, 02_PODCASTS]", "choices: [02_PODCASTS]", "1 assets have a 'cat"),
        ("  video_server: {label: Video server}", "  nas: {label: NAS}", "'video_server' can't"),
        ("[code, category, date]", "[code, date]", "'category' the new schema doesn't allow"),
        ("    label: Program\n", "    label: Program\n    belongs_to: [library]\n", "don't belong"),
    ],
)
def test_what_is_in_use_stays(
    events: Studio, project: dict[str, Any], old: str, new: str, message: str
) -> None:
    text = EVENTS.replace(old, new).replace("location: video_server", "location: nas")
    if "nas:" not in new:
        text = EVENTS.replace(old, new)
    if "[code, date]" in new:
        text = (
            text.replace("    required: [category]\n", "")
            .replace("{category}/", "")
            .replace("    - when: {category: 02_PODCASTS}\n      location", "    - location")
        )
    assert message in refusal(text)


def test_a_rule_that_assets_break_is_refused(events: Studio, project: dict[str, Any]) -> None:
    for name in ("Logos", "logos"):
        events.add("library", name=name)
    stricter = EVENTS.replace("    label: Asset library\n", "    label: L\n    unique: [name]\n")
    assert "would be the same" in refusal(stricter)


def test_a_role_someone_has_stays(events: Studio) -> None:
    make_user("ed", "editor")
    text = EVENTS.replace("  editor:", "  cutter:").replace("create: editor", "create: cutter")
    assert "ed still has the role 'editor'" in refusal(text)
    with pytest.raises(AppError, match="no role 'producer'"):
        make_user("pat", "producer")


def test_the_command_shows_changes_and_backs_up_first(capsys: pytest.CaptureFixture[str]) -> None:
    file = str(SCHEMAS / "events-studio.yml")
    assert main(["schema", "check", file]) == 0
    assert "the first schema" in capsys.readouterr().out
    with transaction(write=False) as db, pytest.raises(AppError, match="No schema"):
        current_schema(db)
    assert main(["schema", "load", file]) == 0
    assert len(read_manifest(get_settings().backup_dir)) == 1
    assert main(["schema", "load", file]) == 0
    assert "No changes" in capsys.readouterr().out
    assert len(read_manifest(get_settings().backup_dir)) == 1
