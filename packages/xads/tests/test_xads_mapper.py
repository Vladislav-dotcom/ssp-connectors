"""Unit tests for xads_mapper."""

from datetime import date

from ssp_xads.mapper import (
    map_campaign_row,
    map_stats_payload,
)


def test_map_campaign_row() -> None:
    row = map_campaign_row(
        {"id": "abc12", "name": "Test", "entity_status": "ACTIVE"},
        account_id="acc1",
    )
    assert row is not None
    assert row["id"] == "abc12"
    assert row["account_id"] == "acc1"
    assert row["name"] == "Test"


def test_map_stats_payload_day_series() -> None:
    payload = {
        "data_type": "stats",
        "time_series_length": 2,
        "data": [
            {
                "id": "pt1",
                "id_data": [
                    {
                        "segment": None,
                        "metrics": {
                            "impressions": [100, 200],
                            "clicks": [10, 20],
                            "billed_charge_local_micro": [5000, 6000],
                        },
                    }
                ],
            }
        ],
    }
    rows = map_stats_payload(
        payload,
        account_id="acc1",
        chunk_from=date(2026, 5, 24),
        chunk_to=date(2026, 5, 25),
        campaign_names={"c1": "Camp"},
        line_item_campaign={"pt1": "c1"},
        line_item_ids={"pt1": "li1"},
    )
    assert len(rows) == 2
    assert rows[0]["report_date"] == date(2026, 5, 24)
    assert rows[0]["impressions"] == 100
    assert rows[0]["spend_micros"] == 5000
    assert rows[1]["clicks"] == 20
    assert rows[0]["campaign_name"] == "Camp"
