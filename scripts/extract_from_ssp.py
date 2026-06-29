#!/usr/bin/env python3
"""One-time extraction of connectors from SSP_dashboard into ssp-connectors packages."""

from __future__ import annotations

import re
import shutil
import textwrap
from pathlib import Path

SSP_ROOT = Path(__file__).resolve().parents[2] / "SSP_dashboard"
SSP_BACKEND = SSP_ROOT / "backend"
SSP_CONNECTORS = SSP_BACKEND / "app" / "connectors"
SSP_MODELS = SSP_BACKEND / "app" / "db" / "models"
SSP_TESTS = SSP_BACKEND / "tests" / "unit"
OUT_ROOT = Path(__file__).resolve().parents[1]

COMMON_REPLACEMENTS: list[tuple[str, str]] = [
    (r"from app\.connectors\.base import", "from ssp_connector_core.base import"),
    (r"from app\.db\.base import Base\b", "from ssp_connector_core.db import Base"),
    (
        r"from app\.db\.base import async_session_factory",
        "from ssp_connector_core.db import async_session_factory",
    ),
    (
        r"from app\.db\.models\.sync_log import",
        "from ssp_connector_core.sync_models import",
    ),
    (
        r"from app\.services\.sync_lifecycle import",
        "from ssp_connector_core.sync_lifecycle import",
    ),
    (
        r"from app\.services\.sync_events import",
        "from ssp_connector_core.sync_events import",
    ),
    (
        r"from app\.services\.sync_context import",
        "from ssp_connector_core.sync_context import",
    ),
    (r"from app\.config import settings\b", "from {settings_import} import settings"),
]


def apply_replacements(content: str, extra: list[tuple[str, str]]) -> str:
    for pattern, repl in COMMON_REPLACEMENTS + extra:
        content = re.sub(pattern, repl, content)
    return content


def rewrite_models(content: str, module: str) -> str:
    content = content.replace("from app.db.base import Base", "from ssp_connector_core.db import Base")
    return content


def copy_file(
    src: Path,
    dst: Path,
    *,
    extra_replacements: list[tuple[str, str]] | None = None,
    settings_import: str = "",
) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    text = src.read_text(encoding="utf-8")
    reps = list(extra_replacements or [])
    if settings_import:
        reps.append(
            (
                r"from app\.config import settings\b",
                f"from {settings_import} import settings",
            )
        )
    text = apply_replacements(text, reps)
    if settings_import:
        text = text.replace("{settings_import}", settings_import)
    dst.write_text(text, encoding="utf-8")


