"""Маппинг ответов Meta Marketing API → dict для upsert."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

_ACTION_ALIASES: dict[str, str] = {
    "lead": "leads",
    "onsite_conversion.lead_grouped": "leads",
    "link_click": "link_clicks",
    "landing_page_view": "landing_page_views",
    "purchase": "purchases",
    "offsite_conversion.fb_pixel_purchase": "purchases",
}


def _parse_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(float(str(value).strip()))
    except (ValueError, TypeError):
        return None


def _parse_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        return None


def _parse_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return None


def _str_id(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def extract_action_counts(actions: list[Any] | None) -> dict[str, int]:
    """Суммирует value по action_type → extracted columns."""
    result: dict[str, int] = {}
    if not isinstance(actions, list):
        return result
    for item in actions:
        if not isinstance(item, dict):
            continue
        action_type = str(item.get("action_type") or "").strip()
        count = _parse_int(item.get("value"))
        if not action_type or count is None:
            continue
        col = _ACTION_ALIASES.get(action_type)
        if col:
            result[col] = result.get(col, 0) + count
    return result


def map_ad_account_row(raw: dict[str, Any]) -> dict[str, Any] | None:
    raw_id = raw.get("id")
    if not raw_id:
        return None
    from ssp_facebook_ads.reports import normalize_ad_account_id

    business = raw.get("business")
    business_id = None
    if isinstance(business, dict):
        business_id = _str_id(business.get("id"))
    return {
        "id": normalize_ad_account_id(str(raw_id)),
        "name": str(raw.get("name") or ""),
        "account_status": str(raw.get("account_status") or ""),
        "currency": _str_id(raw.get("currency")),
        "timezone_name": _str_id(raw.get("timezone_name")),
        "business_id": business_id,
        "raw_json": raw,
    }


def map_campaign_row(raw: dict[str, Any], *, ad_account_id: str) -> dict[str, Any] | None:
    cid = _str_id(raw.get("id"))
    if not cid:
        return None
    return {
        "id": cid,
        "ad_account_id": ad_account_id,
        "name": str(raw.get("name") or ""),
        "status": str(raw.get("status") or ""),
        "effective_status": str(raw.get("effective_status") or ""),
        "objective": _str_id(raw.get("objective")),
        "daily_budget": _str_id(raw.get("daily_budget")),
        "lifetime_budget": _str_id(raw.get("lifetime_budget")),
        "start_time": _str_id(raw.get("start_time")),
        "stop_time": _str_id(raw.get("stop_time")),
        "raw_json": raw,
    }


def map_adset_row(raw: dict[str, Any], *, ad_account_id: str) -> dict[str, Any] | None:
    sid = _str_id(raw.get("id"))
    if not sid:
        return None
    return {
        "id": sid,
        "ad_account_id": ad_account_id,
        "campaign_id": _str_id(raw.get("campaign_id")),
        "name": str(raw.get("name") or ""),
        "status": str(raw.get("status") or ""),
        "effective_status": str(raw.get("effective_status") or ""),
        "optimization_goal": _str_id(raw.get("optimization_goal")),
        "billing_event": _str_id(raw.get("billing_event")),
        "daily_budget": _str_id(raw.get("daily_budget")),
        "lifetime_budget": _str_id(raw.get("lifetime_budget")),
        "start_time": _str_id(raw.get("start_time")),
        "end_time": _str_id(raw.get("end_time")),
        "raw_json": raw,
    }


def map_ad_row(raw: dict[str, Any], *, ad_account_id: str) -> dict[str, Any] | None:
    aid = _str_id(raw.get("id"))
    if not aid:
        return None
    creative = raw.get("creative")
    creative_id = None
    if isinstance(creative, dict):
        creative_id = _str_id(creative.get("id"))
    return {
        "id": aid,
        "ad_account_id": ad_account_id,
        "adset_id": _str_id(raw.get("adset_id")),
        "campaign_id": _str_id(raw.get("campaign_id")),
        "name": str(raw.get("name") or ""),
        "status": str(raw.get("status") or ""),
        "effective_status": str(raw.get("effective_status") or ""),
        "creative_id": creative_id,
        "raw_json": raw,
    }


def map_insights_rows(
    items: list[dict[str, Any]],
    *,
    ad_account_id: str,
) -> list[dict[str, Any]]:
    """Insights API rows → facebook_ad_stats_daily."""
    mapped: list[dict[str, Any]] = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        report_date = _parse_date(raw.get("date_start"))
        ad_id = _str_id(raw.get("ad_id"))
        if report_date is None or not ad_id:
            continue
        actions = raw.get("actions")
        actions_list = actions if isinstance(actions, list) else None
        extracted = extract_action_counts(actions_list)
        row: dict[str, Any] = {
            "ad_account_id": ad_account_id,
            "report_date": report_date,
            "ad_id": ad_id,
            "adset_id": _str_id(raw.get("adset_id")),
            "campaign_id": _str_id(raw.get("campaign_id")),
            "campaign_name": _str_id(raw.get("campaign_name")),
            "adset_name": _str_id(raw.get("adset_name")),
            "ad_name": _str_id(raw.get("ad_name")),
            "impressions": _parse_int(raw.get("impressions")),
            "clicks": _parse_int(raw.get("clicks")),
            "spend": _parse_decimal(raw.get("spend")),
            "ctr": _parse_decimal(raw.get("ctr")),
            "cpm": _parse_decimal(raw.get("cpm")),
            "cpc": _parse_decimal(raw.get("cpc")),
            "reach": _parse_int(raw.get("reach")),
            "frequency": _parse_decimal(raw.get("frequency")),
            "leads": extracted.get("leads"),
            "link_clicks": extracted.get("link_clicks"),
            "landing_page_views": extracted.get("landing_page_views"),
            "purchases": extracted.get("purchases"),
            "actions_json": actions_list,
            "raw_json": raw,
        }
        mapped.append(row)
    return mapped
