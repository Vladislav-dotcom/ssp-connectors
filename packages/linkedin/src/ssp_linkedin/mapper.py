"""Маппинг ответов LinkedIn Marketing API → dict для upsert."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from ssp_linkedin.reports import (
    parse_entity_id_from_urn,
    parse_sponsored_account_id,
)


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


def _parse_date_from_range(date_range: Any) -> date | None:
    if not isinstance(date_range, dict):
        return None
    start = date_range.get("start")
    if not isinstance(start, dict):
        return None
    try:
        return date(
            int(start["year"]),
            int(start["month"]),
            int(start["day"]),
        )
    except (KeyError, TypeError, ValueError):
        return None


def _reference_org_urn(raw: dict[str, Any]) -> str | None:
    ref = raw.get("reference")
    if isinstance(ref, str) and ref.strip():
        return ref.strip()
    return None


def map_ad_account_row(raw: dict[str, Any]) -> dict[str, Any] | None:
    account_id = raw.get("id")
    if account_id is None:
        account_id = parse_sponsored_account_id(str(raw.get("account") or ""))
    parsed = _parse_int(account_id)
    if parsed is None:
        return None
    return {
        "id": parsed,
        "name": str(raw.get("name") or ""),
        "status": str(raw.get("status") or ""),
        "account_type": str(raw.get("type") or ""),
        "currency": str(raw.get("currency") or "") or None,
        "reference_org_urn": _reference_org_urn(raw),
        "raw_json": raw,
    }


def map_campaign_group_row(raw: dict[str, Any], *, account_id: int) -> dict[str, Any] | None:
    gid = _parse_int(raw.get("id"))
    if gid is None:
        return None
    return {
        "id": gid,
        "account_id": account_id,
        "name": str(raw.get("name") or ""),
        "status": str(raw.get("status") or ""),
        "raw_json": raw,
    }


def map_campaign_row(raw: dict[str, Any], *, account_id: int) -> dict[str, Any] | None:
    cid = _parse_int(raw.get("id"))
    if cid is None:
        return None
    campaign_group_id = None
    cg = raw.get("campaignGroup") or raw.get("campaignGroupId")
    if isinstance(cg, str):
        campaign_group_id = parse_entity_id_from_urn(cg)
    elif cg is not None:
        campaign_group_id = _parse_int(cg)
    return {
        "id": cid,
        "account_id": account_id,
        "campaign_group_id": campaign_group_id,
        "name": str(raw.get("name") or ""),
        "status": str(raw.get("status") or ""),
        "campaign_type": str(raw.get("type") or "") or None,
        "objective": str(raw.get("objectiveType") or raw.get("objective") or "") or None,
        "raw_json": raw,
    }


def map_creative_row(raw: dict[str, Any], *, account_id: int) -> dict[str, Any] | None:
    crid = _parse_int(raw.get("id"))
    if crid is None:
        return None
    campaign_id = None
    camp = raw.get("campaign") or raw.get("campaignId")
    if isinstance(camp, str):
        campaign_id = parse_entity_id_from_urn(camp)
    elif camp is not None:
        campaign_id = _parse_int(camp)
    return {
        "id": crid,
        "account_id": account_id,
        "campaign_id": campaign_id,
        "status": str(raw.get("status") or raw.get("intendedStatus") or ""),
        "creative_type": str(raw.get("type") or "") or None,
        "raw_json": raw,
    }


def map_creative_analytics_rows(
    elements: list[dict[str, Any]],
    *,
    account_id: int,
    campaign_id_by_creative: dict[int, int] | None = None,
) -> list[dict[str, Any]]:
    """adAnalytics elements → rows для linkedin_creative_stats_daily."""
    campaign_id_by_creative = campaign_id_by_creative or {}
    rows: list[dict[str, Any]] = []
    for el in elements:
        if not isinstance(el, dict):
            continue
        report_date = _parse_date_from_range(el.get("dateRange"))
        if report_date is None:
            continue
        pivot_values = el.get("pivotValues")
        if not isinstance(pivot_values, list) or not pivot_values:
            continue
        creative_id = parse_entity_id_from_urn(str(pivot_values[0]))
        if creative_id is None:
            continue
        campaign_id = campaign_id_by_creative.get(creative_id)
        rows.append(
            {
                "account_id": account_id,
                "report_date": report_date,
                "creative_id": creative_id,
                "campaign_id": campaign_id,
                "impressions": _parse_int(el.get("impressions")),
                "clicks": _parse_int(el.get("clicks")),
                "cost_usd": _parse_decimal(el.get("costInUsd")),
                "cost_local": _parse_decimal(el.get("costInLocalCurrency")),
                "landing_page_clicks": _parse_int(el.get("landingPageClicks")),
                "external_website_conversions": _parse_int(
                    el.get("externalWebsiteConversions")
                ),
                "external_website_post_click_conversions": _parse_int(
                    el.get("externalWebsitePostClickConversions")
                ),
                "external_website_post_view_conversions": _parse_int(
                    el.get("externalWebsitePostViewConversions")
                ),
                "one_click_leads": _parse_int(el.get("oneClickLeads")),
                "one_click_lead_form_opens": _parse_int(el.get("oneClickLeadFormOpens")),
                "video_views": _parse_int(el.get("videoViews")),
                "video_starts": _parse_int(el.get("videoStarts")),
                "total_engagements": _parse_int(el.get("totalEngagements")),
                "follows": _parse_int(el.get("follows")),
                "likes": _parse_int(el.get("likes")),
                "shares": _parse_int(el.get("shares")),
                "company_page_clicks": _parse_int(el.get("companyPageClicks")),
            }
        )
    return rows