def write_settings(path: Path, fields: str) -> None:
    body = textwrap.dedent(
        f'''\
        """Environment settings for reference connector (pydantic-settings)."""

        from __future__ import annotations

        from datetime import date
        from functools import lru_cache

        from pydantic_settings import BaseSettings, SettingsConfigDict


        class ConnectorSettings(BaseSettings):
            model_config = SettingsConfigDict(
                env_file=".env",
                env_file_encoding="utf-8",
                extra="ignore",
            )

        {fields}


        @lru_cache
        def get_settings() -> ConnectorSettings:
            return ConnectorSettings()


        settings = get_settings()
        '''
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def package_pyproject(name: str, module: str, deps: list[str]) -> str:
    dep_lines = "\n".join(f'    "{d}",' for d in deps)
    return textwrap.dedent(
        f'''\
        [project]
        name = "{name}"
        version = "0.1.0"
        description = "SSP connector snapshot — {name}"
        requires-python = ">=3.12"
        dependencies = [
            "ssp-connector-core",
            "httpx>=0.27",
        {dep_lines}
        ]

        [tool.uv.sources]
        ssp-connector-core = {{ workspace = true }}

        [build-system]
        requires = ["hatchling"]
        build-backend = "hatchling.build"

        [tool.hatch.build.targets.wheel]
        packages = ["src/{module}"]
        '''
    )


def extract_package(spec: dict) -> None:
    pkg_dir = OUT_ROOT / "packages" / spec["dir"]
    module = spec["module"]
    src_root = pkg_dir / "src" / module
    settings_import = f"{module}.settings"

    write_settings(src_root / "settings.py", spec.get("settings_fields", "pass"))

    extra_global = spec.get("import_replacements", [])
    for src_name, dst_rel in spec.get("files", {}).items():
        src = SSP_CONNECTORS / src_name
        dst = src_root / dst_rel
        copy_file(
            src,
            dst,
            extra_replacements=extra_global,
            settings_import=settings_import,
        )

    for src_rel, dst_rel in spec.get("extra_files", []):
        src = SSP_ROOT / src_rel if not str(src_rel).startswith("backend") else SSP_ROOT / src_rel
        if not src.exists():
            src = Path(src_rel)
        dst = src_root / dst_rel
        copy_file(
            src,
            dst,
            extra_replacements=extra_global,
            settings_import=settings_import,
        )

    ref_dir = src_root / "reference"
    if spec.get("connector_file"):
        copy_file(
            SSP_CONNECTORS / spec["connector_file"],
            ref_dir / "connector.py",
            extra_replacements=extra_global
            + [
                (
                    rf"from app\.connectors\.{spec['connector_prefix']}",
                    f"from {module}",
                ),
            ],
            settings_import=settings_import,
        )
        # Fix submodule imports after broad replace
        text = (ref_dir / "connector.py").read_text(encoding="utf-8")
        for suffix in ("client", "mapper", "uid", "reports", "conversion_goals"):
            text = text.replace(
                f"from {module}.{spec['connector_prefix']}_{suffix}",
                f"from {module}.{suffix}",
            )
            text = text.replace(
                f"from {module}.{spec['connector_prefix']}_client",
                f"from {module}.client",
            )
        text = re.sub(
            rf"from app\.db\.models\.{spec.get('models_module', spec['dir'])} import",
            f"from {module}.reference.models import",
            text,
        )
        for model_file in spec.get("model_files", [spec.get("models_module", spec["dir"])]):
            text = re.sub(
                rf"from app\.db\.models\.{model_file} import",
                f"from {module}.reference.models import",
                text,
            )
        (ref_dir / "connector.py").write_text(text, encoding="utf-8")

    models_out = ref_dir / "models.py"
    model_parts: list[str] = []
    for mf in spec.get("model_files", []):
        mp = SSP_MODELS / f"{mf}.py"
        if mp.exists():
            model_parts.append(rewrite_models(mp.read_text(encoding="utf-8"), module))
    if model_parts:
        models_out.write_text("\n\n".join(model_parts), encoding="utf-8")

    ref_dir.mkdir(parents=True, exist_ok=True)
    (ref_dir / "__init__.py").write_text(
        '"""Reference ORM models and connector — adapt in your project."""\n',
        encoding="utf-8",
    )

    (src_root / "__init__.py").write_text(
        f'"""{spec["title"]} connector snapshot."""\n',
        encoding="utf-8",
    )

    tests_dir = pkg_dir / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)
    for test_name in spec.get("tests", []):
        src_test = SSP_TESTS / test_name
        if not src_test.exists():
            continue
        text = src_test.read_text(encoding="utf-8")
        for old, new in spec.get("test_replacements", []):
            text = text.replace(old, new)
        text = apply_replacements(text, extra_global)
        text = text.replace("from app.connectors.", f"from {module}.")
        text = re.sub(
            rf"from {module}\.amocrm_",
            f"from {module}.",
            text,
        )
        for prefix in spec.get("connector_prefixes", [spec.get("connector_prefix", "")]):
            if prefix:
                text = text.replace(f"from {module}.{prefix}_", f"from {module}.")
        (tests_dir / test_name).write_text(text, encoding="utf-8")

    deps = spec.get("extra_deps", [])
    (pkg_dir / "pyproject.toml").write_text(
        package_pyproject(spec["pypi_name"], module, deps),
        encoding="utf-8",
    )

    readme = spec.get(
        "readme",
        f"# {spec['pypi_name']}\n\nSnapshot from SSP Dashboard. See repo `docs/INTEGRATION.md`.\n",
    )
    (pkg_dir / "README.md").write_text(readme, encoding="utf-8")


