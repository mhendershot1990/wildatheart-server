"""The pipeline config as YAML text, for the CLI and the admin API."""

import yaml
from pydantic import ValidationError
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.schemas.pipeline import PipelineConfig
from wah_server.services.pipeline_config.export import export_dict

HEADER = "# wah-server pipeline config. Import: wah-server pipeline import <file> [--dry-run]\n"


def export_yaml(db: Session) -> str:
    """The current config as a YAML document."""
    body = yaml.safe_dump(export_dict(db), sort_keys=False, allow_unicode=True)
    return HEADER + body


def parse_yaml(text: str) -> PipelineConfig:
    """A config from YAML text; 422 with readable messages if it doesn't validate."""
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as error:
        raise AppError(422, "invalid_yaml", f"Not valid YAML: {error}") from error
    try:
        return PipelineConfig.model_validate(data)
    except ValidationError as error:
        problems = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()]
        raise AppError(422, "validation_failed", "; ".join(problems)) from error
