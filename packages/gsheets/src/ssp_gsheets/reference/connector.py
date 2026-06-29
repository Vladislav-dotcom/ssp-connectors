import asyncio
import logging
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ssp_connector_core.base import BaseConnector
from ssp_gsheets.finolog_mapper import (
    correction_external_key,
    json_safe_row,
    royalty_external_key,
    subscriptions_external_key,
)
from ssp_gsheets.gsheets_settings import SpreadsheetConfig, parse_gsheets_spreadsheets_value
from ssp_connector_core.sync_lifecycle import begin_sync_log, finish_sync_log
from ssp_gsheets.utils.plan_fact_calculated import GROUP_PLAN_OVERRIDE_NAMES
from ssp_gsheets.utils.plan_fact_structure import (
    FACT_SOURCE_ARTICLE,
    parse_plan_fact_structure_row,
)

logger = logging.getLogger(__name__)


async def _complete_gsheet_sync_log(db: AsyncSession, log: Any) -> None:
    """Событие finished/error для sync_logs Google Sheets."""
    if log.status == "success":
        await finish_sync_log(
            db,
            log,
            status="success",
            records_synced=log.records_synced,
            message=f"Завершено успешно: {log.records_synced} записей",
        )
    elif log.status == "error":
        await finish_sync_log(
            db,
            log,
            status="error",
            records_synced=log.records_synced,
            message=log.error_message or "Ошибка синхронизации",
            error_message=log.error_message,
        )
    log.finished_at = datetime.now(UTC)

# Русские названия месяцев (шапка матрицы плана) → номер месяца 1–12
_RU_MONTH_TO_INT: dict[str, int] = {
    "январь": 1,
    "февраль": 2,
    "март": 3,
    "апрель": 4,
    "май": 5,
    "июнь": 6,
    "июль": 7,
    "август": 8,
    "сентябрь": 9,
    "октябрь": 10,
    "ноябрь": 11,
    "декабрь": 12,
    "янв": 1,
    "фев": 2,
    "мар": 3,
    "апр": 4,
    "июн": 6,
    "июл": 7,
    "авг": 8,
    "сен": 9,
    "сент": 9,
    "окт": 10,
    "ноя": 11,
    "нояб": 11,
    "дек": 12,
}


def _ru_month_from_header(header: str) -> int | None:
    """Возвращает номер месяца по тексту заголовка колонки или None."""
    key = header.strip().lower()
    return _RU_MONTH_TO_INT.get(key)


def _normalize_plan_matrix_amount(raw: Any) -> Decimal | None:
    """Преобразует значение ячейки суммы в Decimal; пустое / % — в None."""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or s in ("-", "—"):
        return None
    if "%" in s:
        return None
    s = s.replace("\u00a0", "").replace(" ", "")
    s = s.replace(",", ".")
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _parse_plan_matrix_rows(
    rows: list[dict[str, Any]],
    cfg: SpreadsheetConfig,
) -> list[dict[str, Any]]:
    """Парсит матрицу «статья × месяцы» в плоские записи для загрузки в plans.

    Ожидаются строки-словари с колонкой статьи (``article_header``) и колонками
    с русскими названиями месяцев. ``plan_year`` задаёт год в ``period_date``.

    Args:
        rows: Строки после ``_read_sheet`` (первая строка листа — заголовки).
        cfg: Конфигурация таблицы (год, исключения, имя колонки статьи).

    Returns:
        Список ``{period_date, article_name, amount}`` для ``plan_matrix``.
    """
    year = cfg.plan_year
    if year is None:
        return []

    article_col = cfg.article_header
    exclude = {n.strip() for n in cfg.exclude_names if n.strip()}

    out: list[dict[str, Any]] = []
    for row in rows:
        raw_article = row.get(article_col)
        if raw_article is None:
            continue
        article_name = str(raw_article).lstrip(" \t").strip()
        if not article_name:
            continue
        if article_name in exclude and article_name not in GROUP_PLAN_OVERRIDE_NAMES:
            continue

        for col_key, cell in row.items():
            if col_key == article_col:
                continue
            month = _ru_month_from_header(str(col_key))
            if month is None:
                continue
            amount = _normalize_plan_matrix_amount(cell)
            if amount is None:
                continue
            out.append(
                {
                    "period_date": date(year, month, 1),
                    "article_name": article_name,
                    "amount": amount,
                }
            )

    return out


def _build_service(cred_file: str) -> Any:
    """Создаёт Google Sheets API client."""
    import os

    import httplib2
    from google.oauth2 import service_account
    from google_auth_httplib2 import AuthorizedHttp
    from googleapiclient.discovery import build

    from ssp_gsheets.settings import settings

    if not os.path.exists(cred_file):
        raise FileNotFoundError(f"Файл Service Account не найден: {cred_file}")

    credentials = service_account.Credentials.from_service_account_file(
        cred_file,
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"],
    )
    http = httplib2.Http(timeout=settings.GOOGLE_SHEETS_HTTP_TIMEOUT_SEC)
    authorized_http = AuthorizedHttp(credentials, http=http)
    return build(
        "sheets",
        "v4",
        http=authorized_http,
        cache_discovery=False,
    )