PACKAGES: list[dict] = [
    {
        "dir": "amocrm",
        "module": "ssp_amocrm",
        "pypi_name": "ssp-amocrm",
        "title": "amoCRM / Kommo",
        "connector_prefix": "amocrm",
        "connector_file": "amocrm.py",
        "models_module": "amocrm",
        "model_files": ["amocrm"],
        "files": {
            "amocrm_client.py": "client.py",
            "amocrm_mapper.py": "mapper.py",
            "amocrm_uid.py": "uid.py",
        },
        "extra_files": [
            ("backend/app/utils/utm_params.py", "utils/utm.py"),
        ],
        "import_replacements": [
            (r"from app\.connectors\.amocrm_uid import", f"from ssp_amocrm.uid import"),
            (r"from app\.utils\.utm_params import", "from ssp_amocrm.utils.utm import"),
        ],
        "settings_fields": textwrap.dedent(
            """\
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
            """
        ),
        "tests": [
            "test_amocrm_client.py",
            "test_amocrm_mapper.py",
            "test_amocrm_uid.py",
            "test_amocrm_status_uid.py",
        ],
        "test_replacements": [
            ("from app.connectors.amocrm_client", "from ssp_amocrm.client"),
            ("from app.connectors.amocrm_mapper", "from ssp_amocrm.mapper"),
            ("from app.connectors.amocrm_uid", "from ssp_amocrm.uid"),
            ("from app.connectors.amocrm import", "from ssp_amocrm.reference.connector import"),
        ],
    },
]

# Marketing / finance packages share similar structure
def _marketing_spec(
    dir_name: str,
    module: str,
    pypi: str,
    title: str,
    prefix: str,
    model_file: str,
    settings_fields: str,
    tests: list[str],
    extra_deps: list[str] | None = None,
    extra_files: list | None = None,
) -> dict:
    files = {
        f"{prefix}_client.py": "client.py",
        f"{prefix}_mapper.py": "mapper.py",
        f"{prefix}_reports.py": "reports.py",
    }
    if prefix == "direct":
        files["direct_conversion_goals.py"] = "conversion_goals.py"
    if prefix == "facebook_ads":
        files = {
            "facebook_ads_client.py": "client.py",
            "facebook_ads_mapper.py": "mapper.py",
            "facebook_ads_reports.py": "reports.py",
        }
    if prefix == "vk_ads":
        files = {
            "vk_ads_client.py": "client.py",
            "vk_ads_mapper.py": "mapper.py",
            "vk_ads_reports.py": "reports.py",
        }
    ir = [
        (rf"from app\.connectors\.{prefix}_client import", f"from {module}.client import"),
        (rf"from app\.connectors\.{prefix}_mapper import", f"from {module}.mapper import"),
        (rf"from app\.connectors\.{prefix}_reports import", f"from {module}.reports import"),
    ]
    if prefix == "direct":
        ir.append(
            (
                r"from app\.connectors\.direct_conversion_goals import",
                f"from {module}.conversion_goals import",
            )
        )
    if prefix == "facebook_ads":
        ir = [
            (r"from app\.connectors\.facebook_ads_client import", f"from {module}.client import"),
            (r"from app\.connectors\.facebook_ads_mapper import", f"from {module}.mapper import"),
            (r"from app\.connectors\.facebook_ads_reports import", f"from {module}.reports import"),
        ]
    if prefix == "vk_ads":
        ir = [
            (r"from app\.connectors\.vk_ads_client import", f"from {module}.client import"),
            (r"from app\.connectors\.vk_ads_mapper import", f"from {module}.mapper import"),
            (r"from app\.connectors\.vk_ads_reports import", f"from {module}.reports import"),
        ]
    conn_file = f"{prefix}.py"
    if prefix == "facebook_ads":
        conn_file = "facebook_ads.py"
    if prefix == "vk_ads":
        conn_file = "vk_ads.py"
    tr = [
        (f"from app.connectors.{prefix}_client", f"from {module}.client"),
        (f"from app.connectors.{prefix}_mapper", f"from {module}.mapper"),
        (f"from app.connectors.{prefix}_reports", f"from {module}.reports"),
    ]
    if prefix == "facebook_ads":
        tr = [
            ("from app.connectors.facebook_ads_client", f"from {module}.client"),
            ("from app.connectors.facebook_ads_mapper", f"from {module}.mapper"),
            ("from app.connectors.facebook_ads_reports", f"from {module}.reports"),
        ]
    if prefix == "vk_ads":
        tr = [
            ("from app.connectors.vk_ads_client", f"from {module}.client"),
            ("from app.connectors.vk_ads_mapper", f"from {module}.mapper"),
            ("from app.connectors.vk_ads_reports", f"from {module}.reports"),
        ]
    return {
        "dir": dir_name,
        "module": module,
        "pypi_name": pypi,
        "title": title,
        "connector_prefix": prefix,
        "connector_file": conn_file,
        "models_module": model_file,
        "model_files": [model_file],
        "files": files,
        "extra_files": extra_files or [],
        "import_replacements": ir,
        "settings_fields": settings_fields,
        "tests": tests,
        "test_replacements": tr,
        "extra_deps": extra_deps or [],
    }


