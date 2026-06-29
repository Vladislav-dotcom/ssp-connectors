"""Unit tests for linkedin_mapper."""

from datetime import date

from ssp_linkedin.mapper import (
    map_ad_account_row,
    map_creative_analytics_rows,
    map_creative_row,
)


def test_map_ad_account_row() -> None:
    row = map_ad_account_row(
        {
            "id": 502616245,
            "name": "Company A",
            "status": "ACTIVE",
            "type": "BUSINESS",
            "currency": "USD",
        }
    )
    assert row is not None
    assert row["id"] == 502616245
    assert row["name"] == "Company A"


def test_map_creative_row() -> None:
    row = map_creative_row(
        {
            "id": 111,
            "campaign": "urn:li:sponsoredCampaign:222",
            "status": "ACTIVE",
            "type": "SPONSORED_STATUS_UPDATE",
        },
        account_id=99,
    )
    assert row is not None
    assert row["id"] == 111
    assert row["campaign_id"] == 222


def test_map_creative_analytics_rows() -> None:
    elements = [
        {
            "dateRange": {
                "start": {"year": 2026, "month": 5, "day": 24},
                "end": {"year": 2026, "month": 5, "day": 24},
            },
            "pivotValues": ["urn:li:sponsoredCreative:1001"],
            "impressions": 10,
            "clicks": 2,
            "costInUsd": "1.5",
        }
    ]
    rows = map_creative_analytics_rows(
        elements,
        account_id=1,
        campaign_id_by_creative={1001: 2002},
    )
    assert len(rows) == 1
    assert rows[0]["report_date"] == date(2026, 5, 24)
    assert rows[0]["creative_id"] == 1001
    assert rows[0]["campaign_id"] == 2002
    assert rows[0]["impressions"] == 10
