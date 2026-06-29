"""Тесты парсера sales_daily_matrix."""

from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from ssp_gsheets.sales_daily_parser import is_working_day, parse_sales_daily_matrix
from ssp_gsheets.gsheets_settings import SpreadsheetConfig

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "sales_daily"


def _load_grid(path: Path) -> list[list[str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


def _cfg() -> SpreadsheetConfig:
    return SpreadsheetConfig(
        name="sales_daily_mp_rf_test",
        spreadsheet_id="test",
        sheet="МП РФ",
        range="A:ZZ",
        data_type="sales_daily_matrix",
        plan_year=2026,
        group_code="rf",
        subgroup_code="mp",
    )


def test_plan_from_month_column_when_day_plan_zero() -> None:
    """Месячный «ПЛАН» / число рабочих дней в блоке (оба дня — будни)."""
    grid = [
        ["", "НАИМЕНОВАНИЕ", "ЯНВАРЬ", "", "", "", "01.01", "02.01"],
        ["", "", "ПЛАН НА ДЕНЬ", "ПЛАН", "ФАКТ", "%", "", ""],
        ["Владимир", "Количество звонков", "0", "20", "0", "0%", "5", "5"],
    ]
    records = parse_sales_daily_matrix(grid, _cfg())
    by_date = {r["report_date"]: r for r in records if r["metric_code"] == "calls"}
    assert by_date[date(2026, 1, 1)]["plan"] == Decimal("10")
    assert by_date[date(2026, 1, 2)]["plan"] == Decimal("10")


def test_plan_only_on_working_days_month_split() -> None:
    """План в выходные = None; месячный план / 3 раб. дня (чт, пт, пн)."""
    assert not is_working_day(date(2026, 1, 3))  # сб
    assert not is_working_day(date(2026, 1, 4))  # вс
    grid = [
        [
            "",
            "НАИМЕНОВАНИЕ",
            "ЯНВАРЬ",
            "",
            "",
            "",
            "01.01",
            "02.01",
            "03.01",
            "04.01",
            "05.01",
        ],
        ["", "", "ПЛАН НА ДЕНЬ", "ПЛАН", "ФАКТ", "%", "", "", "", "", ""],
        ["Владимир", "Количество звонков", "0", "30", "0", "0%", "1", "1", "1", "1", "1"],
    ]
    records = parse_sales_daily_matrix(grid, _cfg())
    by_date = {r["report_date"]: r for r in records if r["metric_code"] == "calls"}
    assert by_date[date(2026, 1, 1)]["plan"] == Decimal("10")
    assert by_date[date(2026, 1, 2)]["plan"] == Decimal("10")
    assert by_date[date(2026, 1, 3)]["plan"] is None
    assert by_date[date(2026, 1, 4)]["plan"] is None
    assert by_date[date(2026, 1, 5)]["plan"] == Decimal("10")


def test_plan_day_ignored_on_weekend() -> None:
    """«ПЛАН НА ДЕНЬ» не ставится в субботу/воскресенье."""
    grid = [
        ["", "НАИМЕНОВАНИЕ", "ЯНВАРЬ", "", "", "", "03.01", "04.01"],
        ["", "", "ПЛАН НА ДЕНЬ", "ПЛАН", "ФАКТ", "%", "", ""],
        ["Владимир", "Количество звонков", "7", "0", "0", "0%", "2", "3"],
    ]
    records = parse_sales_daily_matrix(grid, _cfg())
    by_date = {r["report_date"]: r for r in records if r["metric_code"] == "calls"}
    assert by_date[date(2026, 1, 3)]["plan"] is None
    assert by_date[date(2026, 1, 4)]["plan"] is None
    assert by_date[date(2026, 1, 3)]["fact"] == Decimal("2")


def test_parse_minimal_grid_manager_inheritance() -> None:
    grid = [
        ["", "НАИМЕНОВАНИЕ", "ЯНВАРЬ", "", "", "", "01.01", "02.01"],
        ["", "", "ПЛАН НА ДЕНЬ", "ПЛАН", "ФАКТ", "%", "", ""],
        ["Владимир", "Количество новых заявок", "5", "100", "10", "10%", "1", "2"],
        ["", "Количество звонков", "10", "200", "50", "25%", "3", ""],
    ]
    records = parse_sales_daily_matrix(grid, _cfg())
    assert len(records) == 4

    by_metric = {(r["metric_code"], r["report_date"]): r for r in records}
    jan1 = by_metric[("new_leads", date(2026, 1, 1))]
    assert jan1["manager_name"] == "Владимир"
    assert jan1["plan"] == Decimal("5")
    assert jan1["fact"] == Decimal("1")
    assert jan1["group_code"] == "rf"
    assert jan1["subgroup_code"] == "mp"

    calls_jan2 = by_metric[("calls", date(2026, 1, 2))]
    assert calls_jan2["manager_name"] == "Владимир"
    assert calls_jan2["plan"] == Decimal("10")
    assert calls_jan2["fact"] is None


@pytest.mark.skipif(
    not (FIXTURES / "mp_rf_head.csv").exists(),
    reason="fixture missing",
)
def test_parse_mp_rf_fixture_snippet() -> None:
    grid = _load_grid(FIXTURES / "mp_rf_head.csv")
    records = parse_sales_daily_matrix(grid, _cfg())
    assert any(r["manager_name"] == "Владимир" for r in records)
    assert any(r["metric_code"] == "calls" for r in records)