PACKAGES.extend(
    [
        {
            "dir": "finolog",
            "module": "ssp_finolog",
            "pypi_name": "ssp-finolog",
            "title": "Finolog",
            "connector_prefix": "finolog",
            "connector_file": "finolog.py",
            "model_files": ["article", "transaction", "order", "finolog_account", "exchange_rate"],
            "files": {
                "finolog_client.py": "client.py",
                "finolog_mapper.py": "mapper.py",
            },
            "extra_files": [
                ("backend/app/utils/segment.py", "utils/segment.py"),
                ("backend/app/utils/order_category.py", "utils/order_category.py"),
                ("backend/app/services/fx_rates.py", "reference/fx_rates.py"),
            ],
            "import_replacements": [
                (r"from app\.connectors\.finolog_client import", "from ssp_finolog.client import"),
                (r"from app\.connectors\.finolog_mapper import", "from ssp_finolog.mapper import"),
                (r"from app\.connectors\.cbr_client import", "from ssp_cbr.client import"),
                (r"from app\.utils\.order_category import", "from ssp_finolog.utils.order_category import"),
                (r"from app\.utils\.segment import", "from ssp_finolog.utils.segment import"),
                (r"from app\.services\.fx_rates import", "from ssp_finolog.reference.fx_rates import"),
                (r"from app\.db\.models\.exchange_rate import", "from ssp_finolog.reference.models import"),
            ],
            "settings_fields": textwrap.dedent(
                """\
                FINOLOG_API_URL: str = "https://api.finolog.ru/v1"
                FINOLOG_API_TOKEN: str = ""
                FINOLOG_BIZ_ID: str = ""
                """
            ),
            "tests": [
                "test_finolog_client.py",
                "test_finolog_mapper.py",
                "test_finolog_connector.py",
            ],
            "test_replacements": [
                ("from app.connectors.finolog_client", "from ssp_finolog.client"),
                ("from app.connectors.finolog_mapper", "from ssp_finolog.mapper"),
                ("from app.connectors.finolog import", "from ssp_finolog.reference.connector import"),
            ],
            "extra_deps": [],
        },
        {
            "dir": "cbr",
            "module": "ssp_cbr",
            "pypi_name": "ssp-cbr",
            "title": "CBR exchange rates",
            "connector_prefix": "cbr",
            "connector_file": "cbr.py",
            "model_files": ["exchange_rate"],
            "files": {"cbr_client.py": "client.py"},
            "import_replacements": [
                (r"from app\.connectors\.cbr_client import", "from ssp_cbr.client import"),
            ],
            "settings_fields": "pass",
            "tests": ["test_cbr_client.py", "test_cbr_connector.py"],
            "test_replacements": [
                ("from app.connectors.cbr", "from ssp_cbr.reference.connector"),
                ("from app.connectors.cbr_client", "from ssp_cbr.client"),
            ],
        },
        _marketing_spec(
            "metrika",
            "ssp_metrika",
            "ssp-metrika",
            "Yandex Metrika",
            "metrika",
            "metrika",
            textwrap.dedent(
                """\
                METRIKA_OAUTH_TOKEN: str = ""
                METRIKA_TIMEZONE: str = "Europe/Moscow"
                METRIKA_SYNC_START_DATE: date = date(2024, 1, 1)
                METRIKA_SYNC_LOOKBACK_DAYS: int = 3
                METRIKA_SYNC_CHUNK_DAYS: int = 30
                METRIKA_COUNTER_IDS: str = ""
                """
            ),
            ["test_metrika_client.py", "test_metrika_mapper.py", "test_metrika_reports.py", "test_metrika_chunks.py"],
        ),
        _marketing_spec(
            "direct",
            "ssp_direct",
            "ssp-direct",
            "Yandex Direct",
            "direct",
            "direct",
            textwrap.dedent(
                """\
                DIRECT_OAUTH_TOKEN: str = ""
                DIRECT_SYNC_START_DATE: date = date(2024, 1, 1)
                DIRECT_SYNC_LOOKBACK_DAYS: int = 3
                DIRECT_SYNC_CHUNK_DAYS: int = 30
                DIRECT_CLIENT_LOGIN: str = ""
                DIRECT_CONVERSION_GOAL_IDS: str = ""
                """
            ),
            [
                "test_direct_client.py",
                "test_direct_mapper.py",
                "test_direct_reports.py",
                "test_direct_conversion_goals.py",
            ],
        ),
        _marketing_spec(
            "facebook_ads",
            "ssp_facebook_ads",
            "ssp-facebook-ads",
            "Meta Facebook Ads",
            "facebook_ads",
            "facebook_ads",
            textwrap.dedent(
                """\
                FACEBOOK_ADS_ACCESS_TOKEN: str = ""
                FACEBOOK_ADS_SYNC_START_DATE: date = date(2024, 1, 1)
                FACEBOOK_ADS_SYNC_LOOKBACK_DAYS: int = 3
                FACEBOOK_ADS_SYNC_CHUNK_DAYS: int = 30
                FACEBOOK_ADS_AD_ACCOUNT_IDS: str = ""
                """
            ),
            [
                "test_facebook_ads_client.py",
                "test_facebook_ads_mapper.py",
                "test_facebook_ads_reports.py",
            ],
        ),
        _marketing_spec(
            "gads",
            "ssp_gads",
            "ssp-gads",
            "Google Ads",
            "gads",
            "gads",
            textwrap.dedent(
                """\
                GADS_DEVELOPER_TOKEN: str = ""
                GADS_OAUTH_CLIENT_ID: str = ""
                GADS_OAUTH_CLIENT_SECRET: str = ""
                GADS_OAUTH_REFRESH_TOKEN: str = ""
                GADS_LOGIN_CUSTOMER_ID: str = ""
                GADS_CUSTOMER_IDS: str = ""
                GADS_SYNC_START_DATE: date = date(2024, 1, 1)
                GADS_SYNC_LOOKBACK_DAYS: int = 3
                GADS_SYNC_CHUNK_DAYS: int = 30
                """
            ),
            ["test_gads_client.py", "test_gads_mapper.py", "test_gads_reports.py"],
            extra_deps=["requests-oauthlib>=2.0"],
        ),
        _marketing_spec(
            "xads",
            "ssp_xads",
            "ssp-xads",
            "X Ads",
            "xads",
            "xads",
            textwrap.dedent(
                """\
                XADS_API_KEY: str = ""
                XADS_API_SECRET: str = ""
                XADS_ACCESS_TOKEN: str = ""
                XADS_ACCESS_TOKEN_SECRET: str = ""
                XADS_ACCOUNT_IDS: str = ""
                XADS_SYNC_START_DATE: date = date(2024, 1, 1)
                XADS_SYNC_LOOKBACK_DAYS: int = 3
                XADS_SYNC_CHUNK_DAYS: int = 30
                """
            ),
            ["test_xads_client.py", "test_xads_mapper.py", "test_xads_reports.py"],
            extra_deps=["requests-oauthlib>=2.0"],
        ),
        _marketing_spec(
            "linkedin",
            "ssp_linkedin",
            "ssp-linkedin",
            "LinkedIn Ads",
            "linkedin",
            "linkedin",
            textwrap.dedent(
                """\
                LINKEDIN_OAUTH_TOKEN: str = ""
                LINKEDIN_SYNC_START_DATE: date = date(2024, 1, 1)
                LINKEDIN_SYNC_LOOKBACK_DAYS: int = 3
                LINKEDIN_SYNC_CHUNK_DAYS: int = 30
                LINKEDIN_AD_ACCOUNT_IDS: str = ""
                """
            ),
            [
                "test_linkedin_client.py",
                "test_linkedin_mapper.py",
                "test_linkedin_reports.py",
            ],
        ),
        _marketing_spec(
            "vk_ads",
            "ssp_vk_ads",
            "ssp-vk-ads",
            "VK Ads",
            "vk_ads",
            "vk_ads",
            textwrap.dedent(
                """\
                VK_ADS_ACCESS_TOKEN: str = ""
                VK_ADS_SYNC_START_DATE: date = date(2024, 1, 1)
                VK_ADS_SYNC_LOOKBACK_DAYS: int = 3
                VK_ADS_SYNC_CHUNK_DAYS: int = 30
                VK_ADS_ACCOUNT_IDS: str = ""
                """
            ),
            [
                "test_vk_ads_client.py",
                "test_vk_ads_mapper.py",
                "test_vk_ads_reports.py",
            ],
        ),
    ]
)

