"""Unit tests: gads_mapper."""

from decimal import Decimal

from ssp_gads.mapper import (
    map_ad_group_row,
    map_ad_performance_rows,
    map_ad_row,
    map_campaign_row,
)


def test_map_campaign_row() -> None:
    row = {
        "campaign": {
            "id": "100",
            "name": "Brand",
            "status": "ENABLED",
            "advertisingChannelType": "SEARCH",
            "startDate": "2026-01-01",
        },
        "customer": {"currencyCode": "USD"},
    }
    mapped = map_campaign_row(row, customer_id="1234567890")
    assert mapped is not None
    assert mapped["id"] == 100
    assert mapped["customer_id"] == "1234567890"
    assert mapped["name"] == "Brand"


def test_map_ad_performance_cost_micros() -> None:
    rows = [
        {
            "segments": {"date": "2026-05-24", "adNetworkType": "SEARCH"},
            "adGroupAd": {"ad": {"id": "42"}},
            "adGroup": {"id": "7"},
            "campaign": {"id": "1", "name": "C1"},
            "metrics": {
                "impressions": "100",
                "clicks": "5",
                "costMicros": "2500000",
                "conversions": "1.5",
            },
        }
    ]
    mapped = map_ad_performance_rows(rows, customer_id="999")
    assert len(mapped) == 1
    item = mapped[0]
    assert item["ad_id"] == 42
    assert item["cost"] == Decimal("2.50")
    assert item["impressions"] == 100


def test_map_ad_row() -> None:
    row = {
        "adGroupAd": {"status": "ENABLED", "ad": {"id": "55", "type": "EXPANDED_TEXT_AD"}},
        "adGroup": {"id": "7"},
        "campaign": {"id": "1"},
    }
    mapped = map_ad_row(row, customer_id="111")
    assert mapped is not None
    assert mapped["ad_id"] == 55


def test_map_ad_group_row() -> None:
    row = {
        "adGroup": {"id": "7", "name": "AG", "status": "ENABLED", "type": "SEARCH_STANDARD"},
        "campaign": {"id": "1"},
    }
    mapped = map_ad_group_row(row, customer_id="111")
    assert mapped is not None
    assert mapped["campaign_id"] == 1
