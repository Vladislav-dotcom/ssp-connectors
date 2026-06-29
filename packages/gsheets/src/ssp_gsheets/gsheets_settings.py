"""Настройки Google Sheets без полного ``Settings`` приложения.

Нужен для CLI-проверок (`test-gsheets-*`): не требует DATABASE_URL, JWT и т.д.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from pydantic import BaseModel, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class SpreadsheetConfig(BaseModel):
    """Конфигурация одной Google Sheets таблицы."""

    name: str
    spreadsheet_id: str
    sheet: str = "Sheet1"
    range: str = "A:Z"
    # plan | plan_matrix | royalty | subscriptions_rf | correction | budget | custom
    data_type: str = "plan"

    # Только для data_type == "plan_matrix" (статья × месяцы)
    plan_year: int | None = None
    exclude_names: list[str] = Field(default_factory=list)
    article_header: str = "Статья"

    # Только для data_type == "sales_daily_matrix" (ежедневные отчёты продаж)
    group_code: str | None = None
    subgroup_code: str | None = None


def _load_json_file(path: str) -> object:
    """Читает JSON-файл: UTF-8 (с BOM), затем CP1251 (Windows Notepad на RU VPS)."""
    encodings = ("utf-8-sig", "utf-8", "cp1251")
    last_error: UnicodeDecodeError | None = None
    for encoding in encodings:
        try:
            with open(path, encoding=encoding) as f:
                return json.load(f)
        except UnicodeDecodeError as exc:
            last_error = exc
    if last_error is not None:
        raise last_error
    raise ValueError(f"Не удалось прочитать JSON: {path}")


def parse_gsheets_spreadsheets_value(
    v: str | list[dict] | list[SpreadsheetConfig],
) -> list[SpreadsheetConfig]:
    """Разбирает GSHEETS_SPREADSHEETS (путь к .json, inline JSON или список dict)."""
    if isinstance(v, str):
        stripped = v.strip()
        if not stripped:
            return []
        if stripped.endswith(".json") and not stripped.startswith("["):
            path = os.path.abspath(stripped)
            if not os.path.exists(path):
                raise ValueError(f"Файл конфигурации Google Sheets не найден: {path}")
            raw = _load_json_file(path)
        else:
            raw = json.loads(stripped)
        return [SpreadsheetConfig(**item) for item in raw]
    if isinstance(v, list) and v and isinstance(v[0], dict):
        return [SpreadsheetConfig(**item) for item in v]
    return v  # type: ignore[return-value]


class GoogleSheetsCliSettings(BaseSettings):
    """Только SA-файл и список таблиц — для локальных CLI без PostgreSQL."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        env_ignore_empty=True,
    )

    GOOGLE_SERVICE_ACCOUNT_FILE: str = ""
    # Строка из .env: путь к gsheets.json или inline JSON (не list — иначе pydantic json.loads)
    GSHEETS_SPREADSHEETS: str = ""

    @model_validator(mode="after")
    def _resolve_repo_defaults(self) -> GoogleSheetsCliSettings:
        """Локальный dev: SA и gsheets.json из корня репо, если .env с Docker-путями или пусто."""
        repo = Path(__file__).resolve().parents[2]

        sa = (self.GOOGLE_SERVICE_ACCOUNT_FILE or "").strip()
        if not (sa and os.path.isfile(sa)):
            for c in (repo / "secrets" / "google_sa.json", repo / "google_sa.json"):
                if c.is_file():
                    object.__setattr__(
                        self, "GOOGLE_SERVICE_ACCOUNT_FILE", str(c.resolve())
                    )
                    break

        gs = (self.GSHEETS_SPREADSHEETS or "").strip()
        if not gs:
            gf = repo / "gsheets.json"
            if gf.is_file():
                object.__setattr__(self, "GSHEETS_SPREADSHEETS", str(gf.resolve()))
        elif not gs.startswith("[") and not os.path.isfile(os.path.abspath(gs)):
            alt = repo / "gsheets.json"
            if alt.is_file():
                object.__setattr__(self, "GSHEETS_SPREADSHEETS", str(alt.resolve()))

        return self