# gsheets - special
PACKAGES.append(
    {
        "dir": "gsheets",
        "module": "ssp_gsheets",
        "pypi_name": "ssp-gsheets",
        "title": "Google Sheets (SSP reference)",
        "connector_prefix": "google_sheets",
        "connector_file": "",
        "model_files": [
            "article",
            "plan",
            "plan_by_name",
            "royalty_payment",
            "subscription_rf",
            "sheet_correction",
            "plan_fact_structure",
            "sales_manager_daily",
        ],
        "files": {
            "google_sheets.py": "reference/connector.py",
            "sales_daily_parser.py": "sales_daily_parser.py",
        },
        "extra_files": [
            ("backend/app/gsheets_settings.py", "gsheets_settings.py"),
            ("backend/app/utils/plan_fact_calculated.py", "utils/plan_fact_calculated.py"),
            ("backend/app/utils/plan_fact_structure.py", "utils/plan_fact_structure.py"),
            ("backend/app/utils/sales_daily_metrics.py", "utils/sales_daily_metrics.py"),
            ("backend/app/utils/sales_excluded_managers.py", "utils/sales_excluded_managers.py"),
            ("backend/app/connectors/finolog_mapper.py", "finolog_mapper.py"),
        ],
        "import_replacements": [
            (r"from app\.connectors\.base import", "from ssp_connector_core.base import"),
            (r"from app\.connectors\.finolog_mapper import", "from ssp_gsheets.finolog_mapper import"),
            (r"from app\.connectors\.google_sheets import", "from ssp_gsheets.reference.connector import"),
            (r"from app\.connectors\.sales_daily_parser import", "from ssp_gsheets.sales_daily_parser import"),
            (r"from app\.gsheets_settings import", "from ssp_gsheets.gsheets_settings import"),
            (r"from app\.utils\.plan_fact_calculated import", "from ssp_gsheets.utils.plan_fact_calculated import"),
            (r"from app\.utils\.plan_fact_structure import", "from ssp_gsheets.utils.plan_fact_structure import"),
            (r"from app\.utils\.sales_daily_metrics import", "from ssp_gsheets.utils.sales_daily_metrics import"),
            (r"from app\.utils\.sales_excluded_managers import", "from ssp_gsheets.utils.sales_excluded_managers import"),
        ],
        "settings_fields": textwrap.dedent(
            """\
            GSHEETS_SERVICE_ACCOUNT_JSON: str = ""
            GSHEETS_SPREADSHEETS: str = ""
            """
        ),
        "tests": ["test_sales_daily_parser.py"],
        "test_replacements": [
            ("from app.connectors.sales_daily_parser", "from ssp_gsheets.sales_daily_parser"),
            ("from app.connectors.google_sheets", "from ssp_gsheets.reference.connector"),
        ],
        "extra_deps": [
            "google-api-python-client>=2.130",
            "google-auth>=2.29",
        ],
        "readme": (
            "# ssp-gsheets\n\n"
            "**SSP-specific reference.** Tied to SSP table layout (plans, royalty, sales matrix). "
            "Fork and adapt models/parsers for your project.\n"
        ),
    }
)


