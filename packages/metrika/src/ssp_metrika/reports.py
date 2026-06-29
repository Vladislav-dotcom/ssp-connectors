"""Каталог отчётов Reports API для ETL Метрики."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

DAILY_TOTALS_METRICS = (
    "ym:s:visits,"
    "ym:s:users,"
    "ym:s:bounceRate,"
    "ym:s:pageDepth,"
    "ym:s:avgVisitDurationSeconds"
)

METRIC_NAMES_DAILY: tuple[str, ...] = (
    "visits",
    "users",
    "bounce_rate",
    "page_depth",
    "avg_visit_duration_seconds",
)

_REPORT_KEY_DAILY = "daily_totals"


@dataclass(frozen=True)
class MetrikaReportDef:
    """Описание одного report_key (custom dimensions + metrics)."""

    key: str
    metrics: str
    dimensions: str
    row_limit: int = 10_000
    include_undefined: bool = True


# Минимально достаточный набор: UTM, источники, портрет аудитории
CORE_DIMENSION_REPORTS: tuple[MetrikaReportDef, ...] = (
    MetrikaReportDef(
        "utm_source_medium",
        metrics=DAILY_TOTALS_METRICS,
        dimensions="ym:s:date,ym:s:UTMSource,ym:s:UTMMedium",
    ),
    MetrikaReportDef(
        "utm_campaign",
        metrics=DAILY_TOTALS_METRICS,
        dimensions="ym:s:date,ym:s:UTMCampaign",
    ),
    MetrikaReportDef(
        "traffic_sources",
        metrics=DAILY_TOTALS_METRICS,
        dimensions="ym:s:date,ym:s:lastTrafficSource",
    ),
    MetrikaReportDef(
        "geo_country",
        metrics=DAILY_TOTALS_METRICS,
        dimensions="ym:s:date,ym:s:regionCountry",
    ),
    MetrikaReportDef(
        "tech_devices",
        metrics=DAILY_TOTALS_METRICS,
        dimensions="ym:s:date,ym:s:deviceCategory",
    ),
    MetrikaReportDef(
        "tech_platforms",
        metrics=DAILY_TOTALS_METRICS,
        dimensions="ym:s:date,ym:s:operatingSystemRoot",
    ),
    MetrikaReportDef(
        "audience_age",
        metrics=DAILY_TOTALS_METRICS,
        dimensions="ym:s:date,ym:s:ageInterval",
    ),
    MetrikaReportDef(
        "audience_gender",
        metrics=DAILY_TOTALS_METRICS,
        dimensions="ym:s:date,ym:s:gender",
    ),
)

ALL_DIMENSION_REPORTS: tuple[MetrikaReportDef, ...] = CORE_DIMENSION_REPORTS
PRESET_REPORTS: tuple[MetrikaReportDef, ...] = CORE_DIMENSION_REPORTS


def sync_log_source(counter_id: int) -> str:
    """Источник для sync_logs."""
    return f"metrika:{counter_id}"


def iter_date_chunks(
    date_from: date,
    date_to: date,
    chunk_days: int,
) -> list[tuple[date, date]]:
    """Нарезка диапазона на чанки [from, to] включительно."""
    if date_to < date_from or chunk_days < 1:
        return []
    chunks: list[tuple[date, date]] = []
    current = date_from
    delta = timedelta(days=chunk_days - 1)
    while current <= date_to:
        chunk_end = min(current + delta, date_to)
        chunks.append((current, chunk_end))
        current = chunk_end + timedelta(days=1)
    return chunks
