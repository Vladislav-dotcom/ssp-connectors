"""ETL Google Ads → gads_* (GAQL SearchStream)."""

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
from ssp_gads.client import GadsAuthError, GadsClient, GadsQuotaError
from ssp_gads.mapper import (
    dedupe_ad_stats_rows,
    dedupe_catalog_rows,
    map_ad_group_row,
    map_ad_performance_rows,
    map_ad_row,
    map_campaign_row,
)
from ssp_gads.reports import (
    GAQL_AD_GROUPS,
    GAQL_ADS,
    GAQL_CAMPAIGNS,
    REPORT_KEY_AD_PERFORMANCE,
    build_ad_performance_query,
    iter_date_chunks,
    normalize_customer_id,
    resolve_stats_range,
    sync_log_source,
)
from ssp_gads.reference.models import (
    GadsAd,
    GadsAdGroup,
    GadsAdStatsDaily,
    GadsCampaign,
    GadsSyncCursor,
)
from ssp_connector_core.sync_models import SyncLog
from ssp_connector_core.sync_context import get_sync_run_context
from ssp_connector_core.sync_events import log_sync_event

logger = logging.getLogger(__name__)

_UPSERT_BATCH = 500

_CATALOG_SPECS: tuple[tuple[str, str, Any, type], ...] = (
    ("catalog:campaigns", GAQL_CAMPAIGNS, map_campaign_row, GadsCampaign),
    ("catalog:adgroups", GAQL_AD_GROUPS, map_ad_group_row, GadsAdGroup),
    ("catalog:ads", GAQL_ADS, map_ad_row, GadsAd),
)


