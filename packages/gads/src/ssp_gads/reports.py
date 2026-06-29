"""Каталог GAQL-запросов Google Ads API."""

from __future__ import annotations

from datetime import date, timedelta

from ssp_gads.settings import settings

REPORT_KEY_AD_PERFORMANCE = "ad_performance"

CATALOG_CURSOR_KEYS: tuple[str, ...] = (
    "catalog:campaigns",
    "catalog:adgroups",
    "catalog:ads",
)

GAQL_CAMPAIGNS = """
SELECT
  campaign.id,
  campaign.name,
  campaign.status,
  campaign.advertising_channel_type,
  campaign.start_date,
  campaign.end_date,
  customer.currency_code
FROM campaign
WHERE campaign.status != 'REMOVED'
""".strip()

GAQL_AD_GROUPS = """
SELECT
  ad_group.id,
  ad_group.name,
  ad_group.status,
  ad_group.type,
  campaign.id
FROM ad_group
WHERE ad_group.status != 'REMOVED'
""".strip()

GAQL_ADS = """
SELECT
  ad_group_ad.ad.id,
  ad_group_ad.status,
  ad_group_ad.ad.type,
  ad_group.id,
  campaign.id
FROM ad_group_ad
WHERE ad_group_ad.status != 'REMOVED'
""".strip()

GAQL_AD_PERFORMANCE_TEMPLATE = """
SELECT
  segments.date,
  segments.ad_network_type,
  ad_group_ad.ad.id,
  ad_group.id,
  campaign.id,
  campaign.name,
  metrics.impressions,
  metrics.clicks,
  metrics.ctr,
  metrics.cost_micros,
  metrics.average_cpc,
  metrics.average_cpm,
  metrics.conversions,
  metrics.conversions_value,
  metrics.cost_per_conversion,
  metrics.all_conversions,
  metrics.interactions
FROM ad_group_ad
WHERE segments.date BETWEEN '{date_from}' AND '{date_to}'
  AND ad_group_ad.status != 'REMOVED'
""".strip()


def normalize_customer_id(raw: str) -> str:
    """123-456-7890 → 1234567890."""
    return (raw or "").replace("-", "").strip()


def sync_log_source(customer_id: str) -> str:
    """Источник для sync_logs."""
    cid = normalize_customer_id(customer_id) or "main"
    return f"google_ads:{cid}"


def sync_floor_date(*, today: date | None = None) -> date:
    """Нижняя граница: PROD — GADS_SYNC_START_DATE, DEV — rolling window."""
    today = today or date.today()
    start = settings.GADS_SYNC_START_DATE
    if settings.is_production:
        return start
    lookback = max(1, int(settings.GADS_DEV_LOOKBACK_DAYS))
    rolling = today - timedelta(days=lookback)
    return max(start, rolling)


def sync_end_date(*, today: date | None = None) -> date:
    """Верхняя граница — вчера."""
    today = today or date.today()
    return today - timedelta(days=1)


def resolve_stats_range(
    cursor_last: date | None,
    *,
    today: date | None = None,
) -> tuple[date, date]:
    """Диапазон для ad_performance с lookback при инкременте."""
    floor = sync_floor_date(today=today)
    date_to = sync_end_date(today=today)
    if cursor_last is None:
        return floor, date_to
    lookback = max(0, int(settings.GADS_SYNC_LOOKBACK_DAYS))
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


def build_ad_performance_query(date_from: date, date_to: date) -> str:
    """GAQL для дневной статистики по объявлениям."""
    return GAQL_AD_PERFORMANCE_TEMPLATE.format(
        date_from=date_from.isoformat(),
        date_to=date_to.isoformat(),
    )
