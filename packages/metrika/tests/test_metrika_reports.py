"""Тесты каталога отчётов Метрики."""

from ssp_metrika.reports import (
    ALL_DIMENSION_REPORTS,
    CORE_DIMENSION_REPORTS,
    iter_date_chunks,
    sync_log_source,
)
from datetime import date


def test_sync_log_source() -> None:
    assert sync_log_source(96487002) == "metrika:96487002"


def test_core_catalog_size() -> None:
    assert len(CORE_DIMENSION_REPORTS) == 8
    assert len(ALL_DIMENSION_REPORTS) == 8


def test_all_reports_have_date_dimension_first() -> None:
    for report in CORE_DIMENSION_REPORTS:
        dims = report.dimensions.split(",")
        assert dims[0] == "ym:s:date"
        assert report.include_undefined is True


def test_iter_date_chunks_single_day() -> None:
    day = date(2026, 1, 1)
    assert iter_date_chunks(day, day, 31) == [(day, day)]


def test_iter_date_chunks_31_days() -> None:
    start = date(2026, 1, 1)
    end = date(2026, 1, 31)
    chunks = iter_date_chunks(start, end, 31)
    assert chunks == [(start, end)]


def test_iter_date_chunks_90_days() -> None:
    start = date(2026, 1, 1)
    end = date(2026, 3, 31)
    chunks = iter_date_chunks(start, end, 31)
    assert len(chunks) == 3
    assert chunks[0][0] == start
    assert chunks[-1][1] == end