def _read_sheet_grid(
    service: Any, spreadsheet_id: str, sheet: str, range_: str
) -> list[list[Any]]:
    """Читает диапазон как сырую сетку строк (без преобразования в dict)."""
    result = (
        service.spreadsheets()
        .values()
        .get(spreadsheetId=spreadsheet_id, range=f"{sheet}!{range_}")
        .execute()
    )
    return result.get("values", [])


def _read_sheet(
    service: Any, spreadsheet_id: str, sheet: str, range_: str
) -> list[dict[str, Any]]:
    """Читает диапазон из таблицы и возвращает список словарей (строки как dict).

    Если первая строка похожа на «экспортный мусор» (пустой первый заголовок, нет
    типичных подписей месяца), а вторая — на шапку с «Статья» и месяцами,
    шапкой считается вторая строка (как в листе «Планы 2026» с пустой A1).
    """
    result = (
        service.spreadsheets()
        .values()
        .get(spreadsheetId=spreadsheet_id, range=f"{sheet}!{range_}")
        .execute()
    )
    rows = result.get("values", [])
    if len(rows) < 2:
        return []

    def _row_looks_like_plan_header(cells: list[Any]) -> bool:
        if not cells:
            return False
        joined = " ".join(str(c or "") for c in cells[:6]).lower()
        months_hint = ("январ", "феврал", "март")
        return "статья" in joined and any(m in joined for m in months_hint)

    header = rows[0]
    start = 1
    h0 = str(header[0]).strip() if header else ""
    if (not h0 or h0 in ("", ",")) and len(rows) >= 3:
        if _row_looks_like_plan_header(rows[1]):
            header = rows[1]
            start = 2

    out: list[dict[str, Any]] = []
    for row in rows[start:]:
        if not row:
            continue
        # zip обрезает по короткой строке; добиваем пустыми ячейками до длины шапки
        if len(row) < len(header):
            row = list(row) + [""] * (len(header) - len(row))
        out.append(dict(zip(header, row, strict=True)))
    return out


def _parse_plan_row(row: dict[str, Any]) -> dict[str, Any] | None:
    """Парсит строку формата: period | article_code | amount.

    Возвращает None если строка невалидна.
    """
    try:
        period_str = row.get("period", "").strip()
        article_code = row.get("article_code", "").strip()
        amount_str = str(row.get("amount", "0")).replace(" ", "").replace(",", ".")

        if not period_str or not article_code:
            return None

        year, month = map(int, period_str.split("-"))
        period_date = date(year, month, 1)
        amount = Decimal(amount_str)

        return {
            "period_date": period_date,
            "article_code": article_code,
            "amount": amount,
        }
    except (ValueError, InvalidOperation, KeyError, AttributeError) as e:
        logger.warning("Пропускаем строку (plan): %s. Ошибка: %s", row, e)
        return None


