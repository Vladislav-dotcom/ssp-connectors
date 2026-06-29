"""Каталог adAnalytics и helpers для LinkedIn Ads ETL."""

from __future__ import annotations

from datetime import date, timedelta

from ssp_linkedin.settings import settings

REPORT_KEY_CREATIVE_DAILY = "stats:creative_daily"

CATALOG_CURSOR_KEYS: tuple[str, ...] = (
    "catalog:campaign_groups",
    "catalog:campaigns",
    "catalog:creatives",
)

ANALYTICS_METRIC_FIELDS: tuple[str, ...] = (
    "impressions",
    "clicks",
    "costInUsd",
    "costInLocalCurrency",
    "landingPageClicks",
    "externalWebsiteConversions",
    "externalWebsitePostClickConversions",
    "externalWebsitePostViewConversions",
    "oneClickLeads",
    "oneClickLeadFormOpens",
    "videoViews",
    "videoStarts",
    "totalEngagements",
    "follows",
    "likes",
    "shares",
    "companyPageClicks",
    "dateRange",
    "pivotValues",
)

ANALYTICS_PIVOT_CREATIVE = "CREATIVE"
ANALYTICS_TIME_GRANULARITY_DAILY = "DAILY"


def sync_log_source(account_id: int | str) -> str:
    """Источник для sync_logs."""
    return f"linkedin:{int(account_id)}"


def sponsored_account_urn(account_id: int | str) -> str:
    """Numeric id → URN."""
    return f"urn:li:sponsoredAccount:{int(account_id)}"


def parse_sponsored_account_id(urn_or_id: str) -> int | None:
    """URN или число → account id."""
    value = (urn_or_id or "").strip()
    if not value:
        return None
    if value.isdigit():
        return int(value)
    prefix = "urn:li:sponsoredAccount:"
    if value.startswith(prefix):
        tail = value[len(prefix) :].strip()
        return int(tail) if tail.isdigit() else None
    return None


def parse_entity_id_from_urn(urn: str) -> int | None:
    """Извлекает числовой id из URN (sponsoredCreative, sponsoredCampaign, …)."""
    value = (urn or "").strip()
    if not value:
        return None
    if value.isdigit():
        return int(value)
    if ":" not in value:
        return None
    tail = value.rsplit(":", 1)[-1]
    return int(tail) if tail.isdigit() else None


def format_linkedin_date(d: date) -> str:
    """Restli date part: (year:2026,month:5,day:26)."""
    return f"(year:{d.year},month:{d.month},day:{d.day})"


def format_date_range(date_from: date, date_to: date) -> str:
    """dateRange для adAnalytics."""
    return (
        f"(start:{format_linkedin_date(date_from)},"
        f"end:{format_linkedin_date(date_to)})"
    )


def linkedin_ad_account_ids_whitelist() -> list[int]:
    """Опциональный CSV-фильтр LINKEDIN_AD_ACCOUNT_IDS."""
    raw = (settings.LINKEDIN_AD_ACCOUNT_IDS or "").strip()
    if not raw:
        return []
    ids: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            ids.append(int(part))
    return ids


def sync_floor_date(*, today: date | None = None) -> date:
    """Нижняя граница: PROD — LINKEDIN_SYNC_START_DATE, DEV — rolling window."""
    today = today or date.today()
    start = settings.LINKEDIN_SYNC_START_DATE
    if settings.is_production:
        return start
    lookback = max(1, int(settings.LINKEDIN_DEV_LOOKBACK_DAYS))
    rolling = today - timedelta(days=lookback)
    return max(start, rolling)


def sync_end_date(*, today: date | None = None) -> date:
    """Верхняя граница — вчера (UTC calendar day)."""
    today = today or date.today()
    return today - timedelta(days=1)


def resolve_stats_range(
    cursor_last: date | None,
    *,
    today: date | None = None,
) -> tuple[date, date]:
    """Диапазон adAnalytics с lookback при инкременте."""
    floor = sync_floor_date(today=today)
    date_to = sync_end_date(today=today)
    if cursor_last is None:
        return floor, date_to
    lookback = max(0, int(settings.LINKEDIN_SYNC_LOOKBACK_DAYS))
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
