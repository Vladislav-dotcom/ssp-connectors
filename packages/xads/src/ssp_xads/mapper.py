"""Маппинг ответов X Ads API → dict для upsert."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any


def _str_id(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _parse_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, list):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _metric_at_index(metrics: dict[str, Any], key: str, index: int) -> int | None:
    raw = metrics.get(key)
    if not isinstance(raw, list) or index >= len(raw):
        return None
    return _parse_int(raw[index])


def map_campaign_row(raw: dict[str, Any], *, account_id: str) -> dict[str, Any] | None:
    cid = _str_id(raw.get("id"))
    if not cid:
        return None
    return {
        "id": cid,
        "account_id": account_id,
        "name": str(raw.get("name") or ""),
        "entity_status": str(raw.get("entity_status") or raw.get("status") or ""),
        "objective": _str_id(raw.get("objective")),
        "currency": _str_id(raw.get("currency")),
        "raw_json": raw,
    }


def map_line_item_row(raw: dict[str, Any], *, account_id: str) -> dict[str, Any] | None:
    lid = _str_id(raw.get("id"))
    if not lid:
        return None
    return {
        "id": lid,
        "account_id": account_id,
        "campaign_id": _str_id(raw.get("campaign_id")),
        "name": str(raw.get("name") or ""),
        "entity_status": str(raw.get("entity_status") or raw.get("status") or ""),
        "objective": _str_id(raw.get("objective")),
        "raw_json": raw,
    }


def map_promoted_tweet_row(raw: dict[str, Any], *, account_id: str) -> dict[str, Any] | None:
    pid = _str_id(raw.get("id"))
    if not pid:
        return None
    return {
        "id": pid,
        "account_id": account_id,
        "line_item_id": _str_id(raw.get("line_item_id")),
        "campaign_id": _str_id(raw.get("campaign_id")),
        "tweet_id": _str_id(raw.get("tweet_id")),
        "entity_status": str(raw.get("entity_status") or raw.get("status") or ""),
        "raw_json": raw,
    }


def map_stats_payload(
    payload: dict[str, Any],
    *,
    account_id: str,
    chunk_from: date,
    chunk_to: date,
    campaign_names: dict[str, str],
    line_item_campaign: dict[str, str],
    line_item_ids: dict[str, str],
) -> list[dict[str, Any]]:
    """Разбор gzip JSON async/sync stats → строки xads_ad_stats_daily."""
    data = payload.get("data")
    if not isinstance(data, list):
        return []

    num_days = (chunk_to - chunk_from).days + 1
    rows: list[dict[str, Any]] = []

    for entity_block in data:
        if not isinstance(entity_block, dict):
            continue
        promoted_id = _str_id(entity_block.get("id"))
        if not promoted_id:
            continue
        id_data = entity_block.get("id_data")
        if not isinstance(id_data, list):
            continue
        for segment_block in id_data:
            if not isinstance(segment_block, dict):
                continue
            metrics = segment_block.get("metrics")
            if not isinstance(metrics, dict):
                continue
            series_len = payload.get("time_series_length")
            if isinstance(series_len, int) and series_len > 0:
                length = series_len
            else:
                impressions = metrics.get("impressions")
                length = len(impressions) if isinstance(impressions, list) else num_days
            length = min(length, num_days)

            line_item_id = line_item_ids.get(promoted_id)
            campaign_id = line_item_campaign.get(promoted_id or "") or (
                line_item_campaign.get(line_item_id or "") if line_item_id else None
            )
            if not campaign_id and line_item_id:
                campaign_id = line_item_campaign.get(line_item_id)
            campaign_name = campaign_names.get(campaign_id or "") if campaign_id else None

            for day_index in range(length):
                report_date = chunk_from + timedelta(days=day_index)
                if report_date > chunk_to:
                    break
                impressions = _metric_at_index(metrics, "impressions", day_index)
                clicks = _metric_at_index(metrics, "clicks", day_index)
                if impressions is None and clicks is None:
                    spend = _metric_at_index(metrics, "billed_charge_local_micro", day_index)
                    if spend is None:
                        continue
                rows.append(
                    {
                        "account_id": account_id,
                        "report_date": report_date,
                        "promoted_tweet_id": promoted_id,
                        "line_item_id": line_item_id,
                        "campaign_id": campaign_id,
                        "campaign_name": campaign_name,
                        "placement": "ALL_ON_TWITTER",
                        "impressions": impressions,
                        "clicks": clicks,
                        "engagements": _metric_at_index(metrics, "engagements", day_index),
                        "likes": _metric_at_index(metrics, "likes", day_index),
                        "retweets": _metric_at_index(metrics, "retweets", day_index),
                        "replies": _metric_at_index(metrics, "replies", day_index),
                        "follows": _metric_at_index(metrics, "follows", day_index),
                        "url_clicks": _metric_at_index(metrics, "url_clicks", day_index),
                        "billed_engagements": _metric_at_index(
                            metrics, "billed_engagements", day_index
                        ),
                        "spend_micros": _metric_at_index(
                            metrics, "billed_charge_local_micro", day_index
                        ),
                    }
                )
    return rows


def build_promoted_tweet_lookups(
    promoted_rows: list[dict[str, Any]],
    line_item_rows: list[dict[str, Any]],
    campaign_rows: list[dict[str, Any]],
) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """campaign_name, promoted→campaign, promoted→line_item."""
    campaign_names = {r["id"]: r.get("name") or "" for r in campaign_rows if r.get("id")}
    line_to_campaign = {
        r["id"]: r.get("campaign_id") for r in line_item_rows if r.get("id")
    }
    promoted_line: dict[str, str] = {}
    promoted_campaign: dict[str, str] = {}
    for row in promoted_rows:
        pid = row.get("id")
        if not pid:
            continue
        lid = row.get("line_item_id")
        if lid:
            promoted_line[pid] = lid
        cid = row.get("campaign_id") or (line_to_campaign.get(lid or "") if lid else None)
        if cid:
            promoted_campaign[pid] = cid
    return campaign_names, promoted_campaign, promoted_line
