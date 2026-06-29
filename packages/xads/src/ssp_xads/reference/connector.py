"""ETL X Ads → xads_* (Ads API)."""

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
from ssp_xads.client import XadsAuthError, XadsClient
from ssp_xads.mapper import (
    build_promoted_tweet_lookups,
    map_campaign_row,
    map_line_item_row,
    map_promoted_tweet_row,
    map_stats_payload,
)
from ssp_xads.reports import (
    ENTITY_IDS_PER_JOB,
    REPORT_KEY_AD_STATS,
    iter_date_chunks,
    resolve_stats_range,
    sync_log_source,
)
from ssp_connector_core.sync_models import SyncLog
from ssp_xads.reference.models import (
    XadsAdStatsDaily,
    XadsCampaign,
    XadsLineItem,
    XadsPromotedTweet,
    XadsSyncCursor,
)
from ssp_connector_core.sync_context import get_sync_run_context
from ssp_connector_core.sync_events import log_sync_event

logger = logging.getLogger(__name__)

_UPSERT_BATCH = 500

_CATALOG_SPECS: tuple[tuple[str, str], ...] = (
    ("catalog:campaigns", "campaigns"),
    ("catalog:line_items", "line_items"),
    ("catalog:promoted_tweets", "promoted_tweets"),
)


