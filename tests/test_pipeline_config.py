"""Pipeline config export/import: idempotent by key, dry run, archive-missing, CLI, API."""

import copy
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from wah_server.auth.principal import Actor
from wah_server.cli import main
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import Role
from wah_server.schemas.pipeline import PipelineConfig
from wah_server.services.pipeline_config.export import export_dict
from wah_server.services.pipeline_config.importer import run_import

H = dict[str, str]
ACTOR = Actor.system("test")
SMALL = {
    "asset_types": [{"key": "graphics", "label": "Graphics"}],
    "storage_roots": [{"key": "lucid", "label": "LucidLink"}],
    "project_fields": [
        {
            "key": "program",
            "label": "Program",
            "field_type": "choice",
            "options": [{"value": "CAP", "label": "Cap", "attributes": {"category": "02_X"}}],
        }
    ],
    "path_templates": [
        {
            "key": "graphics",
            "label": "Graphics",
            "type": "copy",
            "folder": "{project_path}/{program.category}/GRAPHICS",
        }
    ],
    "workflows": [
        {
            "key": "old_drive",
            "label": "Old drive",
            "steps": [
                {
                    "type": "tag",
                    "rows": [{"match": {"role": "still"}, "asset_type": "graphics"}],
                },
                {
                    "type": "copy",
                    "rows": [{"match": {"asset_type": "graphics"}, "path_templates": ["graphics"]}],
                },
            ],
        }
    ],
    "settings": {
        "automatic_tags": [{"match": {"card_format": "red"}, "asset_type": "ocf"}],
    },
}


def _import(data: dict, *, dry_run: bool = False, archive: bool = False) -> list[str]:
    config = PipelineConfig.model_validate(data)
    return run_import(ACTOR, config, dry_run=dry_run, archive=archive)


def _exported() -> dict:
    with transaction(write=False) as db:
        return export_dict(db)


def test_export_of_a_fresh_database_reimports_as_no_change() -> None:
    exported = _exported()
    assert [t["key"] for t in exported["asset_types"]] == ["ocf", "proxy"]
    assert [r["key"] for r in exported["storage_roots"]] == ["primary"]
    assert [p["key"] for p in exported["path_templates"]] == ["ocf", "project_root", "proxy"]
    assert _import(exported) == []


def test_import_is_idempotent_and_dry_run_changes_nothing() -> None:
    before = _exported()
    planned = _import(SMALL, dry_run=True)
    assert "create asset_type graphics" in planned
    assert "create project_field_option program.CAP" in planned
    assert "create workflow old_drive" in planned
    assert "update app_setting automatic_tags: 1 rows" in planned
    assert _exported() == before, "a dry run rolls back"
    assert _import(SMALL) == planned, "the dry run reported exactly what happened"
    assert _import(SMALL) == []


def test_updates_restores_and_archive_missing() -> None:
    _import(SMALL)
    changed = copy.deepcopy(SMALL)
    changed["path_templates"][0]["folder"] = "{project_path}/GFX"
    changed["project_fields"][0]["options"][0]["attributes"] = {"category": "03_Y"}
    lines = _import(changed)
    assert lines == [
        "update project_field_option program.CAP: attributes {'category': '02_X'} → "
        "{'category': '03_Y'}",
        "update path_template graphics: folder '{project_path}/{program.category}/GRAPHICS' → "
        "'{project_path}/GFX'",
    ]
    lean = {**changed, "asset_types": [], "workflows": []}
    assert _import(lean) == [], "leaving things out archives nothing by default"
    archived = _import(lean, archive=True)
    assert "archive asset_type graphics" in archived
    assert "archive workflow old_drive" in archived
    assert "archive path_template ocf" in archived
    kept = {"asset_type ocf", "storage_root primary", "path_template project_root"}
    assert not {f"archive {name}" for name in kept} & set(archived)
    assert "restore asset_type graphics" in _import(changed)


def test_immutable_changes_are_refused() -> None:
    _import(SMALL)
    retyped = copy.deepcopy(SMALL)
    retyped["project_fields"][0]["field_type"] = "text"
    retyped["project_fields"][0]["options"] = []
    with pytest.raises(AppError) as refused:
        _import(retyped)
    assert refused.value.code == "immutable_in_import"


def test_bad_files_are_rejected_before_anything_runs() -> None:
    duplicated = {"asset_types": [{"key": "a1", "label": "A"}, {"key": "a1", "label": "B"}]}
    with pytest.raises(ValueError, match="duplicate"):
        PipelineConfig.model_validate(duplicated)
    unknown_var = copy.deepcopy(SMALL)
    unknown_var["path_templates"][0]["folder"] = "{program.nope}"
    with pytest.raises(AppError) as error:
        _import(unknown_var)
    assert error.value.code == "invalid_template"
    assert [t["key"] for t in _exported()["asset_types"]] == ["ocf", "proxy"], "all or nothing"


def test_cli_export_and_import(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config_file = tmp_path / "pipeline.yaml"
    config_file.write_text(yaml.safe_dump(SMALL), encoding="utf-8")
    assert main(["pipeline", "import", str(config_file), "--dry-run"]) == 0
    assert "Dry run:" in capsys.readouterr().out
    assert main(["pipeline", "import", str(config_file)]) == 0
    assert main(["pipeline", "import", str(config_file)]) == 0
    assert capsys.readouterr().out.endswith("No changes.\n")
    assert main(["pipeline", "export"]) == 0
    exported = yaml.safe_load(capsys.readouterr().out)
    assert "graphics" in [t["key"] for t in exported["asset_types"]]
    config_file.write_text("asset_types: [", encoding="utf-8")
    assert main(["pipeline", "import", str(config_file)]) == 1


def test_api_is_admin_only(client: TestClient, admin_headers: H) -> None:
    make_user("pat", Role.PRODUCER)
    producer = login(client, "pat")
    assert client.get("/api/v1/admin/pipeline/export", headers=producer).status_code == 403
    exported = client.get("/api/v1/admin/pipeline/export", headers=admin_headers).json()
    assert exported["version"] == 1
    as_yaml = client.get("/api/v1/admin/pipeline/export.yaml", headers=admin_headers)
    assert as_yaml.headers["content-type"].startswith("application/yaml")
    dry = client.post(
        "/api/v1/admin/pipeline/import?dry_run=true", json=SMALL, headers=admin_headers
    ).json()
    assert dry["dry_run"] is True and "create asset_type graphics" in dry["changes"]
    real = client.post(
        "/api/v1/admin/pipeline/import.yaml",
        content=yaml.safe_dump(SMALL),
        headers=admin_headers,
    ).json()
    assert real["changes"] == dry["changes"]
    audit = client.get("/api/v1/admin/audit?action=pipeline.import", headers=admin_headers).json()
    assert len(audit["items"]) == 1, "the dry run left no audit row"
