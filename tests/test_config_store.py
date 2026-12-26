"""Config rows: a body that doesn't fit its kind can't be saved, however it is written."""

from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import FileTypeList, PathTemplate, PathType
from wah_server.services import config_store

GOOD = {"label": "Finals", "type": "folder", "folder": "Finals"}


@pytest.mark.parametrize(
    "bad",
    [
        {"label": "Finals", "type": "folder"},
        {**GOOD, "folder": "/Volumes/X"},
        {**GOOD, "type": "planet"},
        {**GOOD, "folder_tmplate": "typo"},
    ],
)
def test_an_invalid_new_body_is_refused(bad: dict[str, Any]) -> None:
    with transaction(write=True) as db:
        with pytest.raises(AppError) as refused:
            config_store.add(db, PathTemplate, "finals", bad)
        assert refused.value.status == 422
    with transaction(write=False) as db:
        assert config_store.find(db, PathTemplate, "finals") is None


def test_an_invalid_change_keeps_the_saved_body() -> None:
    with transaction(write=True) as db:
        row = config_store.add(db, PathTemplate, "finals", GOOD)
        with pytest.raises(AppError):
            config_store.change(db, row, {"file_name": "{clip}.mov"})
        with pytest.raises(ValidationError):
            row.body = {"nonsense": True}
        with pytest.raises(AttributeError):
            row.folder = "Elsewhere"
    with transaction(write=False) as db:
        saved = config_store.find(db, PathTemplate, "finals")
        assert saved is not None
        assert (saved.folder, saved.type, saved.version) == ("Finals", PathType.FOLDER, 1)


def test_kinds_share_the_table_but_not_their_keys() -> None:
    with transaction(write=True) as db:
        config_store.add(db, PathTemplate, "video", GOOD)
        assert config_store.find(db, FileTypeList, "video") is not None
        assert {type(row) for row in db.scalars(select(PathTemplate))} == {PathTemplate}
