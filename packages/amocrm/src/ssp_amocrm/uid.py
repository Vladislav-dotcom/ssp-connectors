"""Идентификаторы amoCRM/Kommo: единый префикс account_key для всех сущностей."""

from __future__ import annotations

from typing import Literal

AccountKey = Literal["amo", "kommo"]

ENTITY_KINDS = frozenset(
    {
        "lead",
        "contact",
        "company",
        "user",
        "pipeline",
        "status",
        "tag",
        "task",
        "event",
        "note",
        "cf",
        "loss_reason",
        "source",
    }
)


def crm_uid(account_key: str, kind: str, external_id: int | str) -> str:
    """Формирует глобально уникальный uid: ``amo_lead_19619``."""
    return f"{account_key}_{kind}_{external_id}"


def status_crm_uid(
    account_key: str,
    pipeline_external_id: int,
    status_external_id: int,
) -> str:
    """UID этапа воронки: один external_id статуса в разных pipeline не коллизирует."""
    return f"{account_key}_status_{pipeline_external_id}_{status_external_id}"


def entity_uid_from_api(account_key: str, entity_type: str, external_id: int | str) -> str:
    """Маппинг типа API (leads → lead)."""
    kind = entity_type.rstrip("s") if entity_type.endswith("s") else entity_type
    if kind == "lead":
        kind = "lead"
    elif kind == "contact":
        kind = "contact"
    elif kind == "company":
        kind = "company"
    elif kind == "customer":
        kind = "customer"
    else:
        kind = entity_type.replace("-", "_")
    return crm_uid(account_key, kind, external_id)
