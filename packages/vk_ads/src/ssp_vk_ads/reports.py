"""Каталог отчётов и окна синхронизации VK Ads (myTarget API v2)."""

from __future__ import annotations

from datetime import date, timedelta

from ssp_vk_ads.settings import settings

REPORT_KEY_BANNER_STATS = "banner_stats_daily"

CATALOG_CURSOR_KEYS: tuple[str, ...] = (
    "catalog:ad_plans",
    "catalog:campaigns",
    "catalog:banners",
)

AD_PLAN_FIELDS: tuple[str, ...] = ("id", "name", "status")
CAMPAIGN_FIELDS: tuple[str, ...] = ("id", "name", "status", "ad_plan_id")
BANNER_FIELDS: tuple[str, ...] = ("id", "status", "campaign_id", "ad_group_id")

BASE_METRICS: tuple[str, ...] = (
    "shows",
    "clicks",
    "goals",
    "spent",
    "cpm",
    "cpc",
    "cpa",
    "ctr",
    "cr",
)


def account_key(agency_client_name: str = "") -> str:
    """Ключ аккаунта для multi-tenant / agency."""
    name = (agency_client_name or "").strip()
    return name if name else "main"


def sync_log_source(agency_client_name: str = "") -> str:
    """Источник для sync_logs."""
    return f"vk_ads:{account_key(agency_client_name)}"


def sync_floor_date(*, today: date | None = None) -> date:
    """Нижняя граница: PROD — VK_ADS_SYNC_START_DATE, DEV — rolling window."""
    today = today or date.today()
    start = settings.VK_ADS_SYNC_START_DATE
    if settings.is_production:
        return start
    lookback = max(1, int(settings.VK_ADS_DEV_LOOKBACK_DAYS))
    rolling = today - timedelta(days=lookback)
    return max(start, rolling)


def sync_end_date(*, today: date | None = None) -> date:
    """Верхняя граница — вчера (статистика с задержкой)."""
    today = today or date.today()
    return today - timedelta(days=1)


def resolve_stats_range(
    cursor_last: date | None,
    *,
    today: date | None = None,
) -> tuple[date, date]:
    """Диапазон banner/day stats с lookback при инкременте."""
    floor = sync_floor_date(today=today)
    date_to = sync_end_date(today=today)
    if cursor_last is None:
        return floor, date_to
    lookback = max(0, int(settings.VK_ADS_SYNC_LOOKBACK_DAYS))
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


def iter_id_batches(ids: list[int], batch_size: int) -> list[list[int]]:
    """Разбивает ID на пакеты для statistics API (max 200)."""
    size = max(1, batch_size)
    return [ids[i : i + size] for i in range(0, len(ids), size)]
