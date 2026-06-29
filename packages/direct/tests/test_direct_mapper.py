"""Unit tests: direct_mapper."""

from decimal import Decimal

from ssp_direct.conversion_goals import (
    GOAL_DEFAULT,
    GOAL_FOREIGN_THANKS,
    DirectConversionGoals,
)
from ssp_direct.mapper import (
    dedupe_ad_stats_rows,
    map_ad_performance_rows,
    map_campaign_row,
    parse_report_tsv,
)


def test_parse_report_tsv_basic() -> None:
    tsv = "Date\tAdId\tClicks\n2026-05-23\t1001\t42\n"
    header, rows = parse_report_tsv(tsv)
    assert header == ["Date", "AdId", "Clicks"]
    assert rows[0]["Clicks"] == "42"


def test_map_ad_performance_rows() -> None:
    tsv = (
        "Date\tAdId\tAdGroupId\tCampaignId\tCampaignName\tImpressions\tClicks\tCost\n"
        "2026-05-23\t1001\t2001\t3001\tTest Camp\t1000\t50\t1234.56\n"
    )
    rows = map_ad_performance_rows(tsv, client_login="")
    assert len(rows) == 1
    row = rows[0]
    assert row["ad_id"] == 1001
    assert row["campaign_id"] == 3001
    assert row["impressions"] == 1000
    assert row["clicks"] == 50
    assert row["cost"] == Decimal("1234.56")


def test_dedupe_ad_stats_rows() -> None:
    from datetime import date

    rows = [
        {
            "client_login": "",
            "report_date": date(2026, 5, 1),
            "ad_id": 1,
            "ad_format": "",
            "campaign_type": "",
            "ad_network_type": "",
            "clicks": 2,
            "cost": Decimal("10"),
            "conversions": Decimal("1"),
        },
        {
            "client_login": "",
            "report_date": date(2026, 5, 1),
            "ad_id": 1,
            "ad_format": "",
            "campaign_type": "",
            "ad_network_type": "",
            "clicks": 3,
            "cost": Decimal("5"),
            "conversions": Decimal("2"),
        },
    ]
    out = dedupe_ad_stats_rows(rows)
    assert len(out) == 1
    assert out[0]["clicks"] == 5
    assert out[0]["cost"] == Decimal("15")
    assert out[0]["conversions"] == Decimal("3")


def test_map_ad_performance_per_campaign_goal() -> None:
    rules = DirectConversionGoals(
        default_goal_id=GOAL_DEFAULT,
        webinar_goal_id=483868034,
        foreign_goal_id=GOAL_FOREIGN_THANKS,
        campaign_overrides={},
        foreign_name_markers=("[foreign]",),
        webinar_name_markers=(),
    )
    tsv = (
        "Date\tAdId\tCampaignId\tCampaignName\tImpressions\tClicks\tCost\t"
        "Conversions_491691528_AUTO\tConversions_470270970_AUTO\n"
        "2026-05-25\t1001\t707971841\tEWO March\t10\t5\t100\t2\t99\n"
        "2026-05-25\t1002\t705526443\tEWO [foreign]\t10\t5\t100\t0\t3\n"
    )
    rows = map_ad_performance_rows(tsv, client_login="", conversion_goals=rules)
    assert rows[0]["conversions"] == Decimal("2")
    assert rows[1]["conversions"] == Decimal("3")


def test_map_ad_performance_master_campaign() -> None:
    """Мастер-кампания: AdId = '--', synthetic ad_id = -campaign_id."""
    tsv = (
        "Date\tAdId\tCampaignId\tCampaignName\tAdFormat\tCampaignType\t"
        "AdNetworkType\tImpressions\tClicks\tCost\n"
        "2026-05-25\t--\t708844503\tMASTER | AT-Only | CPC\tIMAGE\tTEXT_CAMPAIGN\t"
        "AD_NETWORK\t5324\t431\t91.77\n"
    )
    rows = map_ad_performance_rows(tsv, client_login="")
    assert len(rows) == 1
    assert rows[0]["ad_id"] == -708844503
    assert rows[0]["campaign_id"] == 708844503
    assert rows[0]["clicks"] == 431


def test_map_campaign_row() -> None:
    mapped = map_campaign_row(
        {
            "Id": 1,
            "Name": "Camp",
            "Status": "ACCEPTED",
            "State": "ON",
            "Type": "TEXT_CAMPAIGN",
            "StartDate": "2026-01-01",
            "Currency": "RUB",
        },
        client_login="agency-client",
    )
    assert mapped is not None
    assert mapped["id"] == 1
    assert mapped["client_login"] == "agency-client"
    assert mapped["name"] == "Camp"
