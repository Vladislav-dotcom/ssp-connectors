"""ETL-коннектор amoCRM + Kommo (два аккаунта, API v4)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ssp_amocrm.client import AmoCrmAccountConfig, AmoCrmClient
from ssp_amocrm.mapper import (
    parse_company,
    parse_contact,
    parse_custom_field_definition,
    parse_entity_link,
    parse_event,
    parse_lead,
    parse_lead_custom_values,
    parse_lead_status_changed_event,
    parse_note,
    parse_pipeline,
    parse_tags_from_entity,
    parse_task,
    parse_user,
)
from ssp_amocrm.uid import crm_uid
from ssp_connector_core.base import BaseConnector
from ssp_amocrm.reference.models import (
    AmoCrmCompany,
    AmoCrmContact,
    AmoCrmCustomField,
    AmoCrmCustomFieldValue,
    AmoCrmEntityLink,
    AmoCrmEntityTag,
    AmoCrmEvent,
    AmoCrmLead,
    AmoCrmLeadsHistory,
    AmoCrmNote,
    AmoCrmPipeline,
    AmoCrmPipelineStatus,
    AmoCrmSyncCursor,
    AmoCrmTag,
    AmoCrmTask,
    AmoCrmUser,
)
from ssp_connector_core.sync_models import SyncLog
from ssp_connector_core.sync_events import log_sync_event
from ssp_connector_core.sync_lifecycle import (
    apply_sync_context,
    begin_sync_log,
    finish_sync_log,
)

logger = logging.getLogger(__name__)

_UPSERT_BATCH = 500
_OVERLAP_SEC = 1800
_PG_SYNC_LOCK_ID = 78100221
_CRM_TIMEZONE = ZoneInfo("Europe/Moscow")
_NOTE_ENTITY_TYPES = ("leads", "contacts", "companies")
_CF_ENTITY_TYPES = ("leads", "contacts", "companies")
_SYNC_STEP_ORDER = (
    "reference",
    "leads",
    "contacts",
    "companies",
    "links",
    "tasks",
    "leads_history",
    "events",
    "notes",
    "cleanup",
)


def sync_source(account_key: str) -> str:
    return f"amocrm:{account_key}"


class AmoCrmConnector(BaseConnector):
    """Синхронизация amoCRM и Kommo в PostgreSQL."""

    def __init__(
        self,
        settings: Any | None = None,
        *,
        full_links: bool = False,
        account_keys: list[str] | None = None,
        resume_after: str | None = None,
        sync_only: str | None = None,
        leads_created_from: date | None = None,
    ) -> None:
        super().__init__(settings)
        self.full_links = full_links
        self.account_keys = account_keys
        self.leads_created_from = leads_created_from
        if resume_after is not None and resume_after not in _SYNC_STEP_ORDER:
            raise ValueError(
                f"resume_after must be one of {_SYNC_STEP_ORDER}, got {resume_after!r}"
            )
        if sync_only is not None and sync_only not in _SYNC_STEP_ORDER:
            raise ValueError(
                f"sync_only must be one of {_SYNC_STEP_ORDER}, got {sync_only!r}"
            )
        if sync_only is not None and resume_after is not None:
            raise ValueError("sync_only and resume_after are mutually exclusive")
        self.resume_after = resume_after
        self.sync_only = sync_only

    def _should_run_step(self, step: str) -> bool:
        if self.sync_only is not None:
            return step == self.sync_only
        if self.resume_after is None:
            return True
        return _SYNC_STEP_ORDER.index(step) >= _SYNC_STEP_ORDER.index(self.resume_after)

    async def fetch(self) -> list[Any]:
        return [{"sync": True}]

    def parse(self, raw_data: list[Any]) -> list[Any]:
        return raw_data

    async def load(self, db: AsyncSession, records: list[Any]) -> int:
        from ssp_connector_core.db import async_session_factory

        del db  # отдельная сессия на lock и на каждый аккаунт
        async with async_session_factory() as lock_db:
            locked = await lock_db.scalar(
                text("SELECT pg_try_advisory_lock(:id)"),
                {"id": _PG_SYNC_LOCK_ID},
            )
            if not locked:
                logger.warning(
                    "amoCRM sync уже выполняется — пропуск (второй процесс)"
                )
                return 0
            await lock_db.commit()
            try:
                total = 0
                for account in self._filtered_accounts():
                    try:
                        async with async_session_factory() as account_db:
                            total += await self._sync_account(account_db, account)
                    except Exception:
                        logger.exception(
                            "Ошибка синхронизации %s",
                            sync_source(account.account_key),
                        )
                return total
            finally:
                await lock_db.execute(
                    text("SELECT pg_advisory_unlock(:id)"),
                    {"id": _PG_SYNC_LOCK_ID},
                )
                await lock_db.commit()

    def _filtered_accounts(self) -> list[AmoCrmAccountConfig]:
        accounts = self._configured_accounts()
        if not self.account_keys:
            return accounts
        allowed = {k.strip().lower() for k in self.account_keys}
        return [a for a in accounts if a.account_key in allowed]

    def _configured_accounts(self) -> list[AmoCrmAccountConfig]:
        accounts: list[AmoCrmAccountConfig] = []
        amo = AmoCrmAccountConfig(
            account_key="amo",
            subdomain=self.settings.AMOCRM_AMO_SUBDOMAIN,
            base_domain="amocrm.ru",
            access_token=self.settings.AMOCRM_AMO_ACCESS_TOKEN,
        )
        if amo.is_configured:
            accounts.append(amo)
        else:
            logger.warning("amoCRM (amo): subdomain или токен не задан — пропуск")

        kommo = AmoCrmAccountConfig(
            account_key="kommo",
            subdomain=self.settings.AMOCRM_KOMMO_SUBDOMAIN,
            base_domain="kommo.com",
            access_token=self.settings.AMOCRM_KOMMO_ACCESS_TOKEN,
        )
        if kommo.is_configured:
            accounts.append(kommo)
        else:
            logger.warning("Kommo: subdomain или токен не задан — пропуск")
        return accounts

    def _sync_floor_unix(self) -> int:
        start_ts = self._crm_date_to_unix(self.settings.AMOCRM_SYNC_START_DATE)
        if self.settings.is_production:
            return start_ts
        months = max(1, int(self.settings.AMOCRM_DEV_HISTORY_MONTHS))
        rolling_ts = int((datetime.now(UTC) - timedelta(days=30 * months)).timestamp())
        return max(start_ts, rolling_ts)

    @staticmethod
    def _crm_date_to_unix(d: date) -> int:
        """Полночь календарного дня в TZ аккаунта CRM (MSK) → unix."""
        return int(
            datetime.combine(d, time.min, tzinfo=_CRM_TIMEZONE)
            .astimezone(UTC)
            .timestamp()
        )

    def _lookback_unix(self) -> int:
        hours = max(1, int(self.settings.AMOCRM_SYNC_LOOKBACK_HOURS))
        return int((datetime.now(UTC) - timedelta(hours=hours)).timestamp())

    def _incremental_from_unix(self, cursor: int | None) -> int:
        floor = self._sync_floor_unix()
        if cursor is None:
            return floor
        return max(floor, min(cursor - _OVERLAP_SEC, self._lookback_unix()))

    def _warn_stale_cursor(self, account_key: str, entity: str, cursor: int) -> None:
        gap_h = (int(datetime.now(UTC).timestamp()) - cursor) / 3600
        interval = max(1, int(self.settings.SYNC_INTERVAL_HOURS))
        if gap_h > 2 * interval:
            logger.warning(
                "%s: cursor %s отстаёт на %.1f ч (>%d× interval)",
                account_key,
                entity,
                gap_h,
                2 * interval,
            )

    async def _checkpoint(self, db: AsyncSession) -> None:
        """Закрывает транзакцию и возвращает соединение в пул перед долгим HTTP."""
        await db.commit()

    async def _sync_account(self, db: AsyncSession, account: AmoCrmAccountConfig) -> int:
        source = sync_source(account.account_key)
        log = await begin_sync_log(db, source)

        client = AmoCrmClient(
            account,
            rps=float(self.settings.AMOCRM_RPS),
            rate_burst=float(self.settings.AMOCRM_RATE_BURST),
            pipeline_inflight=int(self.settings.AMOCRM_PIPELINE_INFLIGHT),
        )
        count = 0
        started_at = log.started_at
        try:
            await client.fetch_account()
            lead_ids: list[int] = []

            if self._should_run_step("reference"):
                count += await self._sync_reference_data(db, client, account.account_key)
                logger.info("%s: справочники загружены", source)
                await self._checkpoint(db)

            if self._should_run_step("leads"):
                lead_ids = await self._sync_leads(db, client, account.account_key)
                count += len(lead_ids)
                logger.info("%s: leads %d", source, len(lead_ids))
                await self._checkpoint(db)
            elif self._should_run_step("links"):
                result = await db.execute(
                    select(AmoCrmLead.external_id).where(
                        AmoCrmLead.account_key == account.account_key
                    )
                )
                lead_ids = [int(x) for x in result.scalars().all() if x is not None]

            if self.full_links and self._should_run_step("links"):
                lead_ids = await self._all_lead_external_ids(
                    db, account.account_key
                )
                logger.info(
                    "%s: full-links — %d leads из БД", source, len(lead_ids)
                )

            if self._should_run_step("contacts"):
                count += await self._sync_contacts(db, client, account.account_key)
                await self._checkpoint(db)
            if self._should_run_step("companies"):
                count += await self._sync_companies(db, client, account.account_key)
                await self._checkpoint(db)
            if self._should_run_step("links"):
                count += await self._sync_lead_links(
                    db, client, account.account_key, lead_ids
                )
                logger.info("%s: links для %d leads", source, len(lead_ids))
                await self._checkpoint(db)
            if self._should_run_step("tasks"):
                count += await self._sync_tasks(db, client, account.account_key)
                await self._checkpoint(db)
            if self._should_run_step("leads_history"):
                count += await self._sync_leads_history(
                    db, client, account.account_key
                )
                await self._checkpoint(db)
            if self._should_run_step("events"):
                count += await self._sync_events(db, client, account.account_key)
                await self._checkpoint(db)
            if self._should_run_step("notes"):
                count += await self._sync_notes(db, client, account.account_key)
                await self._checkpoint(db)
            if self._should_run_step("cleanup"):
                await self._cleanup_deleted(db, client, account.account_key)
                await self._purge_old_activity(db, account.account_key)
            await finish_sync_log(
                db,
                log,
                status="success",
                records_synced=count,
                message=f"Завершено успешно: {count} записей",
            )
            log.status = "success"
            log.records_synced = count
            log.finished_at = datetime.now(UTC)
            await db.commit()
            logger.info("%s: синхронизировано %d записей (оценка)", source, count)
        except Exception as exc:
            await db.rollback()
            err_log = SyncLog(
                source=source,
                status="error",
                records_synced=0,
                error_message=str(exc)[:2000],
                started_at=started_at,
                finished_at=datetime.now(UTC),
            )
            apply_sync_context(err_log)
            db.add(err_log)
            await db.flush()
            await log_sync_event(db, err_log.id, "error", f"Ошибка: {exc}")
            await db.commit()
            logger.exception("Ошибка синхронизации %s", source)
            raise
        return count

    async def _get_cursor(
        self, db: AsyncSession, account_key: str, entity: str
    ) -> int | None:
        row = await db.get(AmoCrmSyncCursor, (account_key, entity))
        return row.last_updated_at if row else None

    async def _set_cursor(
        self,
        db: AsyncSession,
        account_key: str,
        entity: str,
        last_updated_at: int,
        *,
        commit: bool = False,
    ) -> None:
        stmt = insert(AmoCrmSyncCursor).values(
            account_key=account_key,
            entity=entity,
            last_updated_at=last_updated_at,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["account_key", "entity"],
            set_={"last_updated_at": stmt.excluded.last_updated_at},
        )
        await db.execute(stmt)
        if commit:
            await db.commit()

    def _stream_batch_pages(self) -> int:
        return max(1, int(self.settings.AMOCRM_UPSERT_EVERY_PAGES))

    def _stream_cursor_pages(self) -> int:
        return max(1, int(self.settings.AMOCRM_CURSOR_EVERY_PAGES))

    async def _stream_paginated_to_db(
        self,
        db: AsyncSession,
        account_key: str,
        entity: str,
        page_iter: AsyncIterator[list[dict[str, Any]]],
        *,
        parse_page: Callable[[list[dict[str, Any]]], list[dict[str, Any]]],
        upsert_rows: Callable[[AsyncSession, list[dict[str, Any]]], Awaitable[int]],
    ) -> int:
        """HTTP и upsert параллельно; cursor в БД каждые N страниц (resume после рестарта)."""
        upsert_every = self._stream_batch_pages()
        cursor_every = self._stream_cursor_pages()
        queue: asyncio.Queue[tuple[list[dict[str, Any]], int | None] | None] = asyncio.Queue(
            maxsize=upsert_every * 2
        )
        max_ts: int | None = await self._get_cursor(db, account_key, entity)
        if max_ts is not None:
            logger.info(
                "%s: resume %s с cursor=%s (created_at unix)",
                account_key,
                entity,
                max_ts,
            )
        total = 0
        pages_since_upsert = 0
        pages_since_cursor = 0
        pending_rows: list[dict[str, Any]] = []

        async def flush_rows() -> None:
            nonlocal total, pending_rows, pages_since_upsert, pages_since_cursor, max_ts
            if not pending_rows:
                return
            total += await upsert_rows(db, pending_rows)
            pending_rows = []
            pages_since_upsert = 0
            pages_since_cursor += 1
            if max_ts is not None and pages_since_cursor >= cursor_every:
                await self._set_cursor(db, account_key, entity, max_ts, commit=True)
                pages_since_cursor = 0
                logger.info(
                    "%s: checkpoint %s cursor=%s",
                    account_key,
                    entity,
                    max_ts,
                )

        async def writer() -> None:
            nonlocal max_ts, pages_since_upsert
            while True:
                item = await queue.get()
                if item is None:
                    break
                rows, page_max = item
                pending_rows.extend(rows)
                pages_since_upsert += 1
                if page_max is not None and (max_ts is None or page_max > max_ts):
                    max_ts = page_max
                if pages_since_upsert >= upsert_every:
                    await flush_rows()

        async def reader() -> None:
            async for page in page_iter:
                parsed = parse_page(page)
                page_max = self._max_created_at_unix(page) if page else None
                await queue.put((parsed, page_max))

        writer_task = asyncio.create_task(writer())
        try:
            await reader()
        finally:
            await queue.put(None)
            await writer_task

        await flush_rows()
        if max_ts is not None:
            await self._set_cursor(db, account_key, entity, max_ts, commit=True)
        return total

    def _updated_from(self, cursor: int | None) -> int:
        return self._incremental_from_unix(cursor)

    @staticmethod
    def _max_created_at_unix(rows: list[dict[str, Any]]) -> int | None:
        return AmoCrmConnector._max_updated_at(rows, field="created_at")

    @staticmethod
    def _max_updated_at(rows: list[dict[str, Any]], field: str = "updated_at") -> int | None:
        best: int | None = None
        for row in rows:
            raw = row.get(field)
            if raw is None:
                continue
            try:
                ts = int(raw)
            except (TypeError, ValueError):
                continue
            if best is None or ts > best:
                best = ts
        return best

    async def _upsert_rows(
        self,
        db: AsyncSession,
        model: type,
        rows: list[dict[str, Any]],
        *,
        update_columns: list[str],
    ) -> int:
        if not rows:
            return 0
        by_uid: dict[str, dict[str, Any]] = {}
        for row in rows:
            uid = row.get("uid")
            if uid:
                by_uid[uid] = row
        unique = list(by_uid.values())
        for i in range(0, len(unique), _UPSERT_BATCH):
            chunk = unique[i : i + _UPSERT_BATCH]
            stmt = insert(model).values(chunk)
            excluded = stmt.excluded
            stmt = stmt.on_conflict_do_update(
                index_elements=["uid"],
                set_={col: getattr(excluded, col) for col in update_columns},
            )
            await db.execute(stmt)
        return len(unique)

    async def _sync_reference_data(
        self,
        db: AsyncSession,
        client: AmoCrmClient,
        account_key: str,
    ) -> int:
        count = 0
        pipelines_raw = await client.fetch_pipelines()
        pipelines: list[dict[str, Any]] = []
        statuses: list[dict[str, Any]] = []
        for row in pipelines_raw:
            pipe, sts = parse_pipeline(account_key, row)
            if pipe:
                pipelines.append(pipe)
                statuses.extend(sts)
        count += await self._upsert_rows(
            db,
            AmoCrmPipeline,
            pipelines,
            update_columns=["name", "sort", "is_main"],
        )
        count += await self._upsert_rows(
            db,
            AmoCrmPipelineStatus,
            statuses,
            update_columns=[
                "pipeline_uid",
                "pipeline_external_id",
                "name",
                "sort",
                "color",
                "status_type",
            ],
        )

        users_raw = await client.fetch_users()
        users = [parse_user(account_key, r) for r in users_raw]
        users = [u for u in users if u]
        count += await self._upsert_rows(
            db,
            AmoCrmUser,
            users,
            update_columns=["name", "is_active", "group_external_id", "group_name"],
        )

        cf_rows: list[dict[str, Any]] = []
        for entity_type in _CF_ENTITY_TYPES:
            raw = await client.fetch_custom_fields(entity_type)
            for row in raw:
                parsed = parse_custom_field_definition(account_key, row)
                if parsed:
                    cf_rows.append(parsed)
        count += await self._upsert_rows(
            db,
            AmoCrmCustomField,
            cf_rows,
            update_columns=[
                "name",
                "code",
                "field_type",
                "entity_type",
                "sort",
                "is_predefined",
                "enums_json",
            ],
        )
        return count

    async def _sync_leads(
        self,
        db: AsyncSession,
        client: AmoCrmClient,
        account_key: str,
    ) -> list[int]:
        backfill_from = self.leads_created_from
        if backfill_from is not None:
            created_from = self._crm_date_to_unix(backfill_from)
            logger.info(
                "%s: backfill leads по created_at from=%s (%s)",
                account_key,
                backfill_from.isoformat(),
                created_from,
            )
        else:
            cursor = await self._get_cursor(db, account_key, "leads")
            created_from = None
            updated_from = self._updated_from(cursor)
            logger.info(
                "%s: загрузка leads из API (updated_from=%s)...",
                account_key,
                updated_from,
            )
        await db.commit()

        lead_ids: list[int] = []
        leads_buf: list[dict[str, Any]] = []
        cf_values_buf: list[dict[str, Any]] = []
        entity_tags_buf: list[dict[str, Any]] = []
        tags: dict[str, dict[str, Any]] = {}
        max_ts: int | None = None
        pages_since_upsert = 0
        upsert_every = self._stream_batch_pages()
        total_rows = 0
        lead_update_columns = [
            "name",
            "price",
            "pipeline_uid",
            "status_uid",
            "responsible_user_uid",
            "source_uid",
            "loss_reason_uid",
            "source_name",
            "loss_reason_name",
            "created_at",
            "updated_at",
            "closed_at",
            "closest_task_at",
            "score",
            "labor_cost",
            "is_deleted",
        ]

        async def flush_lead_buffers() -> None:
            nonlocal pages_since_upsert, total_rows
            if not leads_buf:
                pages_since_upsert = 0
                return
            await self._upsert_rows(
                db,
                AmoCrmLead,
                leads_buf,
                update_columns=lead_update_columns,
            )
            if tags:
                await self._upsert_rows(
                    db,
                    AmoCrmTag,
                    list(tags.values()),
                    update_columns=["name", "color"],
                )
            await self._replace_entity_tags(
                db,
                [e["entity_uid"] for e in entity_tags_buf],
                entity_tags_buf,
            )
            await self._replace_lead_cf_values(
                db,
                [lead["uid"] for lead in leads_buf],
                cf_values_buf,
            )
            total_rows += len(leads_buf)
            leads_buf.clear()
            cf_values_buf.clear()
            entity_tags_buf.clear()
            pages_since_upsert = 0
            await self._checkpoint(db)

        params: dict[str, Any] = {"with": "loss_reason,source"}
        if backfill_from is not None:
            params["filter[created_at][from]"] = created_from
        else:
            params["filter[updated_at][from]"] = updated_from
        async with httpx.AsyncClient(timeout=120.0) as http_client:
            async for page in client.iter_paginated(
                "/api/v4/leads",
                "leads",
                params=params,
                client=http_client,
            ):
                for row in page:
                    ext = row.get("id")
                    if ext is None:
                        continue
                    lead_ids.append(int(ext))
                    parsed = parse_lead(account_key, row)
                    if not parsed:
                        continue
                    leads_buf.append(parsed)
                    cf_values_buf.extend(parse_lead_custom_values(account_key, row))
                    for et in parse_tags_from_entity(
                        account_key, "leads", int(ext), row
                    ):
                        entity_tags_buf.append(
                            {
                                "entity_uid": et["entity_uid"],
                                "tag_uid": et["tag_uid"],
                                "account_key": account_key,
                            }
                        )
                        tags[et["tag_uid"]] = {
                            "uid": et["tag_uid"],
                            "account_key": account_key,
                            "external_id": et["tag_external_id"],
                            "name": et.get("tag_name") or "",
                            "color": et.get("tag_color"),
                        }
                page_max = self._max_updated_at(page)
                if page_max is not None and (max_ts is None or page_max > max_ts):
                    max_ts = page_max
                pages_since_upsert += 1
                if pages_since_upsert >= upsert_every:
                    await flush_lead_buffers()

        await flush_lead_buffers()
        logger.info("%s: API leads upsert %d строк", account_key, total_rows)
        if backfill_from is None and max_ts:
            await self._set_cursor(db, account_key, "leads", max_ts)
        await self._checkpoint(db)
        return lead_ids

    async def _replace_entity_tags(
        self,
        db: AsyncSession,
        entity_uids: list[str],
        rows: list[dict[str, Any]],
    ) -> None:
        if not entity_uids:
            return
        unique_uids = list(set(entity_uids))
        for i in range(0, len(unique_uids), _UPSERT_BATCH):
            chunk = unique_uids[i : i + _UPSERT_BATCH]
            await db.execute(
                delete(AmoCrmEntityTag).where(AmoCrmEntityTag.entity_uid.in_(chunk))
            )
        if rows:
            by_key: dict[tuple[str, str], dict[str, Any]] = {}
            for row in rows:
                key = (row["entity_uid"], row["tag_uid"])
                by_key[key] = row
            unique_rows = list(by_key.values())
            for i in range(0, len(unique_rows), _UPSERT_BATCH):
                chunk = unique_rows[i : i + _UPSERT_BATCH]
                stmt = insert(AmoCrmEntityTag).values(chunk)
                stmt = stmt.on_conflict_do_nothing(
                    index_elements=["entity_uid", "tag_uid"],
                )
                await db.execute(stmt)

    async def _replace_lead_cf_values(
        self,
        db: AsyncSession,
        lead_uids: list[str],
        rows: list[dict[str, Any]],
    ) -> None:
        if not lead_uids:
            return
        unique_uids = list(set(lead_uids))
        for i in range(0, len(unique_uids), _UPSERT_BATCH):
            chunk = unique_uids[i : i + _UPSERT_BATCH]
            await db.execute(
                delete(AmoCrmCustomFieldValue).where(
                    AmoCrmCustomFieldValue.entity_uid.in_(chunk)
                )
            )
        if rows:
            for i in range(0, len(rows), _UPSERT_BATCH):
                await db.execute(
                    insert(AmoCrmCustomFieldValue).values(rows[i : i + _UPSERT_BATCH])
                )

    async def _sync_contacts(
        self, db: AsyncSession, client: AmoCrmClient, account_key: str
    ) -> int:
        cursor = await self._get_cursor(db, account_key, "contacts")
        if cursor is not None:
            self._warn_stale_cursor(account_key, "contacts", cursor)
        updated_from = self._updated_from(cursor)
        await self._checkpoint(db)
        logger.info("%s: загрузка contacts из API...", account_key)
        raw = await client.fetch_contacts(updated_from=updated_from)
        rows = [parse_contact(account_key, r) for r in raw]
        rows = [r for r in rows if r]
        n = await self._upsert_rows(
            db,
            AmoCrmContact,
            rows,
            update_columns=[
                "responsible_user_uid",
                "created_at",
                "updated_at",
                "is_deleted",
            ],
        )
        max_ts = self._max_updated_at(raw)
        if max_ts:
            await self._set_cursor(db, account_key, "contacts", max_ts)
        return n

    async def _sync_companies(
        self, db: AsyncSession, client: AmoCrmClient, account_key: str
    ) -> int:
        cursor = await self._get_cursor(db, account_key, "companies")
        updated_from = self._updated_from(cursor)
        await self._checkpoint(db)
        logger.info("%s: загрузка companies из API...", account_key)
        raw = await client.fetch_companies(updated_from=updated_from)
        rows = [parse_company(account_key, r) for r in raw]
        rows = [r for r in rows if r]
        n = await self._upsert_rows(
            db,
            AmoCrmCompany,
            rows,
            update_columns=[
                "name",
                "responsible_user_uid",
                "created_at",
                "updated_at",
                "is_deleted",
            ],
        )
        max_ts = self._max_updated_at(raw)
        if max_ts:
            await self._set_cursor(db, account_key, "companies", max_ts)
        return n

    async def _sync_lead_links(
        self,
        db: AsyncSession,
        client: AmoCrmClient,
        account_key: str,
        lead_ids: list[int],
    ) -> int:
        if not lead_ids:
            return 0
        await self._checkpoint(db)
        logger.info(
            "%s: links для %d leads (bulk API /api/v4/leads/links)...",
            account_key,
            len(lead_ids),
        )
        all_links: list[dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=120.0) as http_client:
            raw_links = await client.fetch_leads_links_bulk(
                lead_ids, client=http_client
            )
            for link in raw_links:
                lead_ext = link.get("entity_id")
                from_id = int(lead_ext) if lead_ext is not None else 0
                parsed = parse_entity_link(account_key, "leads", from_id, link)
                if parsed:
                    all_links.append(parsed)

        from_uids = list(
            {crm_uid(account_key, "lead", lid) for lid in lead_ids}
        )
        for i in range(0, len(from_uids), _UPSERT_BATCH):
            chunk = from_uids[i : i + _UPSERT_BATCH]
            await db.execute(
                delete(AmoCrmEntityLink).where(
                    AmoCrmEntityLink.account_key == account_key,
                    AmoCrmEntityLink.from_entity_uid.in_(chunk),
                )
            )
        if all_links:
            for i in range(0, len(all_links), _UPSERT_BATCH):
                await db.execute(
                    insert(AmoCrmEntityLink).values(all_links[i : i + _UPSERT_BATCH])
                )
        return len(all_links)

    async def _sync_tasks(
        self, db: AsyncSession, client: AmoCrmClient, account_key: str
    ) -> int:
        cursor = await self._get_cursor(db, account_key, "tasks")
        updated_from = self._updated_from(cursor)
        raw = await client.fetch_tasks(updated_from=updated_from)
        rows = [parse_task(account_key, r) for r in raw]
        rows = [r for r in rows if r]
        n = await self._upsert_rows(
            db,
            AmoCrmTask,
            rows,
            update_columns=[
                "entity_uid",
                "entity_type",
                "responsible_user_uid",
                "task_type_external_id",
                "is_completed",
                "complete_till",
                "duration",
                "text",
                "created_at",
                "updated_at",
            ],
        )
        max_ts = self._max_updated_at(raw)
        if max_ts:
            await self._set_cursor(db, account_key, "tasks", max_ts)
        return n

    async def _all_lead_external_ids(
        self, db: AsyncSession, account_key: str
    ) -> list[int]:
        result = await db.execute(
            select(AmoCrmLead.external_id).where(
                AmoCrmLead.account_key == account_key
            )
        )
        return [int(x) for x in result.scalars().all() if x is not None]

    async def _upsert_leads_history_batch(
        self, db: AsyncSession, rows: list[dict[str, Any]]
    ) -> None:
        for i in range(0, len(rows), _UPSERT_BATCH):
            chunk = rows[i : i + _UPSERT_BATCH]
            stmt = insert(AmoCrmLeadsHistory).values(chunk)
            excluded = stmt.excluded
            stmt = stmt.on_conflict_do_update(
                index_elements=["event_uid"],
                set_={
                    "status_before_uid": excluded.status_before_uid,
                    "status_after_uid": excluded.status_after_uid,
                    "pipeline_uid": excluded.pipeline_uid,
                    "created_by_uid": excluded.created_by_uid,
                },
            )
            await db.execute(stmt)

    async def _sync_leads_history(
        self, db: AsyncSession, client: AmoCrmClient, account_key: str
    ) -> int:
        cursor = await self._get_cursor(db, account_key, "leads_history")
        if cursor is not None:
            self._warn_stale_cursor(account_key, "leads_history", cursor)
        created_from = self._incremental_from_unix(cursor)
        logger.info(
            "%s: leads_history from=%s (cursor=%s)",
            account_key,
            created_from,
            cursor,
        )
        params: dict[str, Any] = {
            "filter[created_at][from]": created_from,
            "filter[entity]": "lead",
            "filter[type][0]": "lead_status_changed",
        }

        def parse_page(page: list[dict[str, Any]]) -> list[dict[str, Any]]:
            rows = [
                parse_lead_status_changed_event(account_key, r) for r in page
            ]
            return [r for r in rows if r and r.get("created_at")]

        async def upsert_batch(
            session: AsyncSession, rows: list[dict[str, Any]]
        ) -> int:
            if not rows:
                return 0
            await self._upsert_leads_history_batch(session, rows)
            return len(rows)

        async def pages() -> AsyncIterator[list[dict[str, Any]]]:
            async with httpx.AsyncClient(timeout=120.0) as http_client:
                async for chunk in client.iter_paginated(
                    "/api/v4/events",
                    "events",
                    params=params,
                    limit=100,
                    client=http_client,
                ):
                    yield chunk

        return await self._stream_paginated_to_db(
            db,
            account_key,
            "leads_history",
            pages(),
            parse_page=parse_page,
            upsert_rows=upsert_batch,
        )

    async def _sync_events(
        self, db: AsyncSession, client: AmoCrmClient, account_key: str
    ) -> int:
        cursor = await self._get_cursor(db, account_key, "events")
        if cursor is not None:
            self._warn_stale_cursor(account_key, "events", cursor)
        created_from = self._incremental_from_unix(cursor)
        logger.info(
            "%s: events from=%s (cursor=%s)",
            account_key,
            created_from,
            cursor,
        )
        params: dict[str, Any] = {"filter[created_at][from]": created_from}
        exclude = {"lead_status_changed"}

        def parse_page(page: list[dict[str, Any]]) -> list[dict[str, Any]]:
            filtered = [r for r in page if r.get("type") not in exclude]
            rows = [parse_event(account_key, r) for r in filtered]
            return [r for r in rows if r and r.get("created_at")]

        async def upsert_batch(
            session: AsyncSession, rows: list[dict[str, Any]]
        ) -> int:
            return await self._upsert_rows(
                session,
                AmoCrmEvent,
                rows,
                update_columns=[
                    "event_type",
                    "entity_uid",
                    "entity_type",
                    "created_by_uid",
                    "created_at",
                    "changes_json",
                ],
            )

        async def pages() -> AsyncIterator[list[dict[str, Any]]]:
            async with httpx.AsyncClient(timeout=120.0) as http_client:
                async for chunk in client.iter_paginated(
                    "/api/v4/events",
                    "events",
                    params=params,
                    limit=100,
                    client=http_client,
                ):
                    yield chunk

        return await self._stream_paginated_to_db(
            db,
            account_key,
            "events",
            pages(),
            parse_page=parse_page,
            upsert_rows=upsert_batch,
        )

    @staticmethod
    def _notes_cursor_entity(entity_type: str) -> str:
        return f"notes_{entity_type}"

    async def _sync_notes(
        self, db: AsyncSession, client: AmoCrmClient, account_key: str
    ) -> int:
        total = 0
        async with httpx.AsyncClient(timeout=120.0) as http_client:
            for entity_type in _NOTE_ENTITY_TYPES:
                cursor_entity = self._notes_cursor_entity(entity_type)
                cursor = await self._get_cursor(db, account_key, cursor_entity)
                legacy = await self._get_cursor(db, account_key, "notes")
                if cursor is None and legacy is not None:
                    cursor = legacy
                if cursor is not None:
                    self._warn_stale_cursor(account_key, cursor_entity, cursor)
                created_from = self._incremental_from_unix(cursor)
                logger.info(
                    "%s: %s from=%s (cursor=%s)",
                    account_key,
                    cursor_entity,
                    created_from,
                    cursor,
                )
                params: dict[str, Any] = {
                    "filter[created_at][from]": created_from,
                    "filter[note_type][0]": "call_in",
                    "filter[note_type][1]": "call_out",
                }
                path = f"/api/v4/{entity_type}/notes"

                def parse_page(
                    page: list[dict[str, Any]],
                    *,
                    et: str = entity_type,
                ) -> list[dict[str, Any]]:
                    batch: list[dict[str, Any]] = []
                    for row in page:
                        parsed = parse_note(account_key, et, row)
                        if parsed and parsed.get("created_at"):
                            batch.append(parsed)
                    return batch

                async def upsert_batch(
                    session: AsyncSession,
                    rows: list[dict[str, Any]],
                ) -> int:
                    return await self._upsert_rows(
                        session,
                        AmoCrmNote,
                        rows,
                        update_columns=[
                            "entity_uid",
                            "entity_type",
                            "note_type",
                            "duration_sec",
                            "call_status",
                            "call_source",
                            "responsible_user_uid",
                            "created_by_uid",
                            "created_at",
                            "updated_at",
                        ],
                    )

                async def pages(
                    *,
                    notes_path: str = path,
                    notes_params: dict[str, Any] = params,
                ) -> AsyncIterator[list[dict[str, Any]]]:
                    async for chunk in client.iter_paginated(
                        notes_path,
                        "notes",
                        params=notes_params,
                        client=http_client,
                    ):
                        yield chunk

                total += await self._stream_paginated_to_db(
                    db,
                    account_key,
                    cursor_entity,
                    pages(),
                    parse_page=parse_page,
                    upsert_rows=upsert_batch,
                )
        return total

    async def _cleanup_deleted(
        self,
        db: AsyncSession,
        client: AmoCrmClient,
        account_key: str,
    ) -> None:
        max_pages = max(1, int(self.settings.AMOCRM_CLEANUP_DELETED_MAX_PAGES))
        async with httpx.AsyncClient(timeout=60.0) as http_client:
            for fetch_fn, kind in (
                (client.fetch_leads, "lead"),
                (client.fetch_contacts, "contact"),
                (client.fetch_companies, "company"),
                (client.fetch_tasks, "task"),
            ):
                raw = await fetch_fn(
                    only_deleted=True,
                    client=http_client,
                    max_pages=max_pages,
                )
                uids = [
                    crm_uid(account_key, kind, int(ext))
                    for row in raw
                    if (ext := row.get("id")) is not None
                ]
                if uids:
                    logger.info(
                        "%s: hard delete %d %s (only_deleted)",
                        account_key,
                        len(uids),
                        kind,
                    )
                    await self._hard_delete_uids(db, account_key, kind, uids)
                    await db.commit()

    async def _hard_delete_uids(
        self,
        db: AsyncSession,
        account_key: str,
        kind: str,
        uids: list[str],
    ) -> None:
        lead_uids = uids if kind == "lead" else []
        for i in range(0, len(uids), _UPSERT_BATCH):
            chunk = uids[i : i + _UPSERT_BATCH]
            await db.execute(
                delete(AmoCrmCustomFieldValue).where(
                    AmoCrmCustomFieldValue.entity_uid.in_(chunk)
                )
            )
            await db.execute(
                delete(AmoCrmEntityTag).where(AmoCrmEntityTag.entity_uid.in_(chunk))
            )
            await db.execute(
                delete(AmoCrmEntityLink).where(
                    (AmoCrmEntityLink.from_entity_uid.in_(chunk))
                    | (AmoCrmEntityLink.to_entity_uid.in_(chunk))
                )
            )
            await db.execute(
                delete(AmoCrmNote).where(AmoCrmNote.entity_uid.in_(chunk))
            )
            await db.execute(
                delete(AmoCrmEvent).where(AmoCrmEvent.entity_uid.in_(chunk))
            )
        if lead_uids:
            for i in range(0, len(lead_uids), _UPSERT_BATCH):
                chunk = lead_uids[i : i + _UPSERT_BATCH]
                await db.execute(
                    delete(AmoCrmLeadsHistory).where(
                        AmoCrmLeadsHistory.lead_uid.in_(chunk)
                    )
                )
        model_map = {
            "lead": AmoCrmLead,
            "contact": AmoCrmContact,
            "company": AmoCrmCompany,
            "task": AmoCrmTask,
        }
        model = model_map.get(kind)
        if model:
            for i in range(0, len(uids), _UPSERT_BATCH):
                chunk = uids[i : i + _UPSERT_BATCH]
                await db.execute(delete(model).where(model.uid.in_(chunk)))

    async def _hard_delete(
        self,
        db: AsyncSession,
        account_key: str,
        kind: str,
        external_id: int,
    ) -> None:
        await self._hard_delete_uids(
            db, account_key, kind, [crm_uid(account_key, kind, external_id)]
        )

    async def _purge_old_activity(self, db: AsyncSession, account_key: str) -> None:
        """Удаляет history/notes старше floor; amocrm_events не трогаем."""
        cutoff = datetime.fromtimestamp(self._sync_floor_unix(), tz=UTC)
        await db.execute(
            delete(AmoCrmLeadsHistory).where(
                AmoCrmLeadsHistory.account_key == account_key,
                AmoCrmLeadsHistory.created_at < cutoff,
            )
        )
        await db.execute(
            delete(AmoCrmNote).where(
                AmoCrmNote.account_key == account_key,
                AmoCrmNote.created_at < cutoff,
            )
        )
