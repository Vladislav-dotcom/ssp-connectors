"""Каталог X Ads Analytics и helpers для ETL."""

from __future__ import annotations

from datetime import date, timedelta

from ssp_xads.settings import settings

REPORT_KEY_AD_STATS = "stats:promoted_tweet_day"

CATALOG_CURSOR_KEYS: tuple[str, ...] = (
    "catalog:campaigns",
    "catalog:line_items",
    "catalog:promoted_tweets",
)

STATS_ENTITY = "PROMOTED_TWEET"
STATS_GRANULARITY = "DAY"
STATS_PLACEMENT = "ALL_ON_TWITTER"
STATS_METRIC_GROUPS: tuple[str, ...] = ("ENGAGEMENT", "BILLING")

ENTITY_IDS_PER_JOB = 20


def sync_log_source(account_id: str) -> str:
    """Источник для sync_logs."""
    aid = (account_id or "").strip() or "main"
    return f"xads:{aid}"


def sync_floor_date(*, today: date | None = None) -> date:
    """Нижняя граница: PROD — XADS_SYNC_START_DATE, DEV — rolling window."""
    today = today or date.today()
    start = settings.XADS_SYNC_START_DATE
    if settings.is_production:
        return start
    lookback = max(1, int(settings.XADS_DEV_LOOKBACK_DAYS))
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
    """Диапазон stats с lookback при инкременте."""
    floor = sync_floor_date(today=today)
    date_to = sync_end_date(today=today)
    if cursor_last is None:
        return floor, date_to
    lookback = max(0, int(settings.XADS_SYNC_LOOKBACK_DAYS))
    date_from = max(floor, cursor_last - timedelta(days=lookback))
    return date_from, date_to


def iter_date_chunks(
    date_from: date,
    date_to: date,
    chunk_days: int,
) -> list[tuple[date, date]]:
    """Нарезка [from, to] включительно."""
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


def chunk_to_iso_times(chunk_from: date, chunk_to: date) -> tuple[str, str]:
    """ISO 8601 для async jobs (end exclusive, midnight UTC)."""
    start_time = f"{chunk_from.isoformat()}T00:00:00Z"
    end_exclusive = chunk_to + timedelta(days=1)
    end_time = f"{end_exclusive.isoformat()}T00:00:00Z"
    return start_time, end_time
