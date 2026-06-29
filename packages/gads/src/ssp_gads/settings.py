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

    GADS_DEVELOPER_TOKEN: str = ""
    GADS_OAUTH_CLIENT_ID: str = ""
    GADS_OAUTH_CLIENT_SECRET: str = ""
    GADS_OAUTH_REFRESH_TOKEN: str = ""
    GADS_LOGIN_CUSTOMER_ID: str = ""
    GADS_CUSTOMER_IDS: str = ""
    GADS_SYNC_START_DATE: date = date(2024, 1, 1)
    GADS_SYNC_LOOKBACK_DAYS: int = 3
    GADS_SYNC_CHUNK_DAYS: int = 30
    GADS_DEV_LOOKBACK_DAYS: int = 2
    GADS_SYNC_INCLUDE_TODAY: bool = False

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"


@lru_cache
def get_settings() -> ConnectorSettings:
    return ConnectorSettings()


settings = get_settings()
