"""Unit tests: vk_ads_mapper."""

from datetime import date
from decimal import Decimal

from ssp_vk_ads.mapper import (
    map_ad_plan_row,
    map_banner_row,
    map_banner_stats_response,
    map_campaign_row,
)


def test_map_ad_plan_row() -> None:
    row = map_ad_plan_row(
        {"id": 1, "name": "Plan A", "status": "active"},
        account_key="main",
    )
    assert row is not None
    assert row["id"] == 1
    assert row["name"] == "Plan A"
    assert row["status"] == "active"


def test_map_campaign_row() -> None:
    row = map_campaign_row(
        {"id": 10, "name": "Group", "status": "active", "ad_plan_id": 1},
        account_key="main",
    )
    assert row is not None
    assert row["ad_plan_id"] == 1


def test_map_banner_row() -> None:
    row = map_banner_row(
        {"id": 100, "campaign_id": 10, "status": "active"},
        account_key="main",
    )
    assert row is not None
    assert row["campaign_id"] == 10


def test_map_banner_stats_response() -> None:
    payload = {
        "items": [
            {
                "id": 100,
                "rows": [
                    {
                        "date": "2026-05-24",
                        "base": {
                            "shows": 1000,
                            "clicks": 50,
                            "goals": 2,
                            "spent": "1234.56",
                            "cpm": "12.3",
                            "cpc": "24.6",
                            "cpa": "617.28",
                            "ctr": 5.0,
                            "cr": 4.0,
                        },
                    }
                ],
            }
        ]
    }
    rows = map_banner_stats_response(payload, account_key="main")
    assert len(rows) == 1
    assert rows[0]["report_date"] == date(2026, 5, 24)
    assert rows[0]["banner_id"] == 100
    assert rows[0]["shows"] == 1000
    assert rows[0]["spent"] == Decimal("1234.56")
    assert rows[0]["ctr"] == 5.0
