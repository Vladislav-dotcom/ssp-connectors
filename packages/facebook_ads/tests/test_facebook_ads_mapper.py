"""Unit tests for facebook_ads_mapper."""

from ssp_facebook_ads.mapper import (
    extract_action_counts,
    map_campaign_row,
    map_insights_rows,
)


def test_extract_action_counts() -> None:
    actions = [
        {"action_type": "link_click", "value": "10"},
        {"action_type": "lead", "value": "2"},
        {"action_type": "purchase", "value": "1"},
    ]
    counts = extract_action_counts(actions)
    assert counts["link_clicks"] == 10
    assert counts["leads"] == 2
    assert counts["purchases"] == 1


def test_map_campaign_row() -> None:
    raw = {
        "id": "123",
        "name": "Test Campaign",
        "status": "ACTIVE",
        "effective_status": "ACTIVE",
        "objective": "OUTCOME_LEADS",
    }
    row = map_campaign_row(raw, ad_account_id="999")
    assert row is not None
    assert row["id"] == "123"
    assert row["ad_account_id"] == "999"
    assert row["name"] == "Test Campaign"


def test_map_insights_rows() -> None:
    items = [
        {
            "date_start": "2026-05-24",
            "ad_id": "111",
            "adset_id": "222",
            "campaign_id": "333",
            "campaign_name": "Camp",
            "impressions": "1000",
            "clicks": "50",
            "spend": "123.45",
            "actions": [{"action_type": "link_click", "value": "50"}],
        }
    ]
    rows = map_insights_rows(items, ad_account_id="999")
    assert len(rows) == 1
    assert rows[0]["report_date"].isoformat() == "2026-05-24"
    assert rows[0]["ad_id"] == "111"
    assert rows[0]["link_clicks"] == 50
    assert rows[0]["spend"] is not None