def _parse_bool_sheet_cell(raw: Any) -> bool | None:
    """Парсит булево из ячейки Google (TRUE/FALSE и русские варианты)."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    s = str(raw).strip()
    if not s:
        return None
    u = s.upper()
    if u in ("TRUE", "ИСТИНА", "YES", "ДА", "1"):
        return True
    if u in ("FALSE", "ЛОЖЬ", "NO", "НЕТ", "0"):
        return False
    return None


def _parse_dmy_date(raw: Any) -> date | None:
    """Дата в формате ДД.ММ.ГГГГ (как в листе «Роялти»)."""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or len(s) < 8:
        return None
    low = s.lower()
    if low in ("не выставляем", "-", "—", "нет"):
        return None
    parts = s.replace("/", ".").split(".")
    if len(parts) != 3:
        return None
    try:
        d, m, y = (int(parts[0].strip()), int(parts[1].strip()), int(parts[2].strip()))
        return date(y, m, d)
    except ValueError:
        return None


def _parse_optional_int_cell(raw: Any) -> int | None:
    """Целое из ячейки (кол-во запусков и т.п.)."""
    if raw is None:
        return None
    s = str(raw).strip().replace("\u00a0", "").replace(" ", "")
    if not s or s in ("-", "—"):
        return None
    s = s.split(",")[0]
    if "." in s and not s.upper().startswith("N_"):
        s = s.split(".")[0]
    try:
        return int(s)
    except ValueError:
        return None


def _parse_royalty_row(row: dict[str, Any]) -> dict[str, Any] | None:
    """Парсит строку листа «Роялти» (колонки A–Y, заголовки как в таблице).

    Возвращает None, если строка без партнёра (пустая/агрегат).
    """
    partner_cell = row.get("Партнер")
    partner = str(partner_cell).strip() if partner_cell is not None else ""
    if not partner:
        return None

    year: int | None = None
    raw_year = row.get("Год")
    if raw_year is not None and str(raw_year).strip():
        ys = str(raw_year).strip().replace("\u00a0", "").replace(" ", "").split(".")[0]
        try:
            year = int(ys)
        except ValueError:
            year = None

    month_name = str(row.get("Месяц") or "").strip()
    city = str(row.get("Город") or "").strip()
    legal_entity = str(row.get("Юрлицо") or "").strip()
    contract_number = str(row.get("Номер договора") or "").strip()
    percent_text = str(row.get("%") or "").strip()
    segment = str(row.get("Сегмент") or "").strip()
    sequence_number = str(row.get("Порядковый номер") or "").strip()
    invoice_number = str(row.get("№ счета") or "").strip()
    currency = str(row.get("Валюта") or "").strip()

    return {
        "year": year,
        "month_name": month_name,
        "operation_date": _parse_dmy_date(row.get("Дата")),
        "revenue": _normalize_plan_matrix_amount(row.get("Выручка/запусков")),
        "launch_count": _parse_optional_int_cell(row.get("Кол-во запусков")),
        "royalty_amount": _normalize_plan_matrix_amount(row.get("Сумма роялти")),
        "amount_with_vat": _normalize_plan_matrix_amount(row.get("Сумма с НДС")),
        "bank_commission": _normalize_plan_matrix_amount(row.get("Комиссия банка")),
        "currency": currency,
        "paid": _parse_bool_sheet_cell(row.get("Оплачено")),
        "debt": _parse_bool_sheet_cell(row.get("Долг")),
        "act": _parse_bool_sheet_cell(row.get("Акт")),
        "debt_agreed": _parse_bool_sheet_cell(row.get("Долг согласован")),
        "disabled": _parse_bool_sheet_cell(row.get("Отключен")),
        "partner": partner,
        "city": city,
        "legal_entity": legal_entity,
        "contract_number": contract_number,
        "percent_text": percent_text,
        "min_amount": _normalize_plan_matrix_amount(row.get("min")),
        "segment": segment,
        "sequence_number": sequence_number,
        "invoice_number": invoice_number,
        "invoice_date": _parse_dmy_date(row.get("Дата счета")),
        "edi": _parse_bool_sheet_cell(row.get("ЭДО")),
    }


def _normalize_subscription_money_cell(raw: Any) -> Decimal | None:
    """Деньги из ячейки «Подписки РФ»: число до «(», затем нормализация."""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    if "(" in s:
        s = s.split("(", 1)[0].strip()
    return _normalize_plan_matrix_amount(s)


_COL_PERIOD_MONTHS = "Период, кол-во месяцев"
_COL_PARTNER_SUBS = "Партнер (юр лицо)"
_COL_COMMENT2 = "Комментарий (2)"


def _parse_correction_row(row: dict[str, Any]) -> dict[str, Any] | None:
    """Парсит строку корректировки: period | article_code | amount | comment."""
    try:
        period_str = str(row.get("period", "")).strip()
        article_code = str(row.get("article_code", "")).strip()
        amount_str = str(row.get("amount", "0")).replace(" ", "").replace(",", ".")

        if not period_str or not article_code:
            return None

        year, month = map(int, period_str.split("-"))
        period_date = date(year, month, 1)
        amount = Decimal(amount_str)
        comment_raw = row.get("comment")
        comment = str(comment_raw).strip() if comment_raw else None

        return {
            "period_date": period_date,
            "article_code": article_code,
            "amount": amount,
            "comment": comment or None,
        }
    except (ValueError, InvalidOperation, KeyError, AttributeError) as e:
        logger.warning("Пропускаем строку (correction): %s. Ошибка: %s", row, e)
        return None


def _parse_subscriptions_rf_row(row: dict[str, Any]) -> dict[str, Any] | None:
    """Парсит строку листа «Подписки РФ» (A:N).

    Возвращает None, если нет партнёра (пустая/служебная строка).
    """
    partner_cell = row.get(_COL_PARTNER_SUBS)
    partner = str(partner_cell).strip() if partner_cell is not None else ""
    if not partner:
        return None

    year: int | None = None
    raw_year = row.get("Год")
    if raw_year is not None and str(raw_year).strip():
        ys = str(raw_year).strip().replace("\u00a0", "").replace(" ", "").split(".")[0]
        try:
            year = int(ys)
        except ValueError:
            year = None

    deadline_raw = str(row.get("Дата дедлайна") or "").strip()
    deadline_date = _parse_dmy_date(deadline_raw)

    return {
        "year": year,
        "month_name": str(row.get("Месяц") or "").strip(),
        "deadline_raw": deadline_raw,
        "deadline_date": deadline_date,
        "city": str(row.get("Город") or "").strip(),
        "partner": partner,
        "subscription_contract_amount": _normalize_subscription_money_cell(
            row.get("Сумма подписки по договору")
        ),
        "amount_with_vat": _normalize_subscription_money_cell(row.get("Сумма с НДС")),
        "payment_amount": _normalize_subscription_money_cell(row.get("Сумма оплаты")),
        "period_months_text": str(row.get(_COL_PERIOD_MONTHS) or "").strip(),
        "paid": _parse_bool_sheet_cell(row.get("Оплачено")),
        "debt": _parse_bool_sheet_cell(row.get("Долг")),
        "disabled": _parse_bool_sheet_cell(row.get("Отключен")),
        "comment": str(row.get("Комментарий") or "").strip(),
        "comment2": str(row.get(_COL_COMMENT2) or "").strip(),
    }


# Реестр парсеров по data_type — добавляй новые data_type сюда
_PARSERS: dict[str, Any] = {
    "plan": _parse_plan_row,
    "royalty": _parse_royalty_row,
    "subscriptions_rf": _parse_subscriptions_rf_row,
    "correction": _parse_correction_row,
}


class GoogleSheetsConnector(BaseConnector):
    """ETL-коннектор для нескольких Google Sheets таблиц.

    Конфигурируется через GSHEETS_SPREADSHEETS в .env — путь к ``gsheets.json``
    (например ``/app/gsheets.json`` в Docker) или inline JSON-массив объектов:
    [
      {"name": "plans", "spreadsheet_id": "...", "sheet": "Plans",
       "range": "A:C", "data_type": "plan"},
      {"name": "corrections", "spreadsheet_id": "...", "sheet": "Sheet1",
       "range": "A:D", "data_type": "correction"}
    ]

    Добавление новой таблицы = добавить объект в JSON в .env.
    Добавление нового типа данных = добавить парсер в _PARSERS и
    реализовать load-логику.
    Тип ``plan_matrix``: матрица «статья × русские месяцы»,
    см. ``_parse_plan_matrix_rows``.
    Тип ``royalty``: лист выплат роялти (колонки A–Y) → ``royalty_payments``.
    Тип ``subscriptions_rf``: лист «Подписки РФ» (A:N) → ``subscriptions_rf``.
    Тип ``correction``: period | article_code | amount | comment → ``sheet_corrections``.
    Тип ``plan_fact_structure``: лист «Структура план/факт» → ``plan_fact_structure``.

    Args:
        gsheets_settings: если задан — используется вместо глобального
            ``settings`` (например
            :class:`~app.gsheets_settings.GoogleSheetsCliSettings` для CLI без БД).
    """

    def __init__(self, gsheets_settings: Any = None) -> None:
        super().__init__(settings=gsheets_settings)

    async def fetch(
        self,
        data_types: frozenset[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Читает данные из настроенных Google Sheets таблиц.

        Args:
            data_types: если задан — только эти ``data_type`` (например
                ``sales_daily_matrix``).

        Returns:
            Список записей вида {"spreadsheet": SpreadsheetConfig, "rows": [...]}.
            Каждый элемент = одна таблица с её данными.
        """
        spreadsheets = parse_gsheets_spreadsheets_value(
            self.settings.GSHEETS_SPREADSHEETS
        )
        if not spreadsheets:
            logger.warning("GSHEETS_SPREADSHEETS не настроен. Пропускаем.")
            return []

        cred_file = self.settings.GOOGLE_SERVICE_ACCOUNT_FILE
        try:
            service = await asyncio.to_thread(_build_service, cred_file)
        except FileNotFoundError as e:
            logger.warning("%s. Пропускаем Google Sheets.", e)
            return []

        all_data: list[dict[str, Any]] = []
        for sheet_cfg in spreadsheets:
            if data_types is not None and sheet_cfg.data_type not in data_types:
                continue
            try:
                if sheet_cfg.data_type == "sales_daily_matrix":
                    grid = await asyncio.to_thread(
                        _read_sheet_grid,
                        service,
                        sheet_cfg.spreadsheet_id,
                        sheet_cfg.sheet,
                        sheet_cfg.range,
                    )
                    logger.info(
                        "Таблица '%s' (%s): прочитано %d строк сетки",
                        sheet_cfg.name,
                        sheet_cfg.data_type,
                        len(grid),
                    )
                    all_data.append(
                        {"spreadsheet": sheet_cfg, "grid": grid, "rows": []}
                    )
                else:
                    rows = await asyncio.to_thread(
                        _read_sheet,
                        service,
                        sheet_cfg.spreadsheet_id,
                        sheet_cfg.sheet,
                        sheet_cfg.range,
                    )
                    logger.info(
                        "Таблица '%s' (%s): прочитано %d строк",
                        sheet_cfg.name,
                        sheet_cfg.data_type,
                        len(rows),
                    )
                    all_data.append({"spreadsheet": sheet_cfg, "rows": rows})
            except Exception:
                logger.exception(
                    "Ошибка чтения таблицы '%s' (spreadsheet_id=%s)",
                    sheet_cfg.name,
                    sheet_cfg.spreadsheet_id,
                )

        return all_data

    def parse(self, raw_data: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Парсит каждую таблицу соответствующим парсером по data_type.

        Args:
            raw_data: Список {"spreadsheet": SpreadsheetConfig, "rows": [...]}.

        Returns:
            Список {"data_type": str, "records": [parsed_record, ...]}.
        """
        result: list[dict[str, Any]] = []
        for item in raw_data:
            sheet_cfg: SpreadsheetConfig = item["spreadsheet"]
            rows: list[dict[str, Any]] = item["rows"]
            data_type = sheet_cfg.data_type

            if data_type == "plan_matrix":
                if sheet_cfg.plan_year is None:
                    logger.warning(
                        "data_type=plan_matrix требует plan_year "
                        "(таблица '%s'). Пропускаем.",
                        sheet_cfg.name,
                    )
                    continue
                valid = _parse_plan_matrix_rows(rows, sheet_cfg)
                logger.info(
                    "Таблица '%s' (plan_matrix): записей после разворота %d "
                    "(исходных строк %d)",
                    sheet_cfg.name,
                    len(valid),
                    len(rows),
                )
                result.append(
                    {
                        "data_type": "plan_matrix",
                        "records": valid,
                        "source_name": sheet_cfg.name,
                    }
                )
                continue

            if data_type == "sales_daily_matrix":
                from ssp_gsheets.sales_daily_parser import (
                    parse_sales_daily_matrix,
                )

                grid: list[list[Any]] = item.get("grid") or []
                if sheet_cfg.plan_year is None:
                    logger.warning(
                        "data_type=sales_daily_matrix требует plan_year "
                        "(таблица '%s'). Пропускаем.",
                        sheet_cfg.name,
                    )
                    continue
                if not sheet_cfg.group_code or not sheet_cfg.subgroup_code:
                    logger.warning(
                        "data_type=sales_daily_matrix требует group_code и "
                        "subgroup_code (таблица '%s'). Пропускаем.",
                        sheet_cfg.name,
                    )
                    continue
                valid = parse_sales_daily_matrix(grid, sheet_cfg)
                logger.info(
                    "Таблица '%s' (sales_daily_matrix): записей %d",
                    sheet_cfg.name,
                    len(valid),
                )
                result.append(
                    {
                        "data_type": "sales_daily_matrix",
                        "records": valid,
                        "source_name": sheet_cfg.name,
                    }
                )
                continue

            if data_type == "plan_fact_structure":
                valid = [
                    r
                    for r in (
                        parse_plan_fact_structure_row(row) for row in rows
                    )
                    if r is not None
                ]
                logger.info(
                    "Таблица '%s' (plan_fact_structure): распарсено %d/%d строк",
                    sheet_cfg.name,
                    len(valid),
                    len(rows),
                )
                result.append(
                    {
                        "data_type": "plan_fact_structure",
                        "records": valid,
                        "source_name": sheet_cfg.name,
                    }
                )
                continue

            parser = _PARSERS.get(data_type)
            if parser is None:
                logger.warning(
                    "Нет парсера для data_type='%s' (таблица '%s'). Пропускаем.",
                    data_type,
                    sheet_cfg.name,
                )
                continue

            parsed = [parser(row) for row in rows]
            valid = [r for r in parsed if r is not None]
            logger.info(
                "Таблица '%s': распарсено %d/%d строк",
                sheet_cfg.name,
                len(valid),
                len(rows),
            )
            result.append(
                {
                    "data_type": data_type,
                    "records": valid,
                    "source_name": sheet_cfg.name,
                }
            )

        return result

    async def load(self, db: AsyncSession, records: list[dict[str, Any]]) -> int:
        """Сохраняет все распарсенные данные по группам data_type.

        Args:
            db: Сессия базы данных.
            records: Список {"data_type": str, "records": [...], "source_name": str}.

        Returns:
            Суммарное количество upsert-записей.
        """
        total = 0
        sales_daily_groups = [
            g for g in records if g["data_type"] == "sales_daily_matrix"
        ]
        if sales_daily_groups:
            merged = [
                rec
                for g in sales_daily_groups
                for rec in g["records"]
            ]
            if merged:
                count = await self._load_sales_manager_daily(db, merged)
                total += count

        for group in records:
            data_type = group["data_type"]
            source_name = group["source_name"]
            group_records = group["records"]

            if data_type == "sales_daily_matrix":
                continue

            if not group_records:
                continue

            if data_type == "plan":
                count = await self._load_plans(db, group_records, source_name)
                total += count
            elif data_type == "plan_matrix":
                count = await self._load_plans_by_name(db, group_records, source_name)
                total += count
            elif data_type == "royalty":
                count = await self._load_royalty(db, group_records, source_name)
                total += count
            elif data_type == "subscriptions_rf":
                count = await self._load_subscriptions_rf(
                    db, group_records, source_name
                )
                total += count
            elif data_type == "correction":
                count = await self._load_corrections(db, group_records, source_name)
                total += count
            elif data_type == "plan_fact_structure":
                count = await self._load_plan_fact_structure(
                    db, group_records, source_name
                )
                total += count
            else:
                logger.warning(
                    "Нет load-обработчика для data_type='%s'. Пропускаем.", data_type
                )

        return total

    async def _load_plans(
        self,
        db: AsyncSession,
        records: list[dict[str, Any]],
        source_name: str,
    ) -> int:
        """Upsert плановых значений в таблицу plans."""
        from ssp_gsheets.reference.models import Article
        from ssp_gsheets.reference.models import Plan
        source = f"google_sheets:{source_name}"
        log = await begin_sync_log(db, source)

        count = 0
        try:
            # Маппинг article_code → article_id
            codes = list({r["article_code"] for r in records})
            result = await db.execute(
                select(Article.id, Article.code).where(Article.code.in_(codes))
            )
            code_map = {row.code: row.id for row in result}

            missing = set(codes) - set(code_map)
            if missing:
                logger.warning("Статьи не найдены в БД: %s", missing)

            plans = [
                {
                    "period_date": r["period_date"],
                    "article_id": code_map[r["article_code"]],
                    "amount": r["amount"],
                    "entity_id": "default",
                    "source": f"google_sheets:{source_name}",
                    "created_at": datetime.now(UTC),
                }
                for r in records
                if r["article_code"] in code_map
            ]

            if plans:
                stmt = insert(Plan).values(plans)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["period_date", "article_id", "entity_id"],
                    set_={"amount": stmt.excluded.amount},
                )
                await db.execute(stmt)
                count = len(plans)

            log.status = "success"
            log.records_synced = count
        except Exception as e:
            log.status = "error"
            log.error_message = str(e)
            raise
        finally:
            await _complete_gsheet_sync_log(db, log)
            await db.commit()

        return count

    async def _load_plans_by_name(
        self,
        db: AsyncSession,
        records: list[dict[str, Any]],
        source_name: str,
    ) -> int:
        """Upsert планов из матрицы: ``Article.name`` → plans, иначе → plan_by_name."""
        from ssp_gsheets.reference.models import Article
        from ssp_gsheets.reference.models import Plan
        from ssp_gsheets.reference.models import PlanByName

        source = f"google_sheets:{source_name}"
        log = await begin_sync_log(db, source)

        count = 0
        try:
            result = await db.execute(select(Article.id, Article.name))
            name_map: dict[str, int] = {}
            for row in result:
                key = (row.name or "").strip()
                if not key:
                    continue
                if key in name_map:
                    logger.warning(
                        "В БД несколько статей с именем после strip: %r "
                        "— оставляем id=%s",
                        key,
                        name_map[key],
                    )
                    continue
                name_map[key] = row.id

            names_from_sheet = {str(r["article_name"]).strip() for r in records}
            missing = names_from_sheet - set(name_map.keys())
            if missing:
                logger.warning(
                    "Статьи по имени не найдены в БД (будут в plan_by_name): %s",
                    missing,
                )

            plans = [
                {
                    "period_date": r["period_date"],
                    "article_id": name_map[str(r["article_name"]).strip()],
                    "amount": r["amount"],
                    "entity_id": "default",
                    "source": source,
                    "created_at": datetime.now(UTC),
                }
                for r in records
                if str(r["article_name"]).strip() in name_map
            ]

            if plans:
                stmt = insert(Plan).values(plans)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["period_date", "article_id", "entity_id"],
                    set_={"amount": stmt.excluded.amount, "source": stmt.excluded.source},
                )
                await db.execute(stmt)
                count += len(plans)

            by_name = [
                {
                    "article_name": str(r["article_name"]).strip(),
                    "period_date": r["period_date"],
                    "amount": r["amount"],
                    "entity_id": "default",
                    "source": source,
                    "created_at": datetime.now(UTC),
                }
                for r in records
                if str(r["article_name"]).strip() not in name_map
            ]

            if by_name:
                stmt_bn = insert(PlanByName).values(by_name)
                stmt_bn = stmt_bn.on_conflict_do_update(
                    index_elements=["period_date", "article_name", "entity_id"],
                    set_={"amount": stmt_bn.excluded.amount, "source": stmt_bn.excluded.source},
                )
                await db.execute(stmt_bn)
                count += len(by_name)

            log.status = "success"
            log.records_synced = count
        except Exception as e:
            log.status = "error"
            log.error_message = str(e)
            raise
        finally:
            await _complete_gsheet_sync_log(db, log)
            await db.commit()

        return count

    async def _load_royalty(
        self,
        db: AsyncSession,
        records: list[dict[str, Any]],
        source_name: str,
    ) -> int:
        from ssp_gsheets.reference.models import RoyaltyPayment

        source = f"google_sheets:{source_name}"
        log = await begin_sync_log(db, source)

        count = 0
        try:
            now = datetime.now(UTC)
            rows_map: dict[str, dict[str, Any]] = {}
            for r in records:
                key = royalty_external_key(r)
                rows_map[key] = {
                    "source": source,
                    "external_key": key,
                    "year": r.get("year"),
                    "month_name": r.get("month_name"),
                    "operation_date": r.get("operation_date"),
                    "revenue": r.get("revenue"),
                    "launch_count": r.get("launch_count"),
                    "royalty_amount": r.get("royalty_amount"),
                    "amount_with_vat": r.get("amount_with_vat"),
                    "bank_commission": r.get("bank_commission"),
                    "currency": r.get("currency"),
                    "paid": r.get("paid"),
                    "debt": r.get("debt"),
                    "act": r.get("act"),
                    "debt_agreed": r.get("debt_agreed"),
                    "disabled": r.get("disabled"),
                    "partner": r["partner"],
                    "city": r.get("city"),
                    "legal_entity": r.get("legal_entity"),
                    "contract_number": r.get("contract_number"),
                    "percent_text": r.get("percent_text"),
                    "min_amount": r.get("min_amount"),
                    "segment": r.get("segment"),
                    "sequence_number": r.get("sequence_number"),
                    "invoice_number": r.get("invoice_number"),
                    "invoice_date": r.get("invoice_date"),
                    "edi": r.get("edi"),
                    "raw_json": json_safe_row(r),
                    "created_at": now,
                }
            rows = list(rows_map.values())
            batch_size = 100
            for i in range(0, len(rows), batch_size):
                chunk = rows[i : i + batch_size]
                stmt = insert(RoyaltyPayment).values(chunk)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["source", "external_key"],
                    set_={
                        "year": stmt.excluded.year,
                        "month_name": stmt.excluded.month_name,
                        "operation_date": stmt.excluded.operation_date,
                        "revenue": stmt.excluded.revenue,
                        "launch_count": stmt.excluded.launch_count,
                        "royalty_amount": stmt.excluded.royalty_amount,
                        "amount_with_vat": stmt.excluded.amount_with_vat,
                        "bank_commission": stmt.excluded.bank_commission,
                        "currency": stmt.excluded.currency,
                        "paid": stmt.excluded.paid,
                        "debt": stmt.excluded.debt,
                        "act": stmt.excluded.act,
                        "debt_agreed": stmt.excluded.debt_agreed,
                        "disabled": stmt.excluded.disabled,
                        "partner": stmt.excluded.partner,
                        "city": stmt.excluded.city,
                        "legal_entity": stmt.excluded.legal_entity,
                        "contract_number": stmt.excluded.contract_number,
                        "percent_text": stmt.excluded.percent_text,
                        "min_amount": stmt.excluded.min_amount,
                        "segment": stmt.excluded.segment,
                        "sequence_number": stmt.excluded.sequence_number,
                        "invoice_number": stmt.excluded.invoice_number,
                        "invoice_date": stmt.excluded.invoice_date,
                        "edi": stmt.excluded.edi,
                        "raw_json": stmt.excluded.raw_json,
                    },
                )
                await db.execute(stmt)
            count = len(rows)
            log.status = "success"
            log.records_synced = count
        except Exception as e:
            log.status = "error"
            log.error_message = str(e)
            raise
        finally:
            await _complete_gsheet_sync_log(db, log)
            await db.commit()
        return count

    async def _load_subscriptions_rf(
        self,
        db: AsyncSession,
        records: list[dict[str, Any]],
        source_name: str,
    ) -> int:
        from ssp_gsheets.reference.models import SubscriptionRf

        source = f"google_sheets:{source_name}"
        log = await begin_sync_log(db, source)

        count = 0
        try:
            now = datetime.now(UTC)
            rows_map: dict[str, dict[str, Any]] = {}
            for r in records:
                key = subscriptions_external_key(r)
                rows_map[key] = {
                    "source": source,
                    "external_key": key,
                    "year": r.get("year"),
                    "month_name": r.get("month_name"),
                    "deadline_raw": r.get("deadline_raw"),
                    "deadline_date": r.get("deadline_date"),
                    "city": r.get("city"),
                    "partner": r["partner"],
                    "subscription_contract_amount": r.get(
                        "subscription_contract_amount"
                    ),
                    "amount_with_vat": r.get("amount_with_vat"),
                    "payment_amount": r.get("payment_amount"),
                    "period_months_text": r.get("period_months_text"),
                    "paid": r.get("paid"),
                    "debt": r.get("debt"),
                    "disabled": r.get("disabled"),
                    "comment": r.get("comment"),
                    "comment2": r.get("comment2"),
                    "raw_json": json_safe_row(r),
                    "created_at": now,
                }
            rows = list(rows_map.values())
            batch_size = 100
            for i in range(0, len(rows), batch_size):
                chunk = rows[i : i + batch_size]
                stmt = insert(SubscriptionRf).values(chunk)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["source", "external_key"],
                    set_={
                        "year": stmt.excluded.year,
                        "month_name": stmt.excluded.month_name,
                        "deadline_raw": stmt.excluded.deadline_raw,
                        "deadline_date": stmt.excluded.deadline_date,
                        "city": stmt.excluded.city,
                        "partner": stmt.excluded.partner,
                        "subscription_contract_amount": (
                            stmt.excluded.subscription_contract_amount
                        ),
                        "amount_with_vat": stmt.excluded.amount_with_vat,
                        "payment_amount": stmt.excluded.payment_amount,
                        "period_months_text": stmt.excluded.period_months_text,
                        "paid": stmt.excluded.paid,
                        "debt": stmt.excluded.debt,
                        "disabled": stmt.excluded.disabled,
                        "comment": stmt.excluded.comment,
                        "comment2": stmt.excluded.comment2,
                        "raw_json": stmt.excluded.raw_json,
                    },
                )
                await db.execute(stmt)
            count = len(rows)
            log.status = "success"
            log.records_synced = count
        except Exception as e:
            log.status = "error"
            log.error_message = str(e)
            raise
        finally:
            await _complete_gsheet_sync_log(db, log)
            await db.commit()
        return count

    async def _load_corrections(
        self,
        db: AsyncSession,
        records: list[dict[str, Any]],
        source_name: str,
    ) -> int:
        from ssp_gsheets.reference.models import SheetCorrection

        source = f"google_sheets:{source_name}"
        log = await begin_sync_log(db, source)

        count = 0
        try:
            now = datetime.now(UTC)
            rows = [
                {
                    "source": source,
                    "external_key": correction_external_key(r),
                    "period_date": r["period_date"],
                    "article_code": r["article_code"],
                    "amount": r["amount"],
                    "comment": r.get("comment"),
                    "raw_json": json_safe_row(r),
                    "created_at": now,
                }
                for r in records
            ]
            if rows:
                stmt = insert(SheetCorrection).values(rows)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["source", "external_key"],
                    set_={
                        "period_date": stmt.excluded.period_date,
                        "article_code": stmt.excluded.article_code,
                        "amount": stmt.excluded.amount,
                        "comment": stmt.excluded.comment,
                        "raw_json": stmt.excluded.raw_json,
                    },
                )
                await db.execute(stmt)
                count = len(rows)
            log.status = "success"
            log.records_synced = count
        except Exception as e:
            log.status = "error"
            log.error_message = str(e)
            raise
        finally:
            await _complete_gsheet_sync_log(db, log)
            await db.commit()
        return count

    async def _load_plan_fact_structure(
        self,
        db: AsyncSession,
        records: list[dict[str, Any]],
        source_name: str,
    ) -> int:
        """Full replace иерархии ПЛАН/ФАКТ для одного источника gsheets."""
        from sqlalchemy import delete

        from ssp_gsheets.reference.models import Article
        from ssp_gsheets.reference.models import PlanFactStructure

        source = f"google_sheets:{source_name}"
        log = await begin_sync_log(db, source)

        count = 0
        try:
            now = datetime.now(UTC)
            result = await db.execute(select(Article.id, Article.name))
            name_map: dict[str, int] = {}
            for row in result:
                key = (row.name or "").strip()
                if not key:
                    continue
                if key in name_map:
                    logger.warning(
                        "В БД несколько статей с именем после strip: %r "
                        "— оставляем id=%s",
                        key,
                        name_map[key],
                    )
                    continue
                name_map[key] = row.id

            article_names_needed = {
                str(r["article_name"]).strip()
                for r in records
                if r.get("fact_source") == FACT_SOURCE_ARTICLE
            }
            missing = article_names_needed - set(name_map.keys())
            if missing:
                logger.warning(
                    "Структура ПЛАН/ФАКТ: статьи по имени не найдены в БД: %s",
                    missing,
                )

            rows_to_insert: list[dict[str, Any]] = []
            for r in records:
                fact_source = str(r["fact_source"])
                article_id: int | None = None
                if fact_source == FACT_SOURCE_ARTICLE:
                    article_id = name_map.get(str(r["article_name"]).strip())

                rows_to_insert.append(
                    {
                        "source": source,
                        "group_name": r["group_name"],
                        "group_sort": r["group_sort"],
                        "subgroup_name": r["subgroup_name"],
                        "subgroup_sort": r["subgroup_sort"],
                        "article_name": r["article_name"],
                        "article_sort": r["article_sort"],
                        "fact_source": fact_source,
                        "article_id": article_id,
                        "is_calculated": bool(r["is_calculated"]),
                        "synced_at": now,
                    }
                )

            await db.execute(
                delete(PlanFactStructure).where(PlanFactStructure.source == source)
            )
            if rows_to_insert:
                await db.execute(insert(PlanFactStructure).values(rows_to_insert))
            count = len(rows_to_insert)

            log.status = "success"
            log.records_synced = count
        except Exception as e:
            log.status = "error"
            log.error_message = str(e)
            raise
        finally:
            await _complete_gsheet_sync_log(db, log)
            await db.commit()

        return count

    async def _load_sales_manager_daily(
        self,
        db: AsyncSession,
        records: list[dict[str, Any]],
    ) -> int:
        """Full replace ежедневных метрик продаж за 2026 год."""
        from sqlalchemy import delete

        from ssp_gsheets.reference.models import SalesManagerDaily

        source = "google_sheets:sales_daily"
        log = await begin_sync_log(db, source)

        year_start = date(2026, 1, 1)
        year_end = date(2026, 12, 31)
        # asyncpg: не более 32767 bind-параметров на запрос (~10 колонок → ≤3000 строк)
        batch_size = 2500
        count = 0

        try:
            now = datetime.now(UTC)
            await db.execute(
                delete(SalesManagerDaily).where(
                    SalesManagerDaily.report_date >= year_start,
                    SalesManagerDaily.report_date <= year_end,
                )
            )

            # Дедупликация по natural key — последнее значение побеждает
            deduped: dict[tuple, dict[str, Any]] = {}
            for r in records:
                key = (
                    r["report_date"],
                    r["manager_name"],
                    r["group_code"],
                    r["subgroup_code"],
                    r["metric_code"],
                )
                deduped[key] = {
                    "report_date": r["report_date"],
                    "manager_name": r["manager_name"],
                    "group_code": r["group_code"],
                    "subgroup_code": r["subgroup_code"],
                    "metric_code": r["metric_code"],
                    "metric_label": r.get("metric_label"),
                    "plan": r.get("plan"),
                    "fact": r.get("fact"),
                    "source_sheet": r["source_sheet"],
                    "synced_at": now,
                }

            rows_to_insert = list(deduped.values())
            duplicates_dropped = len(records) - len(rows_to_insert)
            if duplicates_dropped > 0:
                logger.warning(
                    "sales_manager_daily: отброшено %d дублирующихся записей",
                    duplicates_dropped,
                )

            for offset in range(0, len(rows_to_insert), batch_size):
                chunk = rows_to_insert[offset : offset + batch_size]
                if chunk:
                    stmt = insert(SalesManagerDaily).values(chunk)
                    stmt = stmt.on_conflict_do_update(
                        index_elements=[
                            "report_date",
                            "manager_name",
                            "group_code",
                            "subgroup_code",
                            "metric_code",
                        ],
                        set_={
                            "metric_label": stmt.excluded.metric_label,
                            "plan": stmt.excluded.plan,
                            "fact": stmt.excluded.fact,
                            "source_sheet": stmt.excluded.source_sheet,
                            "synced_at": stmt.excluded.synced_at,
                        },
                    )
                    await db.execute(stmt)

            count = len(rows_to_insert)
            log.status = "success"
            log.records_synced = count
        except Exception as e:
            log.status = "error"
            log.error_message = str(e)
            raise
        finally:
            await _complete_gsheet_sync_log(db, log)
            await db.commit()

        return count

    async def sync_sales_daily(self, db: AsyncSession) -> int:
        """Только листы ``sales_daily_matrix`` → ``sales_manager_daily``."""
        raw = await self.fetch(data_types=frozenset({"sales_daily_matrix"}))
        parsed = self.parse(raw)
        merged = [
            rec
            for g in parsed
            if g["data_type"] == "sales_daily_matrix"
            for rec in g["records"]
        ]
        if not merged:
            logger.warning("sales_daily_matrix: нет записей для загрузки")
            return 0
        return await self._load_sales_manager_daily(db, merged)
