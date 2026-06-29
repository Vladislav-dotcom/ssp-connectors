"""Unit tests for linkedin_reports date logic."""

from datetime import date

import pytest

from ssp_linkedin.reports import (
    format_date_range,
    format_linkedin_date,
    iter_date_chunks,
    parse_entity_id_from_urn,
    parse_sponsored_account_id,
    resolve_stats_range,
    sync_end_date,
    sync_floor_date,
    sync_log_source,
)


def test_sync_floor_date_prod(monkeypatch: pytest.MonkeyPatch) -> None:
    from ssp_linkedin.settings import settings

    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "LINKEDIN_SYNC_START_DATE", date(2026, 1, 1))
    assert sync_floor_date(today=date(2026, 5, 26)) == date(2026, 1, 1)


def test_sync_floor_date_dev_lookback(monkeypatch: pytest.MonkeyPatch) -> None:
    from ssp_linkedin.settings import settings

    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "LINKEDIN_SYNC_START_DATE", date(2026, 1, 1))
    monkeypatch.setattr(settings, "LINKEDIN_DEV_LOOKBACK_DAYS", 2)
    assert sync_floor_date(today=date(2026, 5, 26)) == date(2026, 5, 24)


def test_resolve_stats_range_with_cursor(monkeypatch: pytest.MonkeyPatch) -> None:
    from ssp_linkedin.settings import settings

    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "LINKEDIN_SYNC_START_DATE", date(2026, 1, 1))
    monkeypatch.setattr(settings, "LINKEDIN_SYNC_LOOKBACK_DAYS", 3)
    date_from, date_to = resolve_stats_range(date(2026, 5, 20), today=date(2026, 5, 26))
    assert date_from == date(2026, 5, 17)
    assert date_to == sync_end_date(today=date(2026, 5, 26))


def test_iter_date_chunks() -> None:
    chunks = iter_date_chunks(date(2026, 5, 1), date(2026, 5, 10), 7)
    assert chunks == [(date(2026, 5, 1), date(2026, 5, 7)), (date(2026, 5, 8), date(2026, 5, 10))]


def test_urn_parsing() -> None:
    assert parse_sponsored_account_id("urn:li:sponsoredAccount:502616245") == 502616245
    assert parse_entity_id_from_urn("urn:li:sponsoredCreative:999") == 999


def test_format_date_range() -> None:
    dr = format_date_range(date(2026, 1, 1), date(2026, 1, 7))
    assert "year:2026" in dr
    assert format_linkedin_date(date(2026, 3, 15)) == "(year:2026,month:3,day:15)"


def test_sync_log_source() -> None:
    assert sync_log_source(123) == "linkedin:123"