class XadsConnector(BaseConnector):
    """Справочники и async analytics по promoted tweets."""

    def __init__(self, settings: Any | None = None) -> None:
        super().__init__(settings)
        api_key = (self.settings.XADS_API_KEY or "").strip()
        api_secret = (self.settings.XADS_API_SECRET or "").strip()
        access_token = (self.settings.XADS_ACCESS_TOKEN or "").strip()
        access_secret = (self.settings.XADS_ACCESS_TOKEN_SECRET or "").strip()
        account_id = (self.settings.XADS_ACCOUNT_ID or "").strip()
        if not all([api_key, api_secret, access_token, access_secret, account_id]):
            raise ValueError(
                "XADS_API_KEY, XADS_API_SECRET, XADS_ACCESS_TOKEN, "
                "XADS_ACCESS_TOKEN_SECRET и XADS_ACCOUNT_ID обязательны"
            )
        self._account_id = account_id
        self._client = XadsClient(
            api_key,
            api_secret,
            access_token,
            access_secret,
            api_version=(self.settings.XADS_API_VERSION or "12").strip(),
            sandbox=bool(self.settings.XADS_SANDBOX),
            poll_interval=float(self.settings.XADS_JOB_POLL_INTERVAL_SEC),
            max_wait_sec=int(self.settings.XADS_JOB_MAX_WAIT_SEC),
        )
        self._auth_failed = False
        self._campaign_rows: list[dict[str, Any]] = []
        self._line_item_rows: list[dict[str, Any]] = []
        self._promoted_rows: list[dict[str, Any]] = []

    async def fetch(self) -> list[dict[str, Any]]:
        return [{"account_id": self._account_id}]

    def parse(self, raw_data: list[Any]) -> list[dict[str, Any]]:
        return raw_data if raw_data else []

    async def load(self, db: AsyncSession, records: list[Any]) -> int:
        return await self.run(db)

    async def run(self, db: AsyncSession) -> int:
        if self._auth_failed:
            return 0

        ctx = get_sync_run_context()
        source = sync_log_source(self._account_id)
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
            for cursor_key, entity in _CATALOG_SPECS:
                if self._auth_failed:
                    break
                try:
                    count, status = await self._sync_catalog(
                        db, log.id, cursor_key=cursor_key, entity=entity
                    )
                    synced += count
                    step_status[cursor_key] = status
                except XadsAuthError:
                    self._auth_failed = True
                    step_status[cursor_key] = "failed:auth"
                    raise

            if not self._auth_failed:
                try:
                    count, status = await self._sync_stats(db, log.id)
                    synced += count
                    step_status[REPORT_KEY_AD_STATS] = status
                except XadsAuthError:
                    self._auth_failed = True
                    step_status[REPORT_KEY_AD_STATS] = "failed:auth"
                    raise
        except Exception as exc:
            step_status["_error"] = str(exc)[:500]
            logger.exception("X Ads sync error")
            return await self._finish_run(
                db, log, synced, step_status, t0, failed=True
            )

        return await self._finish_run(db, log, synced, step_status, t0)

    async def _finish_run(
        self,
        db: AsyncSession,
        log: SyncLog,
        synced: int,
        step_status: dict[str, str],
        t0: float,
        *,
        failed: bool = False,
    ) -> int:
        failed_steps = [k for k, v in step_status.items() if v.startswith("failed")]
        if failed or (failed_steps and synced == 0):
            log.status = "error"
        elif failed_steps:
            log.status = "partial_success"
        else:
            log.status = "success"

        elapsed = time.monotonic() - t0
        log.records_synced = synced
        log.finished_at = datetime.now(UTC)
        log.error_message = (
            json.dumps(step_status, ensure_ascii=False)[:2000] if failed_steps else None
        )
        finish_msg = (
            f"Завершено: {synced} записей за {elapsed:.0f}s"
            + (f", предупреждения: {', '.join(failed_steps)}" if failed_steps else "")
        )
        await log_sync_event(
            db,
            log.id,
            "finished" if log.status == "success" else "warning",
            finish_msg,
            details={"step_status": step_status},
        )
        await db.commit()
        logger.info("X Ads %s: %s", log.source, finish_msg)
        return synced

    async def _sync_catalog(
        self,
        db: AsyncSession,
        sync_log_id: int,
        *,
        cursor_key: str,
        entity: str,
    ) -> tuple[int, str]:
        t0 = time.monotonic()
        account_id = self._account_id
        now = datetime.now(UTC)

        if entity == "campaigns":
            raw = await self._client.get_campaigns(account_id)
            rows = []
            for item in raw:
                mapped = map_campaign_row(item, account_id=account_id)
                if mapped:
                    mapped["synced_at"] = now
                    rows.append(mapped)
            self._campaign_rows = rows
            count = await self._upsert_campaigns(db, rows)
        elif entity == "line_items":
            campaign_ids = [r["id"] for r in self._campaign_rows if r.get("id")]
            raw: list[dict[str, Any]] = []
            if campaign_ids:
                batch_size = 50
                for i in range(0, len(campaign_ids), batch_size):
                    batch = campaign_ids[i : i + batch_size]
                    raw.extend(
                        await self._client.get_line_items(
                            account_id, campaign_ids=batch
                        )
                    )
            else:
                raw = await self._client.get_line_items(account_id)
            rows = []
            for item in raw:
                mapped = map_line_item_row(item, account_id=account_id)
                if mapped:
                    mapped["synced_at"] = now
                    rows.append(mapped)
            self._line_item_rows = rows
            count = await self._upsert_line_items(db, rows)
        else:
            line_ids = [r["id"] for r in self._line_item_rows if r.get("id")]
            raw_pt: list[dict[str, Any]] = []
            if line_ids:
                batch_size = 50
                for i in range(0, len(line_ids), batch_size):
                    batch = line_ids[i : i + batch_size]
                    raw_pt.extend(
                        await self._client.get_promoted_tweets(
                            account_id, line_item_ids=batch
                        )
                    )
            else:
                raw_pt = await self._client.get_promoted_tweets(account_id)
            rows = []
            for item in raw_pt:
                mapped = map_promoted_tweet_row(item, account_id=account_id)
                if mapped:
                    mapped["synced_at"] = now
                    rows.append(mapped)
            self._promoted_rows = rows
            count = await self._upsert_promoted_tweets(db, rows)

        await self._set_cursor_modified(db, cursor_key)
        await db.commit()

        elapsed = time.monotonic() - t0
        msg = f"{account_id} {cursor_key}: {count} записей за {elapsed:.1f}s"
        await log_sync_event(db, sync_log_id, "progress", msg)
        await db.commit()
        logger.info("X Ads %s", msg)
        return count, "success"

    async def _sync_stats(self, db: AsyncSession, sync_log_id: int) -> tuple[int, str]:
        cursor = await self._get_cursor(db, REPORT_KEY_AD_STATS)
        cursor_date = cursor.last_synced_date if cursor else None
        date_from, date_to = resolve_stats_range(cursor_date)

        if date_from > date_to:
            return 0, "skipped"

        promoted_ids = [r["id"] for r in self._promoted_rows if r.get("id")]
        if not promoted_ids:
            stmt = select(XadsPromotedTweet.id).where(
                XadsPromotedTweet.account_id == self._account_id
            )
            promoted_ids = list((await db.execute(stmt)).scalars().all())

        if not promoted_ids:
            logger.warning("X Ads: нет promoted tweets для stats")
            return 0, "skipped"

        campaign_names, promoted_campaign, promoted_line = build_promoted_tweet_lookups(
            self._promoted_rows,
            self._line_item_rows,
            self._campaign_rows,
        )

        chunk_days = max(1, min(90, int(self.settings.XADS_SYNC_CHUNK_DAYS)))
        chunks = iter_date_chunks(date_from, date_to, chunk_days)
        total = 0

        for chunk_from, chunk_to in chunks:
            if self._auth_failed:
                break
            t0 = time.monotonic()
            chunk_rows: list[dict[str, Any]] = []
            now = datetime.now(UTC)

            for i in range(0, len(promoted_ids), ENTITY_IDS_PER_JOB):
                if self._auth_failed:
                    break
                batch_ids = promoted_ids[i : i + ENTITY_IDS_PER_JOB]
                payload = await self._client.fetch_stats_async(
                    self._account_id,
                    entity_ids=batch_ids,
                    chunk_from=chunk_from,
                    chunk_to=chunk_to,
                )
                mapped = map_stats_payload(
                    payload,
                    account_id=self._account_id,
                    chunk_from=chunk_from,
                    chunk_to=chunk_to,
                    campaign_names=campaign_names,
                    line_item_campaign=promoted_campaign,
                    line_item_ids=promoted_line,
                )
                for row in mapped:
                    row["synced_at"] = now
                chunk_rows.extend(mapped)

            count = await self._upsert_stats(db, chunk_rows)
            await self._set_cursor_date(db, REPORT_KEY_AD_STATS, chunk_to)
            await db.commit()
            total += count

            elapsed = time.monotonic() - t0
            msg = (
                f"{self._account_id} {REPORT_KEY_AD_STATS} "
                f"{chunk_from}..{chunk_to}: {count} строк за {elapsed:.1f}s"
            )
            await log_sync_event(db, sync_log_id, "progress", msg)
            await db.commit()
            logger.info("X Ads %s", msg)

        return total, "success"

    async def _get_cursor(
        self,
        db: AsyncSession,
        cursor_key: str,
    ) -> XadsSyncCursor | None:
        stmt = select(XadsSyncCursor).where(
            XadsSyncCursor.account_id == self._account_id,
            XadsSyncCursor.cursor_key == cursor_key,
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    async def _set_cursor_date(
        self,
        db: AsyncSession,
        cursor_key: str,
        last_synced_date: date,
    ) -> None:
        now = datetime.now(UTC)
        stmt = insert(XadsSyncCursor).values(
            account_id=self._account_id,
            cursor_key=cursor_key,
            last_synced_date=last_synced_date,
            last_modified_at=now,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_xads_cursor",
            set_={
                "last_synced_date": last_synced_date,
                "last_modified_at": now,
            },
        )
        await db.execute(stmt)

    async def _set_cursor_modified(self, db: AsyncSession, cursor_key: str) -> None:
        now = datetime.now(UTC)
        stmt = insert(XadsSyncCursor).values(
            account_id=self._account_id,
            cursor_key=cursor_key,
            last_modified_at=now,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_xads_cursor",
            set_={"last_modified_at": now},
        )
        await db.execute(stmt)

    async def _upsert_campaigns(
        self,
        db: AsyncSession,
        rows: list[dict[str, Any]],
    ) -> int:
        return await self._upsert_table(db, XadsCampaign, rows, ("id", "account_id"))

    async def _upsert_line_items(
        self,
        db: AsyncSession,
        rows: list[dict[str, Any]],
    ) -> int:
        return await self._upsert_table(db, XadsLineItem, rows, ("id", "account_id"))

    async def _upsert_promoted_tweets(
        self,
        db: AsyncSession,
        rows: list[dict[str, Any]],
    ) -> int:
        return await self._upsert_table(db, XadsPromotedTweet, rows, ("id", "account_id"))

    async def _upsert_stats(
        self,
        db: AsyncSession,
        rows: list[dict[str, Any]],
    ) -> int:
        if not rows:
            return 0
        update_cols = {
            c.name: getattr(insert(XadsAdStatsDaily).excluded, c.name)
            for c in XadsAdStatsDaily.__table__.columns
            if c.name not in ("id", "account_id", "report_date", "promoted_tweet_id")
        }
        count = 0
        for i in range(0, len(rows), _UPSERT_BATCH):
            batch = rows[i : i + _UPSERT_BATCH]
            stmt = insert(XadsAdStatsDaily).values(batch)
            stmt = stmt.on_conflict_do_update(
                constraint="uq_xads_ad_stats_daily",
                set_=update_cols,
            )
            await db.execute(stmt)
            count += len(batch)
        return count

    async def _upsert_table(
        self,
        db: AsyncSession,
        table: type,
        rows: list[dict[str, Any]],
        pk: tuple[str, ...],
    ) -> int:
        if not rows:
            return 0
        exclude = set(pk)
        update_cols = {
            c.name: getattr(insert(table).excluded, c.name)
            for c in table.__table__.columns
            if c.name not in exclude
        }
        count = 0
        for i in range(0, len(rows), _UPSERT_BATCH):
            batch = rows[i : i + _UPSERT_BATCH]
            stmt = insert(table).values(batch)
            stmt = stmt.on_conflict_do_update(index_elements=list(pk), set_=update_cols)
            await db.execute(stmt)
            count += len(batch)
        return count


def _format_started_message(ctx: Any) -> str:
    return f"Старт X Ads ETL ({ctx.trigger}, {ctx.triggered_from})"
