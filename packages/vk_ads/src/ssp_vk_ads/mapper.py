"""Маппинг ответов VK Ads API v2 → dict для upsert."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

_EMPTY_MARKERS = frozenset({"", "--", "—"})


def _parse_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    s = str(value).strip().replace(",", ".")
    if s in _EMPTY_MARKERS:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _parse_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    s = str(value).strip()
    if s in _EMPTY_MARKERS:
        return None
    try:
        return int(float(s.replace(",", ".")))
    except ValueError:
        return None


def _parse_float(value: Any) -> float | None:
    if value is None:
        return None
    s = str(value).strip().replace(",", ".")
    if s in _EMPTY_MARKERS:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_date(value: Any) -> date | None:
    if not value:
        return None
    s = str(value).strip()[:10]
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def _status_str(raw: dict[str, Any]) -> str:
    status = raw.get("status")
    if isinstance(status, str):
        return status.strip()
    if isinstance(status, dict):
        return str(status.get("status") or status.get("code") or "").strip()
    return ""


def map_ad_plan_row(raw: dict[str, Any], *, account_key: str) -> dict[str, Any] | None:
    plan_id = _parse_int(raw.get("id"))
    if plan_id is None:
        return None
    return {
        "id": plan_id,
        "account_key": account_key,
        "name": str(raw.get("name") or "").strip(),
        "status": _status_str(raw),
        "raw_json": raw,
    }


def map_campaign_row(raw: dict[str, Any], *, account_key: str) -> dict[str, Any] | None:
    campaign_id = _parse_int(raw.get("id"))
    if campaign_id is None:
        return None
    ad_plan_id = _parse_int(raw.get("ad_plan_id"))
    return {
        "id": campaign_id,
        "account_key": account_key,
        "ad_plan_id": ad_plan_id,
        "name": str(raw.get("name") or "").strip(),
        "status": _status_str(raw),
        "raw_json": raw,
    }


def map_banner_row(raw: dict[str, Any], *, account_key: str) -> dict[str, Any] | None:
    banner_id = _parse_int(raw.get("id"))
    if banner_id is None:
        return None
    return {
        "id": banner_id,
        "account_key": account_key,
        "campaign_id": _parse_int(raw.get("campaign_id")),
        "ad_group_id": _parse_int(raw.get("ad_group_id")),
        "status": _status_str(raw),
        "raw_json": raw,
    }


def map_banner_stats_response(
    payload: dict[str, Any],
    *,
    account_key: str,
) -> list[dict[str, Any]]:
    """items[].rows[] → плоские строки vk_ads_banner_stats_daily."""
    items = payload.get("items")
    if not isinstance(items, list):
        return []

    mapped: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        banner_id = _parse_int(item.get("id"))
        if banner_id is None:
            continue
        rows = item.get("rows")
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            report_date = _parse_date(row.get("date"))
            if report_date is None:
                continue
            base = row.get("base")
            if not isinstance(base, dict):
                base = {}
            mapped.append(
                {
                    "account_key": account_key,
                    "report_date": report_date,
                    "banner_id": banner_id,
                    "shows": _parse_int(base.get("shows")),
                    "clicks": _parse_int(base.get("clicks")),
                    "goals": _parse_int(base.get("goals")),
                    "spent": _parse_decimal(base.get("spent")),
                    "cpm": _parse_decimal(base.get("cpm")),
                    "cpc": _parse_decimal(base.get("cpc")),
                    "cpa": _parse_decimal(base.get("cpa")),
                    "ctr": _parse_float(base.get("ctr")),
                    "cr": _parse_float(base.get("cr")),
                }
            )
    return mapped


def modified_since_iso(dt: datetime | None) -> str | None:
    """Формат API: YYYY-MM-DD HH:MM:SS (MSK)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def raw_json_dumps(obj: Any) -> dict[str, Any]:
    """Сериализуемый snapshot для JSONB."""
    return json.loads(json.dumps(obj, default=str))
