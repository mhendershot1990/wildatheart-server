"""Settings, read from environment variables (WAH_*) and the .env file."""

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="WAH_",
        env_file=os.environ.get("WAH_ENV_FILE", ".env"),
        extra="ignore",
    )

    env: Literal["development", "production"] = "development"
    db_path: Path = Path("var/wah.db")
    backup_dir: Path = Path("var/backups")
    backup_staging_dir: Path = Path("var/backup-staging")
    session_ttl_hours: int = 12
    session_max_days: int = 7
    service_user: str | None = None
    min_client_version: str = "0.1.0"
    max_body_bytes: int = 1_000_000
    # Manifest, transfer-log and clip-metadata pages (2,000 lines each).
    max_upload_bytes: int = 10_000_000
    # Offload watchdog period in seconds; 0 turns the background loop off (tests).
    watchdog_interval_s: int = 60

    @property
    def data_dir(self) -> Path:
        return self.db_path.parent

    @property
    def backup_state_path(self) -> Path:
        return self.data_dir / "backup-state.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()