def postprocess_all() -> None:
    """Fix imports that the generic pass may have missed."""
    for spec in PACKAGES:
        module = spec["module"]
        src_root = OUT_ROOT / "packages" / spec["dir"] / "src" / module
        if not src_root.exists():
            continue
        for path in src_root.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            orig = text
            text = text.replace("from app.connectors.", f"from {module}.")
            text = re.sub(r"from app\.db\.models\.\w+ import", f"from {module}.reference.models import", text)
            text = text.replace("from app.config import settings", f"from {module}.settings import settings")
            # finolog_mapper in gsheets
            if spec["dir"] == "gsheets":
                text = text.replace(
                    "from app.utils.order_category import",
                    "from ssp_finolog.utils.order_category import",
                )
            if spec["dir"] == "finolog":
                text = re.sub(
                    r"from app\.db\.models\.(\w+) import",
                    "from ssp_finolog.reference.models import",
                    text,
                )
            if text != orig:
                path.write_text(text, encoding="utf-8")

        conn = src_root / "reference" / "connector.py"
        if conn.exists() and spec["dir"] != "gsheets":
            text = conn.read_text(encoding="utf-8")
            prefix = spec.get("connector_prefix", "")
            for suf in ("client", "mapper", "uid", "reports", "conversion_goals"):
                text = text.replace(f"from {module}.{prefix}_{suf}", f"from {module}.{suf}")
            if prefix == "facebook_ads":
                for suf in ("client", "mapper", "reports"):
                    text = text.replace(
                        f"from {module}.facebook_ads_{suf}",
                        f"from {module}.{suf}",
                    )
            if prefix == "vk_ads":
                for suf in ("client", "mapper", "reports"):
                    text = text.replace(
                        f"from {module}.vk_ads_{suf}",
                        f"from {module}.{suf}",
                    )
            conn.write_text(text, encoding="utf-8")


def main() -> None:
    if not SSP_CONNECTORS.exists():
        raise SystemExit(f"SSP connectors not found: {SSP_CONNECTORS}")
    for spec in PACKAGES:
        print(f"Extracting {spec['pypi_name']}...")
        extract_package(spec)
    postprocess_all()
    print("Done.")


if __name__ == "__main__":
    main()
