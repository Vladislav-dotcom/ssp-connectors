"""Маппинг ответов Яндекс.Директ → dict для upsert."""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from ssp_direct.conversion_goals import DirectConversionGoals
from ssp_direct.reports import AD_PERFORMANCE_METRIC_COLUMNS

_DIRECT_TZ = ZoneInfo("Europe/Moscow")

_EMPTY_MARKERS = frozenset({"--", "—", ""})

_GOAL_METRIC_BASES = frozenset(
    {
        "Conversions",
        "ConversionRate",
        "CostPerConversion",
        "Revenue",
        "Profit",
        "GoalsRoi",
    }
)


def _parse_decimal(value: str | None) -> Decimal | None:
    if value is None:
        return None
    s = value.strip().replace(",", ".")
    if s in _EMPTY_MARKERS:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _parse_int(value: str | None) -> int | None:
    if value is None:
        return None
    s = value.strip()
    if s in _EMPTY_MARKERS:
        return None
    try:
        return int(float(s.replace(",", ".")))
    except ValueError:
        return None


def _parse_date(value: str | None) -> date | None:
    if not value or value.strip() in _EMPTY_MARKERS:
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def parse_report_tsv(tsv_text: str) -> tuple[list[str], list[dict[str, str]]]:
    """Парсит TSV отчёт: заголовок + строки как dict[field, value]."""
    text = tsv_text.strip()
    if not text:
        return [], []
    reader = csv.reader(io.StringIO(text), delimiter="\t")
    rows = list(reader)
    if not rows:
        return [], []
    header = [h.strip() for h in rows[0]]
    data: list[dict[str, str]] = []
    for row in rows[1:]:
        if not row or all(not c.strip() for c in row):
            continue
        padded = row + [""] * (len(header) - len(row))
        data.append(dict(zip(header, padded, strict=False)))
    return header, data


def _goal_metric_from_row(
    row: dict[str, str],
    base: str,
    goal_id: int,
) -> Decimal | None:
    """Колонка Conversions_<goalId>_* при Goals в запросе."""
    prefix = f"{base}_{goal_id}_"
    for key, raw in row.items():
        if key.startswith(prefix):
            return _parse_decimal(raw)
    if base in row:
        return _parse_decimal(row.get(base))
    return None


def map_ad_performance_rows(
    tsv_text: str,
    *,
    client_login: str,
    conversion_goals: DirectConversionGoals | None = None,
) -> list[dict[str, Any]]:
    """TSV AD_PERFORMANCE → строки для direct_ad_stats_daily."""
    _, rows = parse_report_tsv(tsv_text)
    mapped: list[dict[str, Any]] = []
    login = (client_login or "").strip()

    for row in rows:
        report_date = _parse_date(row.get("Date"))
        if report_date is None:
            continue
        ad_id = _parse_int(row.get("AdId"))
        campaign_id = _parse_int(row.get("CampaignId"))
        if ad_id is None:
            if campaign_id is None:
                continue
            # Мастер / UPC: в AD_PERFORMANCE_REPORT AdId = "--", строка — агрегат по сегментам
            ad_id = -abs(campaign_id)

        item: dict[str, Any] = {
            "client_login": login,
            "report_date": report_date,
            "ad_id": ad_id,
            "ad_group_id": _parse_int(row.get("AdGroupId")),
            "campaign_id": campaign_id,
            "campaign_name": (row.get("CampaignName") or "").strip() or None,
            "ad_format": (row.get("AdFormat") or "").strip(),
            "campaign_type": (row.get("CampaignType") or "").strip(),
            "ad_network_type": (row.get("AdNetworkType") or "").strip(),
        }
        goal_id = (
            conversion_goals.goal_for_campaign(
                campaign_id,
                str(item.get("campaign_name") or ""),
            )
            if conversion_goals
            else None
        )

        for api_field, col in AD_PERFORMANCE_METRIC_COLUMNS.items():
            if api_field in _GOAL_METRIC_BASES and goal_id is not None:
                item[col] = _goal_metric_from_row(row, api_field, goal_id)
            elif col in ("impressions", "clicks", "bounces", "sessions"):
                item[col] = _parse_int(row.get(api_field))
            else:
                item[col] = _parse_decimal(row.get(api_field))

        if goal_id is not None:
            clicks = item.get("clicks")
            cost = item.get("cost")
            conv = item.get("conversions")
            if conv is not None and clicks and clicks > 0:
                item["conversion_rate"] = (conv * Decimal(100)) / Decimal(clicks)
            else:
                item["conversion_rate"] = None
            if conv is not None and conv > 0 and cost is not None:
                item["cost_per_conversion"] = cost / conv
            else:
                item["cost_per_conversion"] = None

        mapped.append(item)
    return mapped


