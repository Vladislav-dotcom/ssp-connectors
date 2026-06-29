"""Тесты uid amoCRM / Kommo."""

from ssp_amocrm.uid import crm_uid, entity_uid_from_api


def test_crm_uid_format():
    assert crm_uid("amo", "lead", 19619) == "amo_lead_19619"
    assert crm_uid("kommo", "event", "evt-1") == "kommo_event_evt-1"


def test_entity_uid_from_api_plural():
    assert entity_uid_from_api("amo", "leads", 42) == "amo_lead_42"
    assert entity_uid_from_api("kommo", "contacts", 7) == "kommo_contact_7"


def test_sync_floor_dev_uses_max_of_start_date_and_rolling_window():
    from datetime import UTC, date, datetime, time, timedelta
    from unittest.mock import MagicMock
    from zoneinfo import ZoneInfo

    from ssp_amocrm.reference.connector import AmoCrmConnector

    conn = AmoCrmConnector()
    conn.settings = MagicMock()
    conn.settings.is_production = False
    conn.settings.AMOCRM_SYNC_START_DATE = date(2026, 4, 1)
    conn.settings.AMOCRM_DEV_HISTORY_MONTHS = 2

    floor = conn._sync_floor_unix()
    rolling = int((datetime.now(UTC) - timedelta(days=60)).timestamp())
    start_ts = int(
        datetime.combine(date(2026, 4, 1), time.min, tzinfo=ZoneInfo("Europe/Moscow"))
        .astimezone(UTC)
        .timestamp()
    )
    assert floor == max(start_ts, rolling)


def test_incremental_from_unix_first_and_delta():
    from datetime import UTC, datetime, timedelta
    from unittest.mock import MagicMock

    from ssp_amocrm.reference.connector import AmoCrmConnector

    conn = AmoCrmConnector()
    conn.settings = MagicMock()
    conn.settings.is_production = True
    conn.settings.AMOCRM_SYNC_START_DATE = datetime(2026, 1, 1).date()
    conn.settings.AMOCRM_DEV_HISTORY_MONTHS = 2
    conn.settings.AMOCRM_SYNC_LOOKBACK_HOURS = 6

    floor = conn._sync_floor_unix()
    assert conn._incremental_from_unix(None) == floor

    now = int(datetime.now(UTC).timestamp())
    cursor = now - 3600
    inc = conn._incremental_from_unix(cursor)
    lookback = conn._lookback_unix()
    assert inc >= floor
    assert inc <= min(cursor - 1800, lookback) + 1
    assert inc >= lookback - 60


def test_parse_entity_link_bulk_row():
    from ssp_amocrm.mapper import parse_entity_link

    row = {
        "entity_id": 7593303,
        "entity_type": "leads",
        "to_entity_id": 11069775,
        "to_entity_type": "contacts",
        "metadata": {"main_contact": True},
    }
    parsed = parse_entity_link("amo", "leads", 0, row)
    assert parsed is not None
    assert parsed["from_entity_uid"] == "amo_lead_7593303"
    assert parsed["to_entity_uid"] == "amo_contact_11069775"
    assert parsed["is_main_contact"] is True
