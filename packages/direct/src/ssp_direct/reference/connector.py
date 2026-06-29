"""ETL Яндекс.Директ → direct_* (Dictionary + Reports API)."""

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
from ssp_direct.client import DirectClient, DirectUnitsExceeded
from ssp_direct.conversion_goals import build_conversion_goals
from ssp_direct.mapper import (
    dedupe_ad_stats_rows,
    map_ad_group_row,
    map_ad_performance_rows,
    map_ad_row,
    map_campaign_row,
)
from ssp_direct.reports import (
    AD_FIELD_NAMES,
    AD_PERFORMANCE_FIELD_NAMES,
    ADGROUP_FIELD_NAMES,
    CAMPAIGN_FIELD_NAMES,
    REPORT_KEY_AD_PERFORMANCE,
    iter_date_chunks,
    resolve_stats_range,
    sync_end_date,
    sync_log_source,
)
from ssp_direct.reference.models import (
    DirectAd,
    DirectAdGroup,
    DirectAdStatsDaily,
    DirectCampaign,
    DirectSyncCursor,
)
from ssp_connector_core.sync_models import SyncLog
from ssp_connector_core.sync_context import get_sync_run_context
from ssp_connector_core.sync_events import log_sync_event

logger = logging.getLogger(__name__)

_UPSERT_BATCH = 500

_CatalogSpec = tuple[str, str, tuple[str, ...], type, bool]

_CATALOG_SPECS: tuple[_CatalogSpec, ...] = (
    ("catalog:campaigns", "campaigns", CAMPAIGN_FIELD_NAMES, DirectCampaign, False),
    ("catalog:adgroups", "adgroups", ADGROUP_FIELD_NAMES, DirectAdGroup, True),
    ("catalog:ads", "ads", AD_FIELD_NAMES, DirectAd, True),
)


