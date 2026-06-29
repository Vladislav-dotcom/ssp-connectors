"""Unit tests for xads_reports date helpers."""

from datetime import date

import pytest

from ssp_xads.settings import settings
from ssp_xads.reports import (
    iter_date_chunks,
    resolve_stats_range,
    sync_end_date,
    sync_floor_date,
)


def test_sync_floor_date_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "XADS_SYNC_START_DATE", date(2026, 1, 1))
    assert sync_floor_date(today=date(2026, 5, 26)) == date(2026, 1, 1)


def test_sync_floor_date_dev_lookback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "XADS_SYNC_START_DATE", date(2026, 1, 1))
    monkeypatch.setattr(settings, "XADS_DEV_LOOKBACK_DAYS", 2)
    assert sync_floor_date(today=date(2026, 5, 26)) == date(2026, 5, 24)


def test_resolve_stats_range_with_cursor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "XADS_SYNC_START_DATE", date(2026, 1, 1))
    monkeypatch.setattr(settings, "XADS_SYNC_LOOKBACK_DAYS", 3)
    date_from, date_to = resolve_stats_range(date(2026, 5, 20), today=date(2026, 5, 26))
    assert date_to == sync_end_date(today=date(2026, 5, 26))
    assert date_from == date(2026, 5, 17)


def test_iter_date_chunks() -> None:
    chunks = iter_date_chunks(date(2026, 5, 1), date(2026, 5, 10), 7)
    assert chunks == [(date(2026, 5, 1), date(2026, 5, 7)), (date(2026, 5, 8), date(2026, 5, 10))]
