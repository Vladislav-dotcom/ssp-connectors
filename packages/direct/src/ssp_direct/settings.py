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

    DIRECT_OAUTH_TOKEN: str = ""
    DIRECT_SYNC_START_DATE: date = date(2026, 1, 1)
    DIRECT_DEV_LOOKBACK_DAYS: int = 2
    DIRECT_SYNC_LOOKBACK_DAYS: int = 3
    DIRECT_SYNC_CHUNK_DAYS: int = 7
    DIRECT_CLIENT_LOGIN: str = ""
    DIRECT_SYNC_INCLUDE_TODAY: bool = False
    DIRECT_METRIKA_GOAL_DEFAULT: str = ""
    DIRECT_METRIKA_GOAL_WEBINAR: str = "483868034"
    DIRECT_METRIKA_GOAL_FOREIGN: str = "470270970"
    DIRECT_CAMPAIGN_GOAL_MAP: str = ""
    DIRECT_FOREIGN_CAMPAIGN_MARKERS: str = "[foreign],снг"
    DIRECT_WEBINAR_CAMPAIGN_MARKERS: str = "вебинар,webinar"
    DIRECT_METRIKA_ATTRIBUTION_MODEL: str = "LYDC"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"


@lru_cache
def get_settings() -> ConnectorSettings:
    return ConnectorSettings()


settings = get_settings()
