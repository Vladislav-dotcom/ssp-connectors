"""Unit-тесты маппера amoCRM/Kommo."""

from ssp_amocrm.mapper import (
    is_allowed_utm_tracking_field,
    is_pii_field,
    parse_lead_custom_values,
)


def test_utm_tracking_not_pii() -> None:
    assert is_allowed_utm_tracking_field("UTM_SOURCE") is True
    assert is_allowed_utm_tracking_field("utm_campaign") is True
    assert is_allowed_utm_tracking_field("UTM_MEDIUM") is True
    assert is_allowed_utm_tracking_field("UTM_CONTENT") is True
    assert is_allowed_utm_tracking_field("UTM_TERM") is True
    assert is_pii_field("UTM_SOURCE", "tracking_data") is False
    assert is_pii_field("UTM_CAMPAIGN", "tracking_data") is False
    assert is_pii_field("UTM_MEDIUM", "tracking_data") is False
    assert is_pii_field("PHONE", "tracking_data") is True
    assert is_pii_field("TRACKING", "tracking_data") is True


def test_parse_lead_custom_values_utm_tracking() -> None:
    row = {
        "id": 42,
        "custom_fields_values": [
            {
                "field_id": 1151016,
                "field_code": "UTM_SOURCE",
                "field_type": "tracking_data",
                "values": [{"value": "facebook"}],
            },
            {
                "field_id": 1151014,
                "field_code": "UTM_CAMPAIGN",
                "field_type": "tracking_data",
                "values": [{"value": "spring_promo"}],
            },
            {
                "field_id": 1151012,
                "field_code": "UTM_MEDIUM",
                "field_type": "tracking_data",
                "values": [{"value": "cpc"}],
            },
            {
                "field_id": 1151010,
                "field_code": "UTM_CONTENT",
                "field_type": "tracking_data",
                "values": [{"value": "12345678"}],
            },
        ],
    }
    parsed = parse_lead_custom_values("kommo", row)
    by_code = {
        item["field_uid"]: item["value_text"]
        for item in parsed
        if item.get("value_text")
    }
    assert by_code["kommo_cf_1151016"] == "facebook"
    assert by_code["kommo_cf_1151014"] == "spring_promo"
    assert by_code["kommo_cf_1151012"] == "cpc"
    assert by_code["kommo_cf_1151010"] == "12345678"


def test_parse_lead_custom_values_utm_backfill_from_referer() -> None:
    referer = (
        "https://franchise.another-world.com/vr/?utm_source=facebook"
        "&utm_campaign=120242356823260632_usa"
        "&utm_content=987654321&utm_medium=cpc&utm_term=keyword"
    )
    row = {
        "id": 28562672,
        "custom_fields_values": [
            {
                "field_id": 1350894,
                "field_code": "REFERER",
                "field_type": "url",
                "values": [{"value": referer}],
            },
        ],
    }
    parsed = parse_lead_custom_values("kommo", row)
    by_field = {
        item["field_uid"]: item["value_text"]
        for item in parsed
        if item.get("value_text")
    }
    assert by_field["kommo_cf_1151016"] == "facebook"
    assert by_field["kommo_cf_1151014"] == "120242356823260632_usa"
    assert by_field["kommo_cf_1151010"] == "987654321"
    assert by_field["kommo_cf_1151012"] == "cpc"
    assert by_field["kommo_cf_1151018"] == "keyword"
    assert by_field["kommo_cf_1350894"] == referer
