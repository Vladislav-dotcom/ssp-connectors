"""Unit tests: vk_ads_reports date logic."""

from datetime import date

import pytest

from ssp_vk_ads.settings import settings
from ssp_vk_ads.reports import (
    account_key,
    iter_date_chunks,
    iter_id_batches,
    resolve_stats_range,
    sync_end_date,
    sync_floor_date,
    sync_log_source,
)


def test_sync_log_source() -> None:
    assert sync_log_source("") == "vk_ads:main"
    assert sync_log_source("client-x") == "vk_ads:client-x"


def test_account_key() -> None:
    assert account_key("") == "main"
    assert account_key("agency1") == "agency1"


def test_iter_date_chunks() -> None:
    chunks = iter_date_chunks(date(2026, 1, 1), date(2026, 1, 10), 7)
    assert chunks == [
        (date(2026, 1, 1), date(2026, 1, 7)),
        (date(2026, 1, 8), date(2026, 1, 10)),
    ]


def test_iter_id_batches() -> None:
    batches = iter_id_batches(list(range(450)), 200)
    assert len(batches) == 3
    assert len(batches[0]) == 200
    assert len(batches[2]) == 50


def test_sync_end_date_yesterday() -> None:
    assert sync_end_date(today=date(2026, 5, 25)) == date(2026, 5, 24)


def test_sync_floor_date_dev_lookback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "VK_ADS_SYNC_START_DATE", date(2026, 1, 1))
    monkeypatch.setattr(settings, "VK_ADS_DEV_LOOKBACK_DAYS", 2)
    floor = sync_floor_date(today=date(2026, 5, 25))
    assert floor == date(2026, 5, 23)


def test_sync_floor_date_prod(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "VK_ADS_SYNC_START_DATE", date(2026, 1, 1))
    assert sync_floor_date(today=date(2026, 5, 25)) == date(2026, 1, 1)


def test_resolve_stats_range_with_cursor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "VK_ADS_SYNC_START_DATE", date(2026, 1, 1))
    monkeypatch.setattr(settings, "VK_ADS_SYNC_LOOKBACK_DAYS", 3)
    date_from, date_to = resolve_stats_range(date(2026, 5, 20), today=date(2026, 5, 25))
    assert date_from == date(2026, 5, 17)
    assert date_to == date(2026, 5, 24)
