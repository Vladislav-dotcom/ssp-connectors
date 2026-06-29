"""Тесты iter_date_chunks Метрики."""

from datetime import date

from ssp_metrika.reports import iter_date_chunks


def test_iter_date_chunks_empty_when_inverted() -> None:
    assert iter_date_chunks(date(2026, 2, 1), date(2026, 1, 1), 31) == []


def test_iter_date_chunks_invalid_chunk_days() -> None:
    assert iter_date_chunks(date(2026, 1, 1), date(2026, 1, 5), 0) == []
