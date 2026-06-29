"""Маппинг ответов Google Ads API (GAQL JSON) → dict для upsert."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from ssp_gads.reports import normalize_customer_id

_MICROS = Decimal("1000000")


def _parse_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(str(value)))
        except ValueError:
            return None


def _parse_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _parse_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return None


def _nested(row: dict[str, Any], *keys: str) -> Any:
    cur: Any = row
    for key in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return cur


def _micros_to_cost(micros: Any) -> Decimal | None:
    parsed = _parse_decimal(micros)
    if parsed is None:
        return None
    return (parsed / _MICROS).quantize(Decimal("0.01"))


def map_campaign_row(row: dict[str, Any], *, customer_id: str) -> dict[str, Any] | None:
    """GAQL row → gads_campaigns."""
    cid = normalize_customer_id(customer_id)
    campaign_id = _parse_int(_nested(row, "campaign", "id"))
    if campaign_id is None:
        return None
    return {
        "id": campaign_id,
        "customer_id": cid,
        "name": str(_nested(row, "campaign", "name") or ""),
        "status": str(_nested(row, "campaign", "status") or ""),
        "channel_type": str(_nested(row, "campaign", "advertisingChannelType")
                           or _nested(row, "campaign", "advertising_channel_type")
                           or ""),
        "start_date": _parse_date(
            _nested(row, "campaign", "startDate")
            or _nested(row, "campaign", "start_date")
        ),
        "end_date": _parse_date(
            _nested(row, "campaign", "endDate") or _nested(row, "campaign", "end_date")
        ),
        "currency_code": (
            str(_nested(row, "customer", "currencyCode")
                or _nested(row, "customer", "currency_code") or "")
            or None
        ),
        "raw_json": row,
    }


def map_ad_group_row(row: dict[str, Any], *, customer_id: str) -> dict[str, Any] | None:
    """GAQL row → gads_ad_groups."""
    cid = normalize_customer_id(customer_id)
    group_id = _parse_int(_nested(row, "adGroup", "id") or _nested(row, "ad_group", "id"))
    if group_id is None:
        return None
    return {
        "id": group_id,
        "customer_id": cid,
        "campaign_id": _parse_int(
            _nested(row, "campaign", "id")
        ),
        "name": str(_nested(row, "adGroup", "name") or _nested(row, "ad_group", "name") or ""),
        "status": str(
            _nested(row, "adGroup", "status") or _nested(row, "ad_group", "status") or ""
        ),
        "type": str(_nested(row, "adGroup", "type") or _nested(row, "ad_group", "type") or ""),
        "raw_json": row,
    }


def map_ad_row(row: dict[str, Any], *, customer_id: str) -> dict[str, Any] | None:
    """GAQL row → gads_ads."""
    cid = normalize_customer_id(customer_id)
    ad_group_ad = row.get("adGroupAd") or row.get("ad_group_ad") or {}
    ad = ad_group_ad.get("ad") if isinstance(ad_group_ad, dict) else {}
    if not isinstance(ad, dict):
        ad = {}
    ad_id = _parse_int(ad.get("id"))
    if ad_id is None:
        return None
    return {
        "ad_id": ad_id,
        "customer_id": cid,
        "ad_group_id": _parse_int(
            _nested(row, "adGroup", "id") or _nested(row, "ad_group", "id")
        ),
        "campaign_id": _parse_int(_nested(row, "campaign", "id")),
        "status": str(ad_group_ad.get("status") or ""),
        "ad_type": str(ad.get("type") or ""),
        "text_fields": ad if ad else None,
        "raw_json": row,
    }


def map_ad_performance_rows(
    rows: list[dict[str, Any]],
    *,
    customer_id: str,
) -> list[dict[str, Any]]:
    """GAQL rows → gads_ad_stats_daily."""
    cid = normalize_customer_id(customer_id)
    mapped: list[dict[str, Any]] = []

    for row in rows:
        report_date = _parse_date(
            _nested(row, "segments", "date")
        )
        ad_group_ad = row.get("adGroupAd") or row.get("ad_group_ad") or {}
        ad = ad_group_ad.get("ad") if isinstance(ad_group_ad, dict) else {}
        ad_id = _parse_int(ad.get("id") if isinstance(ad, dict) else None)
        if report_date is None or ad_id is None:
            continue

        metrics = row.get("metrics") if isinstance(row.get("metrics"), dict) else {}
        cost_micros = metrics.get("costMicros") or metrics.get("cost_micros")

        item: dict[str, Any] = {
            "customer_id": cid,
            "report_date": report_date,
            "ad_id": ad_id,
            "ad_group_id": _parse_int(
                _nested(row, "adGroup", "id") or _nested(row, "ad_group", "id")
            ),
            "campaign_id": _parse_int(_nested(row, "campaign", "id")),
            "campaign_name": str(
                _nested(row, "campaign", "name") or ""
            ).strip()
            or None,
            "ad_network_type": str(
                _nested(row, "segments", "adNetworkType")
                or _nested(row, "segments", "ad_network_type")
                or ""
            ).strip()
            or None,
            "impressions": _parse_int(metrics.get("impressions")),
            "clicks": _parse_int(metrics.get("clicks")),
            "cost": _micros_to_cost(cost_micros),
            "ctr": _parse_decimal(metrics.get("ctr")),
            "avg_cpc": _micros_to_cost(
                metrics.get("averageCpc") or metrics.get("average_cpc")
            ),
            "avg_cpm": _micros_to_cost(
                metrics.get("averageCpm") or metrics.get("average_cpm")
            ),
            "conversions": _parse_decimal(metrics.get("conversions")),
            "conversions_value": _parse_decimal(
                metrics.get("conversionsValue") or metrics.get("conversions_value")
            ),
            "cost_per_conversion": _micros_to_cost(
                metrics.get("costPerConversion") or metrics.get("cost_per_conversion")
            ),
            "all_conversions": _parse_decimal(
                metrics.get("allConversions") or metrics.get("all_conversions")
            ),
            "interactions": _parse_int(metrics.get("interactions")),
        }
        mapped.append(item)

    return mapped


def dedupe_catalog_rows(
    rows: list[dict[str, Any]],
    *,
    key_fields: tuple[str, ...],
) -> list[dict[str, Any]]:
    """Схлопывает дубли UK в одном батче (иначе ON CONFLICT падает)."""
    merged: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        merged[tuple(row.get(field) for field in key_fields)] = row
    return list(merged.values())


_STAT_SUM_INT_COLS = ("impressions", "clicks", "interactions")
_STAT_SUM_DEC_COLS = (
    "cost",
    "ctr",
    "avg_cpc",
    "avg_cpm",
    "conversions",
    "conversions_value",
    "cost_per_conversion",
    "all_conversions",
)


def dedupe_ad_stats_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Агрегирует строки с одним (customer_id, report_date, ad_id) в батче."""
    merged: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        key = (row["customer_id"], row["report_date"], row["ad_id"])
        if key not in merged:
            merged[key] = dict(row)
            continue
        cur = merged[key]
        for col in _STAT_SUM_INT_COLS:
            a, b = cur.get(col), row.get(col)
            if a is None and b is None:
                continue
            cur[col] = int(a or 0) + int(b or 0)
        for col in _STAT_SUM_DEC_COLS:
            a, b = cur.get(col), row.get(col)
            if a is None and b is None:
                continue
            cur[col] = Decimal(a or 0) + Decimal(b or 0)
        if row.get("campaign_name"):
            cur["campaign_name"] = row["campaign_name"]
        networks = {cur.get("ad_network_type"), row.get("ad_network_type")} - {None, ""}
        if len(networks) > 1:
            cur["ad_network_type"] = "MIXED"
    return list(merged.values())
