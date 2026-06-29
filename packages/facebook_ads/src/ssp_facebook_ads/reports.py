"""Каталог Insights API и helpers для Facebook Ads ETL."""

from __future__ import annotations

from datetime import date, timedelta

from ssp_facebook_ads.settings import settings

REPORT_KEY_AD_INSIGHTS = "ad_insights_daily"

CATALOG_CURSOR_KEYS: tuple[str, ...] = (
    "catalog:campaigns",
    "catalog:adsets",
    "catalog:ads",
)

AD_ACCOUNT_FIELDS: tuple[str, ...] = (
    "id",
    "name",
    "account_status",
    "currency",
    "timezone_name",
    "business",
)

CAMPAIGN_FIELDS: tuple[str, ...] = (
    "id",
    "name",
    "status",
    "effective_status",
    "objective",
    "daily_budget",
    "lifetime_budget",
    "start_time",
    "stop_time",
)

ADSET_FIELDS: tuple[str, ...] = (
    "id",
    "campaign_id",
    "name",
    "status",
    "effective_status",
    "optimization_goal",
    "billing_event",
    "daily_budget",
    "lifetime_budget",
    "start_time",
    "end_time",
)

AD_FIELDS: tuple[str, ...] = (
    "id",
    "adset_id",
    "campaign_id",
    "name",
    "status",
    "effective_status",
    "creative{id}",
)

INSIGHTS_FIELDS: tuple[str, ...] = (
    "date_start",
    "ad_id",
    "adset_id",
    "campaign_id",
    "campaign_name",
    "adset_name",
    "ad_name",
    "impressions",
    "clicks",
    "spend",
    "ctr",
    "cpm",
    "cpc",
    "reach",
    "frequency",
    "actions",
    "cost_per_action_type",
)


def normalize_ad_account_id(raw_id: str) -> str:
    """act_123 → 123."""
    value = (raw_id or "").strip()
    if value.startswith("act_"):
        return value[4:]
    return value


def ad_account_act_id(ad_account_id: str) -> str:
    """123 → act_123."""
    value = normalize_ad_account_id(ad_account_id)
    return f"act_{value}"


def sync_log_source(ad_account_id: str) -> str:
    """Источник для sync_logs."""
    return f"facebook_ads:{normalize_ad_account_id(ad_account_id)}"


def match_account_name(name: str, filters: list[str] | None = None) -> bool:
    """True если имя содержит любую подстроку фильтра (case-insensitive)."""
    substrings = filters if filters is not None else settings.facebook_account_name_filters
    if not substrings:
        return True
    haystack = (name or "").casefold()
    return any(sub.casefold() in haystack for sub in substrings)


def sync_floor_date(*, today: date | None = None) -> date:
    """Нижняя граница: PROD — FACEBOOK_SYNC_START_DATE, DEV — rolling window."""
    today = today or date.today()
    start = settings.FACEBOOK_SYNC_START_DATE
    if settings.is_production:
        return start
    lookback = max(1, int(settings.FACEBOOK_DEV_LOOKBACK_DAYS))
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
    """Диапазон insights с lookback при инкременте."""
    floor = sync_floor_date(today=today)
    date_to = sync_end_date(today=today)
    if cursor_last is None:
        return floor, date_to
    lookback = max(0, int(settings.FACEBOOK_SYNC_LOOKBACK_DAYS))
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
