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

    AMOCRM_AMO_SUBDOMAIN: str = ""
    AMOCRM_AMO_ACCESS_TOKEN: str = ""
    AMOCRM_KOMMO_SUBDOMAIN: str = ""
    AMOCRM_KOMMO_ACCESS_TOKEN: str = ""
    AMOCRM_SYNC_START_DATE: date = date(2026, 1, 1)
    AMOCRM_DEV_HISTORY_MONTHS: int = 2
    AMOCRM_SYNC_LOOKBACK_HOURS: int = 6
    AMOCRM_RPS: float = 7.0
    AMOCRM_RATE_BURST: float = 10.0
    AMOCRM_PIPELINE_INFLIGHT: int = 3
    AMOCRM_UPSERT_EVERY_PAGES: int = 5
    AMOCRM_CURSOR_EVERY_PAGES: int = 5
    AMOCRM_CLEANUP_DELETED_MAX_PAGES: int = 40

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"


@lru_cache
def get_settings() -> ConnectorSettings:
    return ConnectorSettings()


settings = get_settings()
