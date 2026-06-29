"""Каталог отчётов Reports API Яндекс.Директ."""

from __future__ import annotations

from datetime import date, timedelta

from ssp_direct.settings import settings

REPORT_KEY_AD_PERFORMANCE = "ad_performance"

# Сегменты + атрибуты + метрики для AD_PERFORMANCE_REPORT
AD_PERFORMANCE_FIELD_NAMES: tuple[str, ...] = (
    "Date",
    "AdId",
    "AdGroupId",
    "CampaignId",
    "CampaignName",
    "AdFormat",
    "CampaignType",
    "AdNetworkType",
    "Impressions",
    "Clicks",
    "Cost",
    "Ctr",
    "AvgCpc",
    "AvgImpressionPosition",
    "AvgClickPosition",
    "AvgPageviews",
    "AvgTrafficVolume",
    "BounceRate",
    "Bounces",
    "Conversions",
    "ConversionRate",
    "CostPerConversion",
    "Revenue",
    "Profit",
    "GoalsRoi",
    "WeightedCtr",
    "WeightedImpressions",
    "Sessions",
)

# snake_case колонки БД ↔ API FieldNames (метрики)
AD_PERFORMANCE_METRIC_COLUMNS: dict[str, str] = {
    "Impressions": "impressions",
    "Clicks": "clicks",
    "Cost": "cost",
    "Ctr": "ctr",
    "AvgCpc": "avg_cpc",
    "AvgImpressionPosition": "avg_impression_position",
    "AvgClickPosition": "avg_click_position",
    "AvgPageviews": "avg_pageviews",
    "AvgTrafficVolume": "avg_traffic_volume",
    "BounceRate": "bounce_rate",
    "Bounces": "bounces",
    "Conversions": "conversions",
    "ConversionRate": "conversion_rate",
    "CostPerConversion": "cost_per_conversion",
    "Revenue": "revenue",
    "Profit": "profit",
    "GoalsRoi": "goals_roi",
    "WeightedCtr": "weighted_ctr",
    "WeightedImpressions": "weighted_impressions",
    "Sessions": "sessions",
}

CATALOG_CURSOR_KEYS: tuple[str, ...] = (
    "catalog:campaigns",
    "catalog:adgroups",
    "catalog:ads",
)

CAMPAIGN_FIELD_NAMES: tuple[str, ...] = (
    "Id",
    "Name",
    "Status",
    "State",
    "Type",
    "StartDate",
    "EndDate",
    "Currency",
)

ADGROUP_FIELD_NAMES: tuple[str, ...] = (
    "Id",
    "CampaignId",
    "Name",
    "Status",
    "Type",
)

AD_FIELD_NAMES: tuple[str, ...] = (
    "Id",
    "AdGroupId",
    "CampaignId",
    "Status",
    "State",
    "Type",
    "Subtype",
)


def sync_log_source(client_login: str) -> str:
    """Источник для sync_logs."""
    login = (client_login or "").strip() or "main"
    return f"direct:{login}"


def sync_floor_date(*, today: date | None = None) -> date:
    """Нижняя граница периода: PROD — DIRECT_SYNC_START_DATE, DEV — rolling window."""
    today = today or date.today()
    start = settings.DIRECT_SYNC_START_DATE
    if settings.is_production:
        return start
    lookback = max(1, int(settings.DIRECT_DEV_LOOKBACK_DAYS))
    rolling = today - timedelta(days=lookback)
    return max(start, rolling)


def sync_end_date(*, today: date | None = None) -> date:
    """Верхняя граница: вчера; при DIRECT_SYNC_INCLUDE_TODAY — сегодня."""
    today = today or date.today()
    if settings.DIRECT_SYNC_INCLUDE_TODAY and not settings.is_production:
        return today
    return today - timedelta(days=1)


def resolve_stats_range(
    cursor_last: date | None,
    *,
    today: date | None = None,
) -> tuple[date, date]:
    """Диапазон для AD_PERFORMANCE с lookback при инкременте."""
    floor = sync_floor_date(today=today)
    date_to = sync_end_date(today=today)
    if cursor_last is None:
        return floor, date_to
    lookback = max(0, int(settings.DIRECT_SYNC_LOOKBACK_DAYS))
    date_from = max(floor, cursor_last - timedelta(days=lookback))
    return date_from, date_to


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
