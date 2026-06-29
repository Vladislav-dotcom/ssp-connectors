"""Парсер листов «Ежедневный отчёт» (менеджер × метрика × дни месяца)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from ssp_gsheets.reference.connector import _ru_month_from_header
from ssp_gsheets.gsheets_settings import SpreadsheetConfig
from ssp_gsheets.utils.sales_daily_metrics import resolve_metric_code
from ssp_gsheets.utils.sales_excluded_managers import is_excluded_manager_name

logger = logging.getLogger(__name__)

_MANAGER_COL = 0
_METRIC_COL = 1
_DATE_HEADER_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})$")
_PLAN_DAY_MARKERS = frozenset({"план на день", "план на день ".strip()})


@dataclass(frozen=True)
class _DayColumn:
    col_index: int
    report_date: date


@dataclass(frozen=True)
class _MonthBlock:
    month: int
    plan_day_col: int
    daily_columns: tuple[_DayColumn, ...]


def _cell_str(grid: list[list[Any]], row: int, col: int) -> str:
    if row < 0 or row >= len(grid):
        return ""
    row_cells = grid[row]
    if col < 0 or col >= len(row_cells):
        return ""
    return str(row_cells[col] or "").strip()


def is_working_day(report_date: date) -> bool:
    """Рабочий день: пн–пт (без учёта праздников)."""
    return report_date.weekday() < 5


def _count_working_days_in_block(daily_columns: tuple[_DayColumn, ...]) -> int:
    return sum(1 for col in daily_columns if is_working_day(col.report_date))


def _plan_for_day(
    report_date: date,
    plan_day: Decimal | None,
    month_plan: Decimal | None,
    working_days_in_block: int,
) -> Decimal | None:
    """План только в рабочие дни: «ПЛАН НА ДЕНЬ» или месячный «ПЛАН» / раб. дни."""
    if not is_working_day(report_date):
        return None
    if plan_day is not None and plan_day != 0:
        return plan_day
    if (
        month_plan is not None
        and month_plan != 0
        and working_days_in_block > 0
    ):
        return (month_plan / Decimal(working_days_in_block)).quantize(
            Decimal("0.0001")
        )
    return None


def _parse_numeric_cell(raw: Any, *, money: bool = False) -> Decimal | None:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or s in ("-", "—"):
        return None
    if "%" in s:
        return None
    s = s.replace("\u00a0", "").replace(" ", "").replace(",", ".")
    try:
        value = Decimal(s)
    except InvalidOperation:
        return None
    if not money and value == value.to_integral_value():
        return value.to_integral_value()
    return value


def _build_month_blocks(header_row: list[Any], year: int) -> list[_MonthBlock]:
    """Строит карту месяцев по первой строке шапки."""
    blocks: list[_MonthBlock] = []
    col_count = len(header_row)
    i = 0
    while i < col_count:
        header = str(header_row[i] or "").strip()
        month_num = _ru_month_from_header(header)
        if month_num is None:
            i += 1
            continue

        plan_day_col = i
        daily: list[_DayColumn] = []
        j = i + 4
        while j < col_count:
            next_h = str(header_row[j] or "").strip()
            if _ru_month_from_header(next_h) is not None:
                break
            m = _DATE_HEADER_RE.match(next_h)
            if m:
                day, month_from_header = int(m.group(1)), int(m.group(2))
                if month_from_header != month_num:
                    logger.warning(
                        "Дата %s не совпадает с блоком месяца %s",
                        next_h,
                        header,
                    )
                else:
                    try:
                        daily.append(
                            _DayColumn(
                                col_index=j,
                                report_date=date(year, month_num, day),
                            )
                        )
                    except ValueError:
                        logger.warning("Невалидная дата в шапке: %s", next_h)
            j += 1

        blocks.append(
            _MonthBlock(
                month=month_num,
                plan_day_col=plan_day_col,
                daily_columns=tuple(daily),
            )
        )
        i = j

    return blocks


def _validate_subheader(grid: list[list[Any]], blocks: list[_MonthBlock]) -> None:
    if len(grid) < 2:
        return
    sub = grid[1]
    for block in blocks:
        label = str(sub[block.plan_day_col] if block.plan_day_col < len(sub) else "")
        if "план" not in label.lower():
            logger.warning(
                "Ожидали «ПЛАН НА ДЕНЬ» в col %d, получили: %r",
                block.plan_day_col,
                label,
            )


def parse_sales_daily_matrix(
    grid: list[list[Any]],
    cfg: SpreadsheetConfig,
) -> list[dict[str, Any]]:
    """Разворачивает матрицу листа в плоские записи для sales_manager_daily."""
    year = cfg.plan_year
    group_code = (cfg.group_code or "").strip()
    subgroup_code = (cfg.subgroup_code or "").strip()
    if year is None or not group_code or not subgroup_code:
        logger.warning(
            "sales_daily_matrix: нужны plan_year, group_code, subgroup_code "
            "(таблица '%s')",
            cfg.name,
        )
        return []

    if len(grid) < 3:
        return []

    header_row = list(grid[0])
    blocks = _build_month_blocks(header_row, year)
    if not blocks:
        logger.warning("sales_daily_matrix: не найдены блоки месяцев (%s)", cfg.name)
        return []

    _validate_subheader(grid, blocks)

    records: list[dict[str, Any]] = []
    current_manager: str | None = None

    for row_idx in range(2, len(grid)):
        manager_cell = _cell_str(grid, row_idx, _MANAGER_COL)
        metric_cell = _cell_str(grid, row_idx, _METRIC_COL)

        if manager_cell:
            current_manager = manager_cell

        if not metric_cell or not current_manager:
            continue

        if is_excluded_manager_name(current_manager):
            continue

        metric_code = resolve_metric_code(metric_cell)
        if metric_code is None:
            logger.debug(
                "Пропуск метрики '%s' (лист %s)",
                metric_cell,
                cfg.sheet,
            )
            continue

        money = metric_code == "payments_rub"
        row_cells = grid[row_idx]

        for block in blocks:
            plan_day_raw = (
                row_cells[block.plan_day_col]
                if block.plan_day_col < len(row_cells)
                else None
            )
            month_plan_col = block.plan_day_col + 1
            month_plan_raw = (
                row_cells[month_plan_col]
                if month_plan_col < len(row_cells)
                else None
            )
            plan_day_val = _parse_numeric_cell(plan_day_raw, money=money)
            month_plan_val = _parse_numeric_cell(month_plan_raw, money=money)
            working_days = _count_working_days_in_block(block.daily_columns)

            for day_col in block.daily_columns:
                fact_raw = (
                    row_cells[day_col.col_index]
                    if day_col.col_index < len(row_cells)
                    else None
                )
                fact_val = _parse_numeric_cell(fact_raw, money=money)
                plan_val = _plan_for_day(
                    day_col.report_date,
                    plan_day_val,
                    month_plan_val,
                    working_days,
                )
                if plan_val is None and fact_val is None:
                    continue

                records.append(
                    {
                        "report_date": day_col.report_date,
                        "manager_name": current_manager,
                        "group_code": group_code,
                        "subgroup_code": subgroup_code,
                        "metric_code": metric_code,
                        "metric_label": metric_cell,
                        "plan": plan_val,
                        "fact": fact_val,
                        "source_sheet": cfg.sheet,
                    }
                )

    logger.info(
        "sales_daily_matrix '%s': %d записей из %d строк сетки",
        cfg.name,
        len(records),
        len(grid),
    )
    return records
