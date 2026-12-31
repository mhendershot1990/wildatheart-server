"""Loading schema.yml: both studios' files, and what is refused."""

from pathlib import Path

import pytest

from wah_server.auth.principal import Actor
from wah_server.cli import main
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.services.catalog.schema_store import current_schema, load_schema

SCHEMAS = Path(__file__).parents[1] / "examples" / "schema"
EVENTS = (SCHEMAS / "events-studio.yml").read_text(encoding="utf-8")


def load(text: str) -> None:
    with transaction(write=True) as db:
        load_schema(db, Actor.system("test"), text)


@pytest.mark.parametrize("name", ["events-studio.yml", "episodic-test.yml"])
def test_both_studios_load(name: str) -> None:
    assert main(["schema", "load", str(SCHEMAS / name)]) == 0
    with transaction(write=False) as db:
        assert current_schema(db).types


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("belongs_to: [program]", "belongs_to: [progam]", "'progam', which isn't a type"),
        ("fields: [day, session, camera, roll]", "fields: [day, sesion]", "'sesion' isn't in"),
        ("ORIGINALS/{day}/{session?}/{roll}", "ORIGINALS/{dya}", "{dya} isn't one of its fields"),
        ("{parent.folder}/REVIEW", "REVIEW", "must be inside what it belongs to"),
        ("location: video_server", "location: vido_server", "no location 'vido_server'"),
        ("made_from: [edit]", "mad_from: [edit]", "mad_from"),
        ("types:\n", "types: [\n", "isn't valid YAML"),
    ],
)
def test_mistakes_are_named_and_nothing_loads(old: str, new: str, message: str) -> None:
    with pytest.raises(AppError, match="mistakes") as caught:
        load(EVENTS.replace(old, new))
    assert message in caught.value.message
    with transaction(write=False) as db, pytest.raises(AppError, match="No schema"):
        current_schema(db)
