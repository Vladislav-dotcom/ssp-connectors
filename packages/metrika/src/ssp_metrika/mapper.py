"""Маппинг ответов API Яндекс.Метрики в строки БД."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Any


def _parse_api_date(raw: str) -> date | None:
    if not raw:
        return None
    text = raw.strip()[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def normalize_dimensions(dimensions: list[Any]) -> list[dict[str, str | None]]:
    out: list[dict[str, str | None]] = []
    for item in dimensions or []:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "id": str(item.get("id")) if item.get("id") is not None else None,
                "name": str(item.get("name")) if item.get("name") is not None else None,
            }
        )
    return out


def split_date_and_profile_dimensions(
    dimensions: list[Any],
) -> tuple[date | None, list[dict[str, str | None]]]:
    """Первый dimension ym:s:date → report_date; остальные — ключ строки."""
    dims_norm = normalize_dimensions(dimensions)
    if not dims_norm:
        return None, []
    first = dims_norm[0]
    day = _parse_api_date(str(first.get("name") or ""))
    if day is not None:
        return day, dims_norm[1:]
    return None, dims_norm


def build_dimension_key(dimensions: list[dict[str, str | None]]) -> str:
    payload = json.dumps(dimensions, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:32]


def parse_bytime_daily_rows(
    counter_id: int,
    response: dict[str, Any],
    metric_names: tuple[str, ...],
) -> list[dict[str, Any]]:
    data = response.get("data")
    if not isinstance(data, list):
        return []

    intervals = response.get("time_intervals")
    if not isinstance(intervals, list):
        intervals = []

    rows: list[dict[str, Any]] = []
    sampled = bool(response.get("sampled"))
    sample_share = response.get("sample_share")

    for idx, point in enumerate(data):
        if not isinstance(point, dict):
            continue
        metrics_raw = point.get("metrics")
        if not isinstance(metrics_raw, list):
            continue
        day: date | None = None
        dims = point.get("dimensions")
        if isinstance(dims, list) and dims:
            first = dims[0]
            if isinstance(first, dict) and first.get("name"):
                day = _parse_api_date(str(first["name"]))
        if day is None and idx < len(intervals):
            interval = intervals[idx]
            if isinstance(interval, list) and interval:
                day = _parse_api_date(str(interval[0]))
        if day is None:
            continue

        metrics_dict: dict[str, float | int | None] = {}
        for i, name in enumerate(metric_names):
            if i < len(metrics_raw):
                val = metrics_raw[i]
                if isinstance(val, (int, float)):
                    metrics_dict[name] = val
                elif val is None:
                    metrics_dict[name] = None
                else:
                    try:
                        metrics_dict[name] = float(val)
                    except (TypeError, ValueError):
                        metrics_dict[name] = None

        rows.append(
            {
                "counter_id": counter_id,
                "report_date": day,
                "visits": metrics_dict.get("visits"),
                "users": metrics_dict.get("users"),
                "bounce_rate": metrics_dict.get("bounce_rate"),
                "page_depth": metrics_dict.get("page_depth"),
                "avg_visit_duration_seconds": metrics_dict.get(
                    "avg_visit_duration_seconds"
                ),
                "sampled": sampled,
                "sample_share": float(sample_share) if sample_share is not None else None,
            }
        )
    return rows


def parse_stat_table_rows(
    counter_id: int,
    report_key: str,
    fallback_date: date,
    response: dict[str, Any],
    metric_offset: int = 0,
) -> list[dict[str, Any]]:
    data = response.get("data")
    if not isinstance(data, list):
        return []

    sampled = bool(response.get("sampled"))
    sample_share = response.get("sample_share")
    query = response.get("query") if isinstance(response.get("query"), dict) else {}
    query_metrics = query.get("metrics") if isinstance(query.get("metrics"), list) else []

    rows: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        raw_dims = item.get("dimensions") if isinstance(item.get("dimensions"), list) else []
        report_date, profile_dims = split_date_and_profile_dimensions(raw_dims)
        if report_date is None:
            report_date = fallback_date

        metrics_raw = item.get("metrics")
        if not isinstance(metrics_raw, list):
            continue
        metrics_payload: dict[str, Any] = {
            "values": metrics_raw,
            "sampled": sampled,
            "sample_share": float(sample_share) if sample_share is not None else None,
        }
        if query_metrics:
            named: dict[str, Any] = {}
            for i, m_key in enumerate(query_metrics):
                idx = metric_offset + i
                if idx < len(metrics_raw):
                    named[str(m_key)] = metrics_raw[idx]
            metrics_payload["named"] = named

        rows.append(
            {
                "counter_id": counter_id,
                "report_key": report_key,
                "report_date": report_date,
                "dimension_key": build_dimension_key(profile_dims),
                "dimension_values": profile_dims,
                "metrics": metrics_payload,
            }
        )
    return rows


def parse_goals(counter_id: int, goals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for g in goals:
        goal_id = g.get("id")
        if goal_id is None:
            continue
        rows.append(
            {
                "counter_id": counter_id,
                "goal_id": int(goal_id),
                "name": str(g.get("name") or ""),
                "goal_type": str(g.get("type") or ""),
                "is_favorite": bool(g.get("is_favorite")),
                "raw_json": g,
            }
        )
    return rows