class GadsConnector(BaseConnector):
    """Загрузка справочников и дневной статистики по объявлениям."""

    def __init__(self, settings: Any | None = None) -> None:
        super().__init__(settings)
        refresh = (self.settings.GADS_OAUTH_REFRESH_TOKEN or "").strip()
        dev_token = (self.settings.GADS_DEVELOPER_TOKEN or "").strip()
        client_id = (self.settings.GADS_OAUTH_CLIENT_ID or "").strip()
        client_secret = (self.settings.GADS_OAUTH_CLIENT_SECRET or "").strip()
        customer_id = normalize_customer_id(self.settings.GADS_CUSTOMER_ID or "")
        if not refresh:
            raise ValueError("GADS_OAUTH_REFRESH_TOKEN не задан")
        if not dev_token:
            raise ValueError("GADS_DEVELOPER_TOKEN не задан")
        if not customer_id:
            raise ValueError("GADS_CUSTOMER_ID не задан")

        self._customer_id = customer_id
        self._client = GadsClient(
            developer_token=dev_token,
            client_id=client_id,
            client_secret=client_secret,
            refresh_token=refresh,
            customer_id=customer_id,
            login_customer_id=(self.settings.GADS_LOGIN_CUSTOMER_ID or "").strip(),
            api_version=(self.settings.GADS_API_VERSION or "v22").strip(),
        )
        self._quota_exceeded = False

    async def fetch(self) -> list[dict[str, Any]]:
        return [{"customer_id": self._customer_id}]

    def parse(self, raw_data: list[Any]) -> list[dict[str, Any]]:
        return raw_data if raw_data else []

    async def load(self, db: AsyncSession, records: list[Any]) -> int:
        return await self.run(db)

    async def run(self, db: AsyncSession) -> int:
        """Инкрементальный ETL с commit после каждого чанка."""
        if self._quota_exceeded:
            return 0

        ctx = get_sync_run_context()
        source = sync_log_source(self._customer_id)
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
            for cursor_key, query, mapper, table in _CATALOG_SPECS:
                if self._quota_exceeded:
                    break
                count, status = await self._sync_catalog(
                    db,
                    log.id,
                    cursor_key=cursor_key,
                    query=query,
                    mapper=mapper,
                    table=table,
                )
                synced += count
                step_status[cursor_key] = status

            if not self._quota_exceeded:
                count, status = await self._sync_ad_performance(db, log.id)
                synced += count
                step_status[REPORT_KEY_AD_PERFORMANCE] = status

            return await self._finalize_log(db, log, synced, step_status, t0)

        except GadsQuotaError as exc:
            self._quota_exceeded = True
            await log_sync_event(db, log.id, "error", f"Quota исчерпана: {exc}")
            log.status = "partial_success" if synced > 0 else "error"
            log.error_message = json.dumps(step_status, ensure_ascii=False)[:2000]
            log.records_synced = synced
            log.finished_at = datetime.now(UTC)
            await db.commit()
            return synced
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
        logger.info("Google Ads %s: %s", log.source, finish_msg)
        return synced

    async def _get_cursor(
        self,
        db: AsyncSession,
        cursor_key: str,
    ) -> GadsSyncCursor | None:
        stmt = select(GadsSyncCursor).where(
            GadsSyncCursor.customer_id == self._customer_id,
            GadsSyncCursor.cursor_key == cursor_key,
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    async def _set_cursor_date(
        self,
        db: AsyncSession,
        cursor_key: str,
        last_synced_date: date,
    ) -> None:
        now = datetime.now(UTC)
        stmt = insert(GadsSyncCursor).values(
            customer_id=self._customer_id,
            cursor_key=cursor_key,
            last_synced_date=last_synced_date,
            last_modified_at=now,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_gads_cursor",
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
    ) -> None:
        now = datetime.now(UTC)
        stmt = insert(GadsSyncCursor).values(
            customer_id=self._customer_id,
            cursor_key=cursor_key,
            last_modified_at=now,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_gads_cursor",
            set_={"last_modified_at": now},
        )
        await db.execute(stmt)

    async def _sync_catalog(
        self,
        db: AsyncSession,
        sync_log_id: int,
        *,
        cursor_key: str,
        query: str,
        mapper: Any,
        table: type,
    ) -> tuple[int, str]:
        t0 = time.monotonic()
        try:
            result = await self._client.search_stream(query)
        except GadsQuotaError:
            self._quota_exceeded = True
            raise
        except GadsAuthError:
            raise

        now = datetime.now(UTC)
        rows: list[dict[str, Any]] = []
        for raw in result.rows:
            mapped = mapper(raw, customer_id=self._customer_id)
            if mapped:
                mapped["synced_at"] = now
                rows.append(mapped)

        count = await self._upsert_rows(db, table, rows)
        await self._set_cursor_modified(db, cursor_key)
        await db.commit()

        elapsed = time.monotonic() - t0
        msg = f"{cursor_key}: {count} записей за {elapsed:.1f}s"
        await log_sync_event(db, sync_log_id, "progress", msg)
        await db.commit()
        logger.info("Google Ads %s", msg)
        return count, "success"

    async def _sync_ad_performance(
        self,
        db: AsyncSession,
        sync_log_id: int,
    ) -> tuple[int, str]:
        cursor = await self._get_cursor(db, REPORT_KEY_AD_PERFORMANCE)
        cursor_date = cursor.last_synced_date if cursor else None
        date_from, date_to = resolve_stats_range(cursor_date)

        if date_from > date_to:
            return 0, "skipped"

        chunk_days = max(1, int(self.settings.GADS_SYNC_CHUNK_DAYS))
        chunks = iter_date_chunks(date_from, date_to, chunk_days)
        total = 0

        for chunk_from, chunk_to in chunks:
            if self._quota_exceeded:
                break
            t0 = time.monotonic()
            query = build_ad_performance_query(chunk_from, chunk_to)
            try:
                result = await self._client.search_stream(query)
            except GadsQuotaError:
                self._quota_exceeded = True
                raise

            rows = map_ad_performance_rows(
                result.rows,
                customer_id=self._customer_id,
            )
            rows = dedupe_ad_stats_rows(rows)
            now = datetime.now(UTC)
            for row in rows:
                row["synced_at"] = now

            count = await self._upsert_stats(db, rows)
            await self._set_cursor_date(db, REPORT_KEY_AD_PERFORMANCE, chunk_to)
            await db.commit()
            total += count

            elapsed = time.monotonic() - t0
            msg = (
                f"{REPORT_KEY_AD_PERFORMANCE} {chunk_from}..{chunk_to}: "
                f"{count} строк за {elapsed:.1f}s"
            )
            await log_sync_event(db, sync_log_id, "progress", msg)
            await db.commit()
            logger.info("Google Ads %s", msg)

        return total, "success"

    async def _upsert_rows(
        self,
        db: AsyncSession,
        table: type,
        rows: list[dict[str, Any]],
    ) -> int:
        if not rows:
            return 0
        count = 0
        constraint_map = {
            GadsCampaign: ("uq_gads_campaign", ("id", "customer_id")),
            GadsAdGroup: ("uq_gads_ad_group", ("id", "customer_id")),
            GadsAd: ("uq_gads_ad", ("ad_id", "customer_id")),
        }
        constraint, key_fields = constraint_map[table]
        rows = dedupe_catalog_rows(rows, key_fields=key_fields)
        pk_cols = {c.name for c in table.__table__.primary_key.columns}
        update_cols = {
            c.name: getattr(insert(table).excluded, c.name)
            for c in table.__table__.columns
            if c.name not in pk_cols
        }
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
        count = 0
        exclude = {"id"}
        update_cols = {
            c.name: getattr(insert(GadsAdStatsDaily).excluded, c.name)
            for c in GadsAdStatsDaily.__table__.columns
            if c.name not in exclude
        }
        for i in range(0, len(rows), _UPSERT_BATCH):
            batch = rows[i : i + _UPSERT_BATCH]
            stmt = insert(GadsAdStatsDaily).values(batch)
            stmt = stmt.on_conflict_do_update(
                constraint="uq_gads_ad_stats_daily",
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