class DirectConnector(BaseConnector):
    """Загрузка справочников и AD_PERFORMANCE_REPORT."""

    def __init__(self, settings: Any | None = None) -> None:
        super().__init__(settings)
        token = (self.settings.DIRECT_OAUTH_TOKEN or "").strip()
        if not token:
            raise ValueError("DIRECT_OAUTH_TOKEN не задан")
        self._client_login = (self.settings.DIRECT_CLIENT_LOGIN or "").strip()
        self._client = DirectClient(
            token,
            client_login=self._client_login,
            sandbox=bool(self.settings.DIRECT_SANDBOX),
        )
        self._units_exceeded = False

    async def fetch(self) -> list[dict[str, Any]]:
        return [{"date_to": sync_end_date()}]

    def parse(self, raw_data: list[Any]) -> list[dict[str, Any]]:
        return raw_data if raw_data else []

    async def load(self, db: AsyncSession, records: list[Any]) -> int:
        return await self.run(db)

    async def run(self, db: AsyncSession) -> int:
        """Инкрементальный ETL с commit после каждого чанка."""
        if self._units_exceeded:
            return 0

        ctx = get_sync_run_context()
        source = sync_log_source(self._client_login)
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
            for cursor_key, service, fields, _model, by_campaigns in _CATALOG_SPECS:
                if self._units_exceeded:
                    break
                count, status = await self._sync_catalog(
                    db,
                    log.id,
                    cursor_key=cursor_key,
                    service=service,
                    field_names=list(fields),
                    by_campaigns=by_campaigns,
                    mapper={
                        "catalog:campaigns": map_campaign_row,
                        "catalog:adgroups": map_ad_group_row,
                        "catalog:ads": map_ad_row,
                    }[cursor_key],
                    table={
                        "catalog:campaigns": DirectCampaign,
                        "catalog:adgroups": DirectAdGroup,
                        "catalog:ads": DirectAd,
                    }[cursor_key],
                )
                synced += count
                step_status[cursor_key] = status

            if not self._units_exceeded:
                count, status = await self._sync_ad_performance(db, log.id)
                synced += count
                step_status[REPORT_KEY_AD_PERFORMANCE] = status

            return await self._finalize_log(db, log, synced, step_status, t0)

        except DirectUnitsExceeded as exc:
            self._units_exceeded = True
            await log_sync_event(db, log.id, "error", f"Units исчерпаны: {exc}")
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
        logger.info("Direct %s: %s", log.source, finish_msg)
        return synced

    async def _get_cursor(
        self,
        db: AsyncSession,
        cursor_key: str,
    ) -> DirectSyncCursor | None:
        stmt = select(DirectSyncCursor).where(
            DirectSyncCursor.client_login == self._client_login,
            DirectSyncCursor.cursor_key == cursor_key,
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    async def _set_cursor_date(
        self,
        db: AsyncSession,
        cursor_key: str,
        last_synced_date: date,
    ) -> None:
        now = datetime.now(UTC)
        stmt = insert(DirectSyncCursor).values(
            client_login=self._client_login,
            cursor_key=cursor_key,
            last_synced_date=last_synced_date,
            last_modified_at=now,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_direct_cursor",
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
        stmt = insert(DirectSyncCursor).values(
            client_login=self._client_login,
            cursor_key=cursor_key,
            last_modified_at=last_modified_at,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_direct_cursor",
            set_={"last_modified_at": last_modified_at},
        )
        await db.execute(stmt)

    async def _load_campaign_ids(self, db: AsyncSession) -> list[int]:
        stmt = select(DirectCampaign.id).where(
            DirectCampaign.client_login == self._client_login
        )
        result = await db.execute(stmt)
        return [int(row[0]) for row in result.all()]

    async def _sync_catalog(
        self,
        db: AsyncSession,
        sync_log_id: int,
        *,
        cursor_key: str,
        service: str,
        field_names: list[str],
        by_campaigns: bool,
        mapper: Any,
        table: type,
    ) -> tuple[int, str]:
        t0 = time.monotonic()
        try:
            if by_campaigns:
                campaign_ids = await self._load_campaign_ids(db)
                if not campaign_ids:
                    return 0, "skipped"
                raw_items = await self._client.dictionary_get_all_by_campaigns(
                    service,
                    field_names=field_names,
                    campaign_ids=campaign_ids,
                )
            else:
                raw_items = await self._client.dictionary_get_all(
                    service,
                    field_names=field_names,
                    selection_criteria=None,
                )
        except DirectUnitsExceeded:
            self._units_exceeded = True
            raise

        now = datetime.now(UTC)
        rows = []
        for raw in raw_items:
            mapped = mapper(raw, client_login=self._client_login)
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
        logger.info("Direct %s", msg)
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

        chunk_days = max(1, int(self.settings.DIRECT_SYNC_CHUNK_DAYS))
        chunks = iter_date_chunks(date_from, date_to, chunk_days)
        total = 0
        field_names = list(AD_PERFORMANCE_FIELD_NAMES)
        conversion_goals = build_conversion_goals()
        goal_ids = conversion_goals.all_goal_ids()
        attribution = (self.settings.DIRECT_METRIKA_ATTRIBUTION_MODEL or "LYDC").strip()

        for chunk_from, chunk_to in chunks:
            if self._units_exceeded:
                break
            t0 = time.monotonic()
            body = self._client.build_ad_performance_report(
                date_from=chunk_from.isoformat(),
                date_to=chunk_to.isoformat(),
                field_names=field_names,
                goal_ids=goal_ids or None,
                attribution_model=attribution,
            )
            try:
                tsv = await self._client.fetch_report_tsv(body)
            except DirectUnitsExceeded:
                self._units_exceeded = True
                raise

            rows = map_ad_performance_rows(
                tsv,
                client_login=self._client_login,
                conversion_goals=conversion_goals,
            )
            now = datetime.now(UTC)
            for row in rows:
                row["synced_at"] = now

            rows = dedupe_ad_stats_rows(rows)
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
            logger.info("Direct %s", msg)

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
            DirectCampaign: "uq_direct_campaign",
            DirectAdGroup: "uq_direct_ad_group",
            DirectAd: "uq_direct_ad",
        }
        constraint = constraint_map[table]
        update_cols = {
            c.name: getattr(insert(table).excluded, c.name)
            for c in table.__table__.columns
            if c.name not in ("id", "client_login")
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
            c.name: getattr(insert(DirectAdStatsDaily).excluded, c.name)
            for c in DirectAdStatsDaily.__table__.columns
            if c.name not in exclude
        }
        for i in range(0, len(rows), _UPSERT_BATCH):
            batch = rows[i : i + _UPSERT_BATCH]
            stmt = insert(DirectAdStatsDaily).values(batch)
            stmt = stmt.on_conflict_do_update(
                constraint="uq_direct_ad_stats_daily",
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
