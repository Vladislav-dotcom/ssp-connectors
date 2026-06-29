"""UID статусов воронки amoCRM: уникальность per pipeline."""

from ssp_amocrm.uid import status_crm_uid


def test_status_crm_uid_per_pipeline() -> None:
    assert status_crm_uid("amo", 10938362, 142) == "amo_status_10938362_142"
    assert status_crm_uid("kommo", 13833403, 142) == "kommo_status_13833403_142"
    assert status_crm_uid("amo", 10938362, 142) != status_crm_uid("amo", 999, 142)
