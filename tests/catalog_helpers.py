"""Two made-up studios for the generic asset system's tests."""

from pathlib import Path
from typing import Any
from uuid import uuid7

import pytest
from fastapi.testclient import TestClient

from wah_server.auth.principal import Actor
from wah_server.db.engine import transaction
from wah_server.services.catalog.schema_load import load_schema

SCHEMAS = Path(__file__).parents[1] / "examples" / "schema"
EVENTS = (SCHEMAS / "events-studio.yml").read_text(encoding="utf-8")


def load(text: str) -> list[str]:
    with transaction(write=True) as db:
        return load_schema(db, Actor.system("test"), text).lines


class Studio:
    """A signed-in Mac that has the studio's drives."""

    def __init__(self, client: TestClient, headers: dict[str, str]) -> None:
        self.client, self.headers = client, headers

    def post(self, path: str, body: dict[str, Any]) -> Any:
        return self.client.post(f"/api/v2/{path}", json=body, headers=self.headers)

    def patch(self, asset: dict[str, Any], **change: Any) -> Any:
        headers = self.headers | {"If-Match": str(asset["version"])}
        return self.client.patch(f"/api/v2/assets/{asset['id']}", json=change, headers=headers)

    def get(self, path: str, **params: str) -> Any:
        response = self.client.get(f"/api/v2/{path}", params=params, headers=self.headers)
        assert response.status_code == 200, response.text
        return response.json()

    def remove(self, asset: dict[str, Any]) -> Any:
        return self.client.delete(f"/api/v2/assets/{asset['id']}", headers=self.headers)

    def reserve(self, type_key: str, home: str, name: str, *files: str, **body: Any) -> Any:
        ask = {"id": str(uuid7()), "type": type_key, "belongs_to": home, "name": name}
        return self.post("reserve", {**ask, "file_names": files, **body})

    def add(self, type_key: str, home: str | None = None, **body: Any) -> dict[str, Any]:
        response = self.post(
            "assets", {"id": str(uuid7()), "type": type_key, "belongs_to": home, **body}
        )
        assert response.status_code == 201, response.text
        return response.json()


def studio(client: TestClient, headers: dict[str, str], schema: str, drive: str) -> Studio:
    load((SCHEMAS / schema).read_text(encoding="utf-8"))
    body = {"hostname": "mac", "display_name": "Mac", "os": "macos", "mounts": {drive: "/V/Drive"}}
    station = client.post("/api/v1/admin/workstations", json=body, headers=headers)
    assert station.status_code == 201, station.text
    return Studio(client, headers | {"X-WAH-Workstation": station.json()["uuid"]})


@pytest.fixture
def events(client: TestClient, admin_headers: dict[str, str]) -> Studio:
    return studio(client, admin_headers, "events-studio.yml", "video_server")


@pytest.fixture
def project(events: Studio) -> dict[str, Any]:
    program = events.add("program", name="Retreats", fields={"code": "RET"})
    fields = {"category": "01_EVENTS", "date": "2026-03-14"}
    return events.add("project", program["id"], name="Men's Retreat", fields=fields)