_STAT_SUM_INT_COLS = ("impressions", "clicks", "bounces", "sessions")
_STAT_SUM_DEC_COLS = (
    "cost",
    "conversions",
    "revenue",
    "profit",
    "weighted_impressions",
)


def _ad_stats_row_key(row: dict[str, Any]) -> tuple[Any, ...]:
    return (
        row["client_login"],
        row["report_date"],
        row["ad_id"],
        row.get("ad_format") or "",
        row.get("campaign_type") or "",
        row.get("ad_network_type") or "",
    )


def dedupe_ad_stats_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Схлопывает дубли UK в одном батче (иначе ON CONFLICT падает)."""
    merged: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        key = _ad_stats_row_key(row)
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

    out = list(merged.values())
    for item in out:
        clicks = item.get("clicks")
        cost = item.get("cost")
        conv = item.get("conversions")
        if conv is not None and clicks and clicks > 0:
            item["conversion_rate"] = (conv * Decimal(100)) / Decimal(clicks)
        if conv is not None and conv > 0 and cost is not None:
            item["cost_per_conversion"] = cost / conv
    return out


def map_campaign_row(raw: dict[str, Any], *, client_login: str) -> dict[str, Any] | None:
    cid = raw.get("Id")
    if cid is None:
        return None
    return {
        "id": int(cid),
        "client_login": (client_login or "").strip(),
        "name": str(raw.get("Name") or ""),
        "status": str(raw.get("Status") or ""),
        "state": str(raw.get("State") or ""),
        "type": str(raw.get("Type") or ""),
        "start_date": _parse_date(str(raw.get("StartDate") or "")),
        "end_date": _parse_date(str(raw.get("EndDate") or "")),
        "currency": str(raw.get("Currency") or "") or None,
        "raw_json": raw,
    }


def map_ad_group_row(raw: dict[str, Any], *, client_login: str) -> dict[str, Any] | None:
    gid = raw.get("Id")
    if gid is None:
        return None
    return {
        "id": int(gid),
        "client_login": (client_login or "").strip(),
        "campaign_id": int(raw["CampaignId"]) if raw.get("CampaignId") is not None else None,
        "name": str(raw.get("Name") or ""),
        "status": str(raw.get("Status") or ""),
        "type": str(raw.get("Type") or ""),
        "raw_json": raw,
    }


def map_ad_row(raw: dict[str, Any], *, client_login: str) -> dict[str, Any] | None:
    aid = raw.get("Id")
    if aid is None:
        return None
    text_fields: dict[str, Any] = {}
    for key in ("TextAd", "DynamicTextAd", "TextImageAd", "MobileAppAd", "CpmBannerAd"):
        if key in raw and raw[key]:
            text_fields[key] = raw[key]

    return {
        "id": int(aid),
        "client_login": (client_login or "").strip(),
        "ad_group_id": int(raw["AdGroupId"]) if raw.get("AdGroupId") is not None else None,
        "campaign_id": int(raw["CampaignId"]) if raw.get("CampaignId") is not None else None,
        "status": str(raw.get("Status") or ""),
        "state": str(raw.get("State") or ""),
        "type": str(raw.get("Type") or ""),
        "subtype": str(raw.get("Subtype") or "") or None,
        "text_fields": text_fields or None,
        "raw_json": raw,
    }


def modified_since_iso(dt: datetime | None) -> str | None:
    """Direct API требует дату с часовым поясом: YYYY-MM-DDTHH:MM:SS+03:00."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    local = dt.astimezone(_DIRECT_TZ)
    offset = local.strftime("%z")  # +0300
    if len(offset) == 5:
        offset = f"{offset[:3]}:{offset[3:]}"
    return local.strftime("%Y-%m-%dT%H:%M:%S") + offset


def compact_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
