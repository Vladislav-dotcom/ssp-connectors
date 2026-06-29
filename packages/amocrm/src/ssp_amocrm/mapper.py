"""Маппинг ответов amoCRM API → dict для upsert (без SQLAlchemy)."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from ssp_amocrm.uid import crm_uid, entity_uid_from_api, status_crm_uid
from ssp_amocrm.utils.utm import extract_utm_param

logger = logging.getLogger(__name__)

SOURCE_PREFIX = "amocrm"

PII_FIELD_CODES = frozenset(
    {
        "PHONE",
        "EMAIL",
        "IM",
        "WEB",
        "ADDRESS",
        "POSITION",
        "BIRTHDAY",
        "PASSPORT",
        "INN",
        "KPP",
        "OGRN",
        "BANK",
        "TRACKING",
    }
)

# UTM tracking_data — единственное исключение из SKIP_FIELD_TYPES (маркетинг-отчёты)
UTM_TRACKING_FIELD_CODES = frozenset(
    {
        "UTM_SOURCE",
        "UTM_CAMPAIGN",
        "UTM_CONTENT",
        "UTM_MEDIUM",
        "UTM_TERM",
    }
)

SKIP_FIELD_TYPES = frozenset(
    {
        "multitext",
        "file",
        "tracking_data",
        "linked_entity",
        "chained_list",
        "smart_address",
        "legal_entity",
        "payer",
        "category",
    }
)

ALLOWED_CF_TYPES = frozenset(
    {
        "text",
        "numeric",
        "select",
        "multiselect",
        "date",
        "date_time",
        "checkbox",
        "url",
        "textarea",
        "price",
    }
)

CHANGES_JSON_MAX_BYTES = 2048
TASK_TEXT_MAX_LEN = 500

KOMMO_REFERER_FIELD_EXT = 1350894
KOMMO_UTM_SOURCE_FIELD_EXT = 1151016
KOMMO_UTM_CAMPAIGN_FIELD_EXT = 1151014
KOMMO_UTM_CONTENT_FIELD_EXT = 1151010
KOMMO_UTM_MEDIUM_FIELD_EXT = 1151012
KOMMO_UTM_TERM_FIELD_EXT = 1151018


def unix_to_dt(raw: Any) -> datetime | None:
    if raw is None:
        return None
    try:
        ts = int(raw)
    except (TypeError, ValueError):
        return None
    if ts <= 0:
        return None
    return datetime.fromtimestamp(ts, tz=UTC)


def _safe_int(raw: Any) -> int | None:
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _embedded_name(row: dict[str, Any], key: str) -> str | None:
    embedded = row.get("_embedded")
    if not isinstance(embedded, dict):
        return None
    obj = embedded.get(key)
    if isinstance(obj, dict):
        name = obj.get("name")
        return str(name)[:256] if name else None
    return None


def is_allowed_utm_tracking_field(code: str | None) -> bool:
    return bool(code and code.upper() in UTM_TRACKING_FIELD_CODES)


def is_pii_field(code: str | None, field_type: str | None) -> bool:
    if code and code.upper() in PII_FIELD_CODES:
        return True
    if field_type and field_type in SKIP_FIELD_TYPES:
        if field_type == "tracking_data" and is_allowed_utm_tracking_field(code):
            return False
        return True
    return False


def parse_custom_field_definition(
    account_key: str,
    row: dict[str, Any],
) -> dict[str, Any] | None:
    ext_id = _safe_int(row.get("id"))
    if ext_id is None:
        return None
    entity_type = str(row.get("entity_type") or "")
    code = row.get("code")
    ftype = row.get("type")
    enums_raw = row.get("enums")
    enums_compact: list[dict[str, Any]] | None = None
    if isinstance(enums_raw, list):
        enums_compact = []
        for e in enums_raw:
            if isinstance(e, dict) and e.get("id") is not None:
                enums_compact.append(
                    {
                        "id": e.get("id"),
                        "value": e.get("value"),
                    }
                )
    return {
        "uid": crm_uid(account_key, "cf", ext_id),
        "account_key": account_key,
        "external_id": ext_id,
        "name": str(row.get("name") or "")[:512],
        "code": str(code)[:128] if code else None,
        "field_type": str(ftype)[:64] if ftype else None,
        "entity_type": entity_type[:32],
        "sort": _safe_int(row.get("sort")),
        "is_predefined": bool(row.get("is_predefined")),
        "enums_json": enums_compact,
    }


def _parse_cf_value(
    account_key: str,
    lead_uid: str,
    field_row: dict[str, Any],
    cf_values: dict[str, Any],
) -> dict[str, Any] | None:
    field_ext = _safe_int(field_row.get("field_id"))
    if field_ext is None:
        return None
    code = field_row.get("field_code")
    ftype = field_row.get("field_type")
    code_str = str(code) if code else None
    ftype_str = str(ftype) if ftype else None
    if is_pii_field(code_str, ftype_str):
        return None
    is_utm_tracking = ftype_str == "tracking_data" and is_allowed_utm_tracking_field(
        code_str
    )
    if ftype_str and ftype_str not in ALLOWED_CF_TYPES and not is_utm_tracking:
        return None

    values = cf_values.get("values")
    if not isinstance(values, list) or not values:
        return None

    value_text: str | None = None
    value_number: Decimal | None = None
    value_bool: bool | None = None
    value_json: Any = None
    enum_external_id: int | None = None

    first = values[0] if values else {}
    if not isinstance(first, dict):
        return None

    if ftype in ("select", "multiselect"):
        enum_external_id = _safe_int(first.get("enum_id"))
        if enum_external_id is None:
            return None
    elif ftype in ("checkbox",):
        value_bool = bool(first.get("value"))
    elif ftype in ("numeric", "price"):
        try:
            value_number = Decimal(str(first.get("value")))
        except (InvalidOperation, TypeError):
            return None
    elif ftype in ("date", "date_time"):
        value_json = {"value": first.get("value")}
    else:
        raw_val = first.get("value")
        if raw_val is None:
            return None
        value_text = str(raw_val)[:2000]

    if not any(
        x is not None
        for x in (value_text, value_number, value_bool, value_json, enum_external_id)
    ):
        return None

    return {
        "entity_uid": lead_uid,
        "field_uid": crm_uid(account_key, "cf", field_ext),
        "account_key": account_key,
        "enum_external_id": enum_external_id,
        "value_text": value_text,
        "value_number": value_number,
        "value_bool": value_bool,
        "value_json": value_json,
    }


def _append_kommo_utm_from_referer(
    account_key: str,
    lead_uid: str,
    values: list[dict[str, Any]],
) -> None:
    """Дополняет tracking UTM из REFERER, если в API нет tracking_data."""
    if account_key != "kommo":
        return

    referer_uid = crm_uid(account_key, "cf", KOMMO_REFERER_FIELD_EXT)
    source_uid = crm_uid(account_key, "cf", KOMMO_UTM_SOURCE_FIELD_EXT)
    campaign_uid = crm_uid(account_key, "cf", KOMMO_UTM_CAMPAIGN_FIELD_EXT)
    content_uid = crm_uid(account_key, "cf", KOMMO_UTM_CONTENT_FIELD_EXT)
    medium_uid = crm_uid(account_key, "cf", KOMMO_UTM_MEDIUM_FIELD_EXT)
    term_uid = crm_uid(account_key, "cf", KOMMO_UTM_TERM_FIELD_EXT)

    referer_url: str | None = None
    has_source = False
    has_campaign = False
    has_content = False
    has_medium = False
    has_term = False
    for item in values:
        field_uid = item.get("field_uid")
        if field_uid == referer_uid:
            referer_url = item.get("value_text")
        elif field_uid == source_uid and item.get("value_text"):
            has_source = True
        elif field_uid == campaign_uid and item.get("value_text"):
            has_campaign = True
        elif field_uid == content_uid and item.get("value_text"):
            has_content = True
        elif field_uid == medium_uid and item.get("value_text"):
            has_medium = True
        elif field_uid == term_uid and item.get("value_text"):
            has_term = True

    if not referer_url:
        return

    base = {
        "entity_uid": lead_uid,
        "account_key": account_key,
        "enum_external_id": None,
        "value_number": None,
        "value_bool": None,
        "value_json": None,
    }

    referer_utm: list[tuple[str, str, bool]] = [
        ("utm_source", source_uid, has_source),
        ("utm_campaign", campaign_uid, has_campaign),
        ("utm_content", content_uid, has_content),
        ("utm_medium", medium_uid, has_medium),
        ("utm_term", term_uid, has_term),
    ]
    for param, field_uid, already_has in referer_utm:
        if already_has:
            continue
        utm_value = extract_utm_param(referer_url, param)
        if utm_value:
            values.append(
                {
                    **base,
                    "field_uid": field_uid,
                    "value_text": utm_value[:2000],
                }
            )


def parse_lead_custom_values(
    account_key: str,
    row: dict[str, Any],
) -> list[dict[str, Any]]:
    lead_ext = _safe_int(row.get("id"))
    if lead_ext is None:
        return []
    lead_uid = crm_uid(account_key, "lead", lead_ext)
    cf_list = row.get("custom_fields_values")
    if not isinstance(cf_list, list):
        return []
    out: list[dict[str, Any]] = []
    for item in cf_list:
        if not isinstance(item, dict):
            continue
        parsed = _parse_cf_value(account_key, lead_uid, item, item)
        if parsed:
            out.append(parsed)
    _append_kommo_utm_from_referer(account_key, lead_uid, out)
    return out


def parse_pipeline(
    account_key: str,
    row: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    ext_id = _safe_int(row.get("id"))
    if ext_id is None:
        return {}, []
    pipeline_uid = crm_uid(account_key, "pipeline", ext_id)
    pipeline = {
        "uid": pipeline_uid,
        "account_key": account_key,
        "external_id": ext_id,
        "name": str(row.get("name") or "")[:512],
        "sort": _safe_int(row.get("sort")),
        "is_main": bool(row.get("is_main")),
    }
    statuses: list[dict[str, Any]] = []
    embedded = row.get("_embedded")
    if isinstance(embedded, dict):
        raw_statuses = embedded.get("statuses")
        if isinstance(raw_statuses, list):
            for st in raw_statuses:
                if not isinstance(st, dict):
                    continue
                st_ext = _safe_int(st.get("id"))
                if st_ext is None:
                    continue
                statuses.append(
                    {
                        "uid": status_crm_uid(account_key, ext_id, st_ext),
                        "account_key": account_key,
                        "external_id": st_ext,
                        "pipeline_uid": pipeline_uid,
                        "pipeline_external_id": ext_id,
                        "name": str(st.get("name") or "")[:256],
                        "sort": _safe_int(st.get("sort")),
                        "color": str(st.get("color") or "")[:32] if st.get("color") else None,
                        "status_type": str(st.get("type") or "")[:32] or None,
                    }
                )
    return pipeline, statuses


def _user_group_fields(row: dict[str, Any]) -> tuple[int | None, str | None]:
    """ID и название группы из rights.group_id и _embedded.groups (with=group)."""
    rights = row.get("rights")
    group_id = _safe_int(row.get("group_id"))
    if isinstance(rights, dict):
        group_id = _safe_int(rights.get("group_id")) or group_id

    groups: list[dict[str, Any]] = []
    embedded = row.get("_embedded")
    if isinstance(embedded, dict):
        raw_groups = embedded.get("groups")
        if isinstance(raw_groups, list):
            groups = [g for g in raw_groups if isinstance(g, dict)]

    group_name: str | None = None
    if groups:
        if group_id is not None:
            for g in groups:
                if _safe_int(g.get("id")) == group_id:
                    group_name = str(g.get("name") or "")[:256] or None
                    break
        if group_name is None:
            group_name = str(groups[0].get("name") or "")[:256] or None

    return group_id, group_name


def parse_user(account_key: str, row: dict[str, Any]) -> dict[str, Any] | None:
    ext_id = _safe_int(row.get("id"))
    if ext_id is None:
        return None
    group_external_id, group_name = _user_group_fields(row)
    rights = row.get("rights")
    is_active = bool(row.get("is_active", True))
    if isinstance(rights, dict) and "is_active" in rights:
        is_active = bool(rights.get("is_active"))
    return {
        "uid": crm_uid(account_key, "user", ext_id),
        "account_key": account_key,
        "external_id": ext_id,
        "name": str(row.get("name") or "")[:256],
        "is_active": is_active,
        "group_external_id": group_external_id,
        "group_name": group_name,
    }


def parse_lead(account_key: str, row: dict[str, Any]) -> dict[str, Any] | None:
    ext_id = _safe_int(row.get("id"))
    if ext_id is None:
        return None
    pipeline_ext = _safe_int(row.get("pipeline_id"))
    status_ext = _safe_int(row.get("status_id"))
    resp_ext = _safe_int(row.get("responsible_user_id"))
    source_ext = _safe_int(row.get("source_id"))
    loss_ext = _safe_int(row.get("loss_reason_id"))
    price_raw = row.get("price")
    price: Decimal | None = None
    if price_raw is not None:
        try:
            price = Decimal(str(price_raw))
        except (InvalidOperation, TypeError):
            price = None
    labor = _safe_int(row.get("labor_cost"))
    return {
        "uid": crm_uid(account_key, "lead", ext_id),
        "account_key": account_key,
        "external_id": ext_id,
        "name": str(row.get("name") or "")[:512],
        "price": price,
        "pipeline_uid": crm_uid(account_key, "pipeline", pipeline_ext)
        if pipeline_ext
        else None,
        "status_uid": (
            status_crm_uid(account_key, pipeline_ext, status_ext)
            if pipeline_ext is not None and status_ext is not None
            else None
        ),
        "responsible_user_uid": crm_uid(account_key, "user", resp_ext)
        if resp_ext
        else None,
        "source_uid": crm_uid(account_key, "source", source_ext) if source_ext else None,
        "loss_reason_uid": crm_uid(account_key, "loss_reason", loss_ext)
        if loss_ext
        else None,
        "source_name": _embedded_name(row, "source"),
        "loss_reason_name": _embedded_name(row, "loss_reason"),
        "created_at": unix_to_dt(row.get("created_at")),
        "updated_at": unix_to_dt(row.get("updated_at")),
        "closed_at": unix_to_dt(row.get("closed_at")),
        "closest_task_at": unix_to_dt(row.get("closest_task_at")),
        "score": _safe_int(row.get("score")),
        "labor_cost": labor,
        "is_deleted": bool(row.get("is_deleted")),
    }


def parse_contact(account_key: str, row: dict[str, Any]) -> dict[str, Any] | None:
    ext_id = _safe_int(row.get("id"))
    if ext_id is None:
        return None
    resp_ext = _safe_int(row.get("responsible_user_id"))
    return {
        "uid": crm_uid(account_key, "contact", ext_id),
        "account_key": account_key,
        "external_id": ext_id,
        "responsible_user_uid": crm_uid(account_key, "user", resp_ext)
        if resp_ext
        else None,
        "created_at": unix_to_dt(row.get("created_at")),
        "updated_at": unix_to_dt(row.get("updated_at")),
        "is_deleted": bool(row.get("is_deleted")),
    }


def parse_company(account_key: str, row: dict[str, Any]) -> dict[str, Any] | None:
    ext_id = _safe_int(row.get("id"))
    if ext_id is None:
        return None
    resp_ext = _safe_int(row.get("responsible_user_id"))
    return {
        "uid": crm_uid(account_key, "company", ext_id),
        "account_key": account_key,
        "external_id": ext_id,
        "name": str(row.get("name") or "")[:512],
        "responsible_user_uid": crm_uid(account_key, "user", resp_ext)
        if resp_ext
        else None,
        "created_at": unix_to_dt(row.get("created_at")),
        "updated_at": unix_to_dt(row.get("updated_at")),
        "is_deleted": bool(row.get("is_deleted")),
    }


def parse_task(account_key: str, row: dict[str, Any]) -> dict[str, Any] | None:
    ext_id = _safe_int(row.get("id"))
    if ext_id is None:
        return None
    entity_ext = _safe_int(row.get("entity_id"))
    entity_type = str(row.get("entity_type") or "")
    resp_ext = _safe_int(row.get("responsible_user_id"))
    text = str(row.get("text") or "")[:TASK_TEXT_MAX_LEN]
    return {
        "uid": crm_uid(account_key, "task", ext_id),
        "account_key": account_key,
        "external_id": ext_id,
        "entity_uid": entity_uid_from_api(account_key, entity_type, entity_ext)
        if entity_ext is not None
        else None,
        "entity_type": entity_type[:32] or None,
        "responsible_user_uid": crm_uid(account_key, "user", resp_ext)
        if resp_ext
        else None,
        "task_type_external_id": _safe_int(row.get("task_type_id")),
        "is_completed": bool(row.get("is_completed")),
        "complete_till": unix_to_dt(row.get("complete_till")),
        "duration": _safe_int(row.get("duration")),
        "text": text or None,
        "created_at": unix_to_dt(row.get("created_at")),
        "updated_at": unix_to_dt(row.get("updated_at")),
    }


def parse_entity_link(
    account_key: str,
    from_entity_type: str,
    from_entity_id: int,
    link_row: dict[str, Any],
) -> dict[str, Any] | None:
    to_type = str(link_row.get("to_entity_type") or "")
    to_id = _safe_int(link_row.get("to_entity_id"))
    if not to_type or to_id is None:
        return None
    from_ext = _safe_int(link_row.get("entity_id")) or from_entity_id
    from_uid = entity_uid_from_api(account_key, from_entity_type, from_ext)
    to_uid = entity_uid_from_api(account_key, to_type, to_id)
    meta = link_row.get("metadata")
    main_contact = None
    if isinstance(meta, dict):
        main_contact = meta.get("main_contact")
    return {
        "account_key": account_key,
        "from_entity_uid": from_uid,
        "from_entity_type": from_entity_type[:32],
        "to_entity_uid": to_uid,
        "to_entity_type": to_type[:32],
        "is_main_contact": bool(main_contact) if main_contact is not None else None,
    }


def parse_tags_from_entity(
    account_key: str,
    entity_type: str,
    entity_id: int,
    row: dict[str, Any],
) -> list[dict[str, Any]]:
    embedded = row.get("_embedded")
    if not isinstance(embedded, dict):
        return []
    tags = embedded.get("tags")
    if not isinstance(tags, list):
        return []
    entity_uid = entity_uid_from_api(account_key, entity_type, entity_id)
    out: list[dict[str, Any]] = []
    for tag in tags:
        if not isinstance(tag, dict):
            continue
        tag_ext = _safe_int(tag.get("id"))
        if tag_ext is None:
            continue
        out.append(
            {
                "entity_uid": entity_uid,
                "tag_uid": crm_uid(account_key, "tag", tag_ext),
                "tag_external_id": tag_ext,
                "account_key": account_key,
                "tag_name": str(tag.get("name") or "")[:256],
                "tag_color": str(tag.get("color") or "")[:32] if tag.get("color") else None,
            }
        )
    return out


def _extract_lead_status(
    values: Any,
) -> tuple[int | None, int | None]:
    if not isinstance(values, list) or not values:
        return None, None
    first = values[0]
    if not isinstance(first, dict):
        return None, None
    st = first.get("lead_status")
    if not isinstance(st, dict):
        return None, None
    return _safe_int(st.get("id")), _safe_int(st.get("pipeline_id"))


def parse_lead_status_changed_event(
    account_key: str,
    row: dict[str, Any],
) -> dict[str, Any] | None:
    event_id = row.get("id")
    if not event_id:
        return None
    if row.get("type") != "lead_status_changed":
        return None
    lead_ext = _safe_int(row.get("entity_id"))
    if lead_ext is None:
        return None
    after_id, after_pipe = _extract_lead_status(row.get("value_after"))
    before_id, before_pipe = _extract_lead_status(row.get("value_before"))
    pipe_ext = after_pipe or before_pipe
    created_by = _safe_int(row.get("created_by"))
    return {
        "event_uid": crm_uid(account_key, "event", str(event_id)),
        "account_key": account_key,
        "lead_external_id": lead_ext,
        "lead_uid": crm_uid(account_key, "lead", lead_ext),
        "created_at": unix_to_dt(row.get("created_at")),
        "status_before_uid": (
            status_crm_uid(account_key, before_pipe, before_id)
            if before_pipe is not None and before_id is not None
            else None
        ),
        "status_after_uid": (
            status_crm_uid(account_key, after_pipe, after_id)
            if after_pipe is not None and after_id is not None
            else None
        ),
        "pipeline_uid": crm_uid(account_key, "pipeline", pipe_ext) if pipe_ext else None,
        "created_by_uid": crm_uid(account_key, "user", created_by)
        if created_by
        else None,
    }


def _cap_changes_json(value_before: Any, value_after: Any) -> dict[str, Any] | None:
    payload = {"value_before": value_before, "value_after": value_after}
    try:
        raw = json.dumps(payload, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return None
    if len(raw.encode("utf-8")) > CHANGES_JSON_MAX_BYTES:
        return {"truncated": True, "size": len(raw.encode("utf-8"))}
    return payload


def parse_event(account_key: str, row: dict[str, Any]) -> dict[str, Any] | None:
    event_id = row.get("id")
    if not event_id:
        return None
    if row.get("type") == "lead_status_changed":
        return None
    entity_ext = _safe_int(row.get("entity_id"))
    entity_type = str(row.get("entity_type") or "")
    created_by = _safe_int(row.get("created_by"))
    return {
        "uid": crm_uid(account_key, "event", str(event_id)),
        "account_key": account_key,
        "external_id": str(event_id),
        "event_type": str(row.get("type") or "")[:64],
        "entity_uid": entity_uid_from_api(account_key, entity_type, entity_ext)
        if entity_ext is not None
        else None,
        "entity_type": entity_type[:32] or None,
        "created_by_uid": crm_uid(account_key, "user", created_by)
        if created_by
        else None,
        "created_at": unix_to_dt(row.get("created_at")),
        "changes_json": _cap_changes_json(row.get("value_before"), row.get("value_after")),
    }


def parse_note(
    account_key: str,
    entity_type: str,
    row: dict[str, Any],
) -> dict[str, Any] | None:
    ext_id = _safe_int(row.get("id"))
    if ext_id is None:
        return None
    note_type = str(row.get("note_type") or "")
    if note_type not in ("call_in", "call_out"):
        return None
    entity_ext = _safe_int(row.get("entity_id"))
    if entity_ext is None:
        return None
    params = row.get("params")
    duration_sec: int | None = None
    call_status: int | None = None
    call_source: str | None = None
    if isinstance(params, dict):
        duration_sec = _safe_int(params.get("duration"))
        call_status = _safe_int(params.get("call_status"))
        src = params.get("source")
        call_source = str(src)[:64] if src else None
    resp_ext = _safe_int(row.get("responsible_user_id"))
    created_by = _safe_int(row.get("created_by"))
    return {
        "uid": crm_uid(account_key, "note", ext_id),
        "account_key": account_key,
        "external_id": ext_id,
        "entity_uid": entity_uid_from_api(account_key, entity_type, entity_ext),
        "entity_type": entity_type[:32],
        "note_type": note_type,
        "duration_sec": duration_sec,
        "call_status": call_status,
        "call_source": call_source,
        "responsible_user_uid": crm_uid(account_key, "user", resp_ext)
        if resp_ext
        else None,
        "created_by_uid": crm_uid(account_key, "user", created_by)
        if created_by
        else None,
        "created_at": unix_to_dt(row.get("created_at")),
        "updated_at": unix_to_dt(row.get("updated_at")),
    }
