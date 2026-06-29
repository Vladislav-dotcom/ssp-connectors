"""Environment settings for reference connector (pydantic-settings)."""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from typing import Literal

from pydantic import computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConnectorSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: Literal["development", "production"] = "development"

    FACEBOOK_ADS_ACCESS_TOKEN: str = ""
    FACEBOOK_SYNC_START_DATE: date = date(2026, 1, 1)
    FACEBOOK_DEV_LOOKBACK_DAYS: int = 2
    FACEBOOK_SYNC_LOOKBACK_DAYS: int = 3
    FACEBOOK_SYNC_CHUNK_DAYS: int = 7
    FACEBOOK_ADS_API_VERSION: str = "v21.0"
    FACEBOOK_THROTTLE_SOFT_PCT: int = 75
    FACEBOOK_THROTTLE_HARD_PCT: int = 95
    FACEBOOK_MAX_RETRIES_RATE: int = 20
    FACEBOOK_MAX_RETRIES_HTTP: int = 4
    FACEBOOK_ACCOUNT_NAME_FILTER: str = "AW"
    FACEBOOK_SYNC_INCLUDE_TODAY: bool = False

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"


@lru_cache
def get_settings() -> ConnectorSettings:
    return ConnectorSettings()


settings = get_settings()
