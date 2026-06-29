"""Fix broken settings.py and test imports in snapshot packages."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SETTINGS_TEMPLATE = '''\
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
{fields}
    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"


@lru_cache
def get_settings() -> ConnectorSettings:
    return ConnectorSettings()


settings = get_settings()
'''

PACKAGE_FIELDS: dict[str, str] = {
    "amocrm": """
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
""",
    "finolog": """
    FINOLOG_API_URL: str = "https://api.finolog.ru/v1"
    FINOLOG_API_TOKEN: str = ""
    FINOLOG_BIZ_ID: str = ""
""",
    "cbr": """
    CBR_API_BASE_URL: str = "https://www.cbr-xml-daily.ru"
    FX_RATES_START_DATE: date = date(2024, 1, 1)
""",
    "metrika": """
    METRIKA_OAUTH_TOKEN: str = ""
    METRIKA_TIMEZONE: str = "Europe/Moscow"
    METRIKA_SYNC_START_DATE: date = date(2024, 1, 1)
    METRIKA_SYNC_LOOKBACK_DAYS: int = 3
    METRIKA_SYNC_CHUNK_DAYS: int = 30
    METRIKA_COUNTER_IDS: str = ""
    METRIKA_DEV_LOOKBACK_DAYS: int = 2
    METRIKA_SYNC_INCLUDE_TODAY: bool = False
""",
    "direct": """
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
""",
    "facebook_ads": """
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
""",
    "gads": """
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
""",
    "xads": """
    XADS_API_KEY: str = ""
    XADS_API_SECRET: str = ""
    XADS_ACCESS_TOKEN: str = ""
    XADS_ACCESS_TOKEN_SECRET: str = ""
    XADS_ACCOUNT_IDS: str = ""
    XADS_SYNC_START_DATE: date = date(2024, 1, 1)
    XADS_SYNC_LOOKBACK_DAYS: int = 3
    XADS_SYNC_CHUNK_DAYS: int = 30
    XADS_DEV_LOOKBACK_DAYS: int = 2
""",
    "linkedin": """
    LINKEDIN_OAUTH_TOKEN: str = ""
    LINKEDIN_SYNC_START_DATE: date = date(2024, 1, 1)
    LINKEDIN_SYNC_LOOKBACK_DAYS: int = 3
    LINKEDIN_SYNC_CHUNK_DAYS: int = 30
    LINKEDIN_AD_ACCOUNT_IDS: str = ""
    LINKEDIN_DEV_LOOKBACK_DAYS: int = 2
""",
    "vk_ads": """
    VK_ADS_ACCESS_TOKEN: str = ""
    VK_ADS_SYNC_START_DATE: date = date(2024, 1, 1)
    VK_ADS_SYNC_LOOKBACK_DAYS: int = 3
    VK_ADS_SYNC_CHUNK_DAYS: int = 30
    VK_ADS_ACCOUNT_IDS: str = ""
    VK_ADS_DEV_LOOKBACK_DAYS: int = 2
""",
    "gsheets": """
    GSHEETS_SERVICE_ACCOUNT_JSON: str = ""
    GSHEETS_SPREADSHEETS: str = ""
""",
}

MODULE_BY_DIR = {
    "amocrm": "ssp_amocrm",
    "finolog": "ssp_finolog",
    "cbr": "ssp_cbr",
    "metrika": "ssp_metrika",
    "direct": "ssp_direct",
    "facebook_ads": "ssp_facebook_ads",
    "gads": "ssp_gads",
    "xads": "ssp_xads",
    "linkedin": "ssp_linkedin",
    "vk_ads": "ssp_vk_ads",
    "gsheets": "ssp_gsheets",
}


def main() -> None:
    for pkg_dir, fields in PACKAGE_FIELDS.items():
        module = MODULE_BY_DIR[pkg_dir]
        settings_path = ROOT / "packages" / pkg_dir / "src" / module / "settings.py"
        settings_path.write_text(
            SETTINGS_TEMPLATE.format(fields=fields),
            encoding="utf-8",
        )

    for test_file in ROOT.glob("packages/*/tests/*.py"):
        text = test_file.read_text(encoding="utf-8")
        pkg_dir = test_file.parts[-3]
        module = MODULE_BY_DIR.get(pkg_dir, "")
        if module:
            text = text.replace(
                "from {settings_import} import settings",
                f"from {module}.settings import settings",
            )
        text = text.replace(
            "from ssp_cbr.reference.connector_client import",
            "from ssp_cbr.client import",
        )
        test_file.write_text(text, encoding="utf-8")

    print("Fixed settings and tests.")


if __name__ == "__main__":
    main()
