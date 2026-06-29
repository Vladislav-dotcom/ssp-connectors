"""Unit tests for facebook_ads_reports date helpers."""

from datetime import date

import pytest

from ssp_facebook_ads.reports import (
    iter_date_chunks,
    match_account_name,
    normalize_ad_account_id,
    resolve_stats_range,
    sync_end_date,
    sync_floor_date,
)
from ssp_facebook_ads.settings import settings


def test_normalize_ad_account_id() -> None:
    assert normalize_ad_account_id("act_123456") == "123456"
    assert normalize_ad_account_id("123456") == "123456"


def test_match_account_name_case_insensitive() -> None:
    assert match_account_name("Another World RU", ["AW", "Another World"])
    assert match_account_name("aw-franchise", ["AW"])
    assert not match_account_name("Competitor Ads", ["AW"])


def test_sync_floor_date_prod(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    assert sync_floor_date(today=date(2026, 5, 26)) == settings.FACEBOOK_SYNC_START_DATE


def test_sync_floor_date_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "FACEBOOK_DEV_LOOKBACK_DAYS", 2)
    today = date(2026, 5, 26)
    assert sync_floor_date(today=today) == date(2026, 5, 24)


def test_sync_end_date() -> None:
    assert sync_end_date(today=date(2026, 5, 26)) == date(2026, 5, 25)


def test_resolve_stats_range_no_cursor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "FACEBOOK_DEV_LOOKBACK_DAYS", 2)
    today = date(2026, 5, 26)
    date_from, date_to = resolve_stats_range(None, today=today)
    assert date_from == date(2026, 5, 24)
    assert date_to == date(2026, 5, 25)


def test_resolve_stats_range_with_cursor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "FACEBOOK_SYNC_LOOKBACK_DAYS", 3)
    today = date(2026, 5, 26)
    date_from, date_to = resolve_stats_range(date(2026, 5, 20), today=today)
    assert date_from == date(2026, 5, 17)
    assert date_to == date(2026, 5, 25)


def test_iter_date_chunks() -> None:
    chunks = iter_date_chunks(date(2026, 5, 1), date(2026, 5, 10), 7)
    assert chunks == [(date(2026, 5, 1), date(2026, 5, 7)), (date(2026, 5, 8), date(2026, 5, 10))]
