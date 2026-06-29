"""ETL VK Ads → vk_ads_* (myTarget API v2)."""

from __future__ import annotations

import json
import logging
import time
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ssp_connector_core.base import BaseConnector
from ssp_vk_ads.client import (
    VkAdsAuthError,
    VkAdsClient,
    VkAdsRateLimitError,
)
from ssp_vk_ads.mapper import (
    map_ad_plan_row,
    map_banner_row,
    map_banner_stats_response,
    map_campaign_row,
    modified_since_iso,
)
from ssp_vk_ads.reports import (
    AD_PLAN_FIELDS,
    BANNER_FIELDS,
    CAMPAIGN_FIELDS,
    REPORT_KEY_BANNER_STATS,
    iter_date_chunks,
    iter_id_batches,
    resolve_stats_range,
    sync_log_source,
)
from ssp_vk_ads.reports import (
    account_key as resolve_account_key,
)
from ssp_connector_core.sync_models import SyncLog
from ssp_vk_ads.reference.models import (
    VkAdsAdPlan,
    VkAdsBanner,
    VkAdsBannerStatsDaily,
    VkAdsCampaign,
    VkAdsSyncCursor,
)
from ssp_connector_core.sync_context import get_sync_run_context
from ssp_connector_core.sync_events import log_sync_event

logger = logging.getLogger(__name__)

_UPSERT_BATCH = 500

_CATALOG_SPECS: tuple[tuple[str, str, tuple[str, ...], type, Any], ...] = (
    (
        "catalog:ad_plans",
        "ad_plans",
        AD_PLAN_FIELDS,
        VkAdsAdPlan,
        map_ad_plan_row,
    ),
    (
        "catalog:campaigns",
        "campaigns",
        CAMPAIGN_FIELDS,
        VkAdsCampaign,
        map_campaign_row,
    ),
    (
        "catalog:banners",
        "banners",
        BANNER_FIELDS,
        VkAdsBanner,
        map_banner_row,
    ),
)


class VkAdsConnector(BaseConnector):
    """Загрузка справочников и дневной статистики по banner."""

    def __init__(self, settings: Any | None = None) -> None:
        super().__init__(settings)
        token = (self.settings.VK_ADS_ACCESS_TOKEN or "").strip()
        if not token:
            raise ValueError("VK_ADS_ACCESS_TOKEN не задан")
        self._account_key = resolve_account_key(self.settings.VK_ADS_AGENCY_CLIENT_NAME or "")
        self._client = VkAdsClient(
            token,
            refresh_token=(self.settings.VK_ADS_REFRESH_TOKEN or "").strip(),
            client_id=(self.settings.VK_ADS_CLIENT_ID or "").strip(),
            client_secret=(self.settings.VK_ADS_CLIENT_SECRET or "").strip(),
            sandbox=bool(self.settings.VK_ADS_SANDBOX),
        )
        self._rate_limited = False

    async def fetch(self) -> list[dict[str, Any]]:
        return [{"account_key": self._account_key}]

    def parse(self, raw_data: list[Any]) -> list[dict[str, Any]]:
        return raw_data if raw_data else []

    async def load(self, db: AsyncSession, records: list[Any]) -> int:
        return await self.run(db)

    async def run(self, db: AsyncSession) -> int:
        """Инкрементальный ETL с commit после каждого чанка."""
        if self._rate_limited:
            return 0

        ctx = get_sync_run_context()
        source = sync_log_source(self.settings.VK_ADS_AGENCY_CLIENT_NAME or "")
        log = SyncLog(
            source=source,
            status="running",
            started_at=datetime.now(UTC),
            trigger=ctx.trigger,
            triggered_from=ctx.triggered_from,
            actor_username=ctx.actor_username,
        )
        db.add(log)
        await db.flush()
        await log_sync_event(db, log.id, "started", _format_started_message(ctx))
        await db.commit()

        step_status: dict[str, str] = {}
        synced = 0
        t0 = time.monotonic()

        try:
            for cursor_key, resource, fields, table, mapper in _CATALOG_SPECS:
                if self._rate_limited:
                    break
                count, status = await self._sync_catalog(
                    db,
                    log.id,
                    cursor_key=cursor_key,
                    resource=resource,
                    fields=list(fields),
                    mapper=mapper,
                    table=table,
                )
                synced += count
                step_status[cursor_key] = status

            if not self._rate_limited:
                count, status = await self._sync_banner_stats(db, log.id)
                synced += count
                step_status[REPORT_KEY_BANNER_STATS] = status

            return await self._finalize_log(db, log, synced, step_status, t0)

        except VkAdsRateLimitError as exc:
            self._rate_limited = True
            await log_sync_event(db, log.id, "error", f"Rate limit: {exc}")
            log.status = "partial_success" if synced > 0 else "error"
            log.error_message = json.dumps(step_status, ensure_ascii=False)[:2000]
            log.records_synced = synced
            log.finished_at = datetime.now(UTC)
            await db.commit()
            return synced
        except VkAdsAuthError as exc:
            log.status = "error"
            log.error_message = str(exc)[:2000]
            log.records_synced = synced
            log.finished_at = datetime.now(UTC)
            await log_sync_event(db, log.id, "error", f"Auth: {exc}")
            await db.commit()
            raise
        except Exception as exc:
            log.status = "error"
            log.error_message = str(exc)[:2000]
            log.records_synced = synced
            log.finished_at = datetime.now(UTC)
            await log_sync_event(db, log.id, "error", f"Критическая ошибка: {exc}")
            await db.commit()
            raise

    async def _finalize_log(
        self,
        db: AsyncSession,
        log: SyncLog,
        synced: int,
        step_status: dict[str, str],
        t0: float,
    ) -> int:
        failed = [k for k, v in step_status.items() if v.startswith("failed")]
        if failed and synced > 0:
            log.status = "partial_success"
        elif failed:
            log.status = "error"
        else:
            log.status = "success"

        elapsed = time.monotonic() - t0
        log.records_synced = synced
        log.finished_at = datetime.now(UTC)
        log.error_message = json.dumps(step_status, ensure_ascii=False)[:2000] if failed else None
        finish_msg = (
            f"Завершено: {synced} записей за {elapsed:.0f}s"
            + (f", предупреждения: {', '.join(failed)}" if failed else "")
        )
        await log_sync_event(
            db,
            log.id,
            "finished" if log.status == "success" else "warning",
            finish_msg,
            details={"step_status": step_status},
        )
        await db.commit()
        logger.info("VK Ads %s: %s", log.source, finish_msg)
        return synced

    async def _get_cursor(self, db: AsyncSession, cursor_key: str) -> VkAdsSyncCursor | None:
        stmt = select(VkAdsSyncCursor).where(
            VkAdsSyncCursor.account_key == self._account_key,
            VkAdsSyncCursor.cursor_key == cursor_key,
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    async def _set_cursor_date(
        self,
        db: AsyncSession,
        cursor_key: str,
        last_synced_date: date,
    ) -> None:
        now = datetime.now(UTC)
        stmt = insert(VkAdsSyncCursor).values(
            account_key=self._account_key,
            cursor_key=cursor_key,
            last_synced_date=last_synced_date,
            last_modified_at=now,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_vk_ads_cursor",
            set_={
                "last_synced_date": last_synced_date,
                "last_modified_at": now,
            },
        )
        await db.execute(stmt)

    async def _set_cursor_modified(
        self,
        db: AsyncSession,
        cursor_key: str,
        last_modified_at: datetime,
    ) -> None:
        stmt = insert(VkAdsSyncCursor).values(
            account_key=self._account_key,
            cursor_key=cursor_key,
            last_modified_at=last_modified_at,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_vk_ads_cursor",
            set_={"last_modified_at": last_modified_at},
        )
        await db.execute(stmt)

    async def _sync_catalog(
        self,
        db: AsyncSession,
        sync_log_id: int,
        *,
        cursor_key: str,
        resource: str,
        fields: list[str],
        mapper: Any,
        table: type,
    ) -> tuple[int, str]:
        t0 = time.monotonic()
        extra_params: dict[str, Any] | None = None
        if resource == "banners":
            cursor = await self._get_cursor(db, cursor_key)
            if cursor and cursor.last_modified_at:
                iso = modified_since_iso(cursor.last_modified_at)
                if iso:
                    extra_params = {"_updated__gte": iso}

        try:
            raw_items = await self._client.list_resource(
                resource,
                fields=fields,
                extra_params=extra_params,
            )
        except VkAdsRateLimitError:
            self._rate_limited = True
            raise

        now = datetime.now(UTC)
        rows = []
        for raw in raw_items:
            mapped = mapper(raw, account_key=self._account_key)
            if mapped:
                mapped["synced_at"] = now
                rows.append(mapped)

        count = await self._upsert_rows(db, table, rows)
        await self._set_cursor_modified(db, cursor_key, now)
        await db.commit()

        elapsed = time.monotonic() - t0
        msg = f"{cursor_key}: {count} записей за {elapsed:.1f}s"
        await log_sync_event(db, sync_log_id, "progress", msg)
        await db.commit()
        logger.info("VK Ads %s", msg)
        return count, "success"

    async def _sync_banner_stats(
        self,
        db: AsyncSession,
        sync_log_id: int,
    ) -> tuple[int, str]:
        cursor = await self._get_cursor(db, REPORT_KEY_BANNER_STATS)
        cursor_date = cursor.last_synced_date if cursor else None
        date_from, date_to = resolve_stats_range(cursor_date)

        if date_from > date_to:
            return 0, "skipped"

        stmt = select(VkAdsBanner.id).where(VkAdsBanner.account_key == self._account_key)
        banner_ids = list((await db.execute(stmt)).scalars().all())
        if not banner_ids:
            return 0, "skipped_no_banners"

        chunk_days = max(1, int(self.settings.VK_ADS_SYNC_CHUNK_DAYS))
        batch_size = max(1, min(200, int(self.settings.VK_ADS_STATS_BATCH_SIZE)))
        chunks = iter_date_chunks(date_from, date_to, chunk_days)
        total = 0

        for chunk_from, chunk_to in chunks:
            if self._rate_limited:
                break
            chunk_total = 0
            for id_batch in iter_id_batches(banner_ids, batch_size):
                if self._rate_limited:
                    break
                t0 = time.monotonic()
                try:
                    payload = await self._client.fetch_banner_stats_day(
                        banner_ids=id_batch,
                        date_from=chunk_from.isoformat(),
                        date_to=chunk_to.isoformat(),
                    )
                except VkAdsRateLimitError:
                    self._rate_limited = True
                    raise

                rows = map_banner_stats_response(
                    payload,
                    account_key=self._account_key,
                )
                now = datetime.now(UTC)
                for row in rows:
                    row["synced_at"] = now

                count = await self._upsert_stats(db, rows)
                await db.commit()
                chunk_total += count

                elapsed = time.monotonic() - t0
                msg = (
                    f"{REPORT_KEY_BANNER_STATS} {chunk_from}..{chunk_to} "
                    f"batch={len(id_batch)}: {count} строк за {elapsed:.1f}s"
                )
                await log_sync_event(db, sync_log_id, "progress", msg)
                await db.commit()
                logger.info("VK Ads %s", msg)

            await self._set_cursor_date(db, REPORT_KEY_BANNER_STATS, chunk_to)
            await db.commit()
            total += chunk_total

        return total, "success"

    async def _upsert_rows(
        self,
        db: AsyncSession,
        table: type,
        rows: list[dict[str, Any]],
    ) -> int:
        if not rows:
            return 0
        constraint_map = {
            VkAdsAdPlan: "uq_vk_ads_ad_plan",
            VkAdsCampaign: "uq_vk_ads_campaign",
            VkAdsBanner: "uq_vk_ads_banner",
        }
        constraint = constraint_map[table]
        update_cols = {
            c.name: getattr(insert(table).excluded, c.name)
            for c in table.__table__.columns
            if c.name not in ("id", "account_key")
        }
        count = 0
        for i in range(0, len(rows), _UPSERT_BATCH):
            batch = rows[i : i + _UPSERT_BATCH]
            stmt = insert(table).values(batch)
            stmt = stmt.on_conflict_do_update(constraint=constraint, set_=update_cols)
            await db.execute(stmt)
            count += len(batch)
        return count

    async def _upsert_stats(
        self,
        db: AsyncSession,
        rows: list[dict[str, Any]],
    ) -> int:
        if not rows:
            return 0
        exclude = {"id"}
        update_cols = {
            c.name: getattr(insert(VkAdsBannerStatsDaily).excluded, c.name)
            for c in VkAdsBannerStatsDaily.__table__.columns
            if c.name not in exclude
        }
        count = 0
        for i in range(0, len(rows), _UPSERT_BATCH):
            batch = rows[i : i + _UPSERT_BATCH]
            stmt = insert(VkAdsBannerStatsDaily).values(batch)
            stmt = stmt.on_conflict_do_update(
                constraint="uq_vk_ads_banner_stats_daily",
                set_=update_cols,
            )
            await db.execute(stmt)
            count += len(batch)
        return count


def _format_started_message(ctx: Any) -> str:
    parts = [f"trigger={ctx.trigger}"]
    if ctx.triggered_from:
        parts.append(f"from={ctx.triggered_from}")
    if ctx.actor_username:
        parts.append(f"user={ctx.actor_username}")
    return ", ".join(parts)
