"""ETL LinkedIn Ads → linkedin_* (Marketing API)."""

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
from ssp_linkedin.client import (
    LinkedInAuthError,
    LinkedInClient,
    LinkedInRateLimitError,
)
from ssp_linkedin.mapper import (
    map_ad_account_row,
    map_campaign_group_row,
    map_campaign_row,
    map_creative_analytics_rows,
    map_creative_row,
)
from ssp_linkedin.reports import (
    REPORT_KEY_CREATIVE_DAILY,
    iter_date_chunks,
    linkedin_ad_account_ids_whitelist,
    resolve_stats_range,
    sync_log_source,
)
from ssp_linkedin.reference.models import (
    LinkedInAdAccount,
    LinkedInCampaign,
    LinkedInCampaignGroup,
    LinkedInCreative,
    LinkedInCreativeStatsDaily,
    LinkedInSyncCursor,
)
from ssp_connector_core.sync_models import SyncLog
from ssp_connector_core.sync_context import get_sync_run_context
from ssp_connector_core.sync_events import log_sync_event

logger = logging.getLogger(__name__)

_UPSERT_BATCH = 500

_CATALOG_SPECS: tuple[tuple[str, str, type], ...] = (
    ("catalog:campaign_groups", "campaign_groups", LinkedInCampaignGroup),
    ("catalog:campaigns", "campaigns", LinkedInCampaign),
    ("catalog:creatives", "creatives", LinkedInCreative),
)


class LinkedInConnector(BaseConnector):
    """Discovery ad accounts, справочники и adAnalytics CREATIVE×DAILY."""

    def __init__(self, settings: Any | None = None) -> None:
        super().__init__(settings)
        token = (self.settings.LINKEDIN_OAUTH_TOKEN or "").strip()
        if not token:
            raise ValueError("LINKEDIN_OAUTH_TOKEN не задан")
        self._client = LinkedInClient(
            token,
            api_version=(self.settings.LINKEDIN_API_VERSION or "202605").strip(),
            client_id=(self.settings.LINKEDIN_OAUTH_CLIENT_ID or "").strip(),
            client_secret=(self.settings.LINKEDIN_OAUTH_CLIENT_SECRET or "").strip(),
            refresh_token=(self.settings.LINKEDIN_OAUTH_REFRESH_TOKEN or "").strip(),
        )
        self._auth_failed = False
        self._rate_limited = False

    async def fetch(self) -> list[dict[str, Any]]:
        return [{"accounts": []}]

    def parse(self, raw_data: list[Any]) -> list[dict[str, Any]]:
        return raw_data if raw_data else []

    async def load(self, db: AsyncSession, records: list[Any]) -> int:
        return await self.run(db)

    async def run(self, db: AsyncSession) -> int:
        """ETL по всем discovered ad accounts."""
        if self._auth_failed or self._rate_limited:
            return 0

        account_ids = await self._discover_accounts(db)
        if not account_ids:
            logger.warning("LinkedIn Ads: нет ad accounts после discovery")
            return 0

        total = 0
        for account_id in account_ids:
            if self._auth_failed or self._rate_limited:
                break
            total += await self._run_account(db, account_id)
        return total

    async def _discover_accounts(self, db: AsyncSession) -> list[int]:
        raw_accounts = await self._client.search_ad_accounts()
        whitelist = set(linkedin_ad_account_ids_whitelist())
        now = datetime.now(UTC)
        rows: list[dict[str, Any]] = []
        matched: list[int] = []

        for raw in raw_accounts:
            mapped = map_ad_account_row(raw)
            if not mapped:
                continue
            aid = int(mapped["id"])
            if whitelist and aid not in whitelist:
                continue
            mapped["synced_at"] = now
            rows.append(mapped)
            matched.append(aid)

        if rows:
            await self._upsert_account_rows(db, rows)
            await db.commit()

        logger.info(
            "LinkedIn Ads: discovery %d/%d accounts (whitelist=%s)",
            len(matched),
            len(raw_accounts),
            bool(whitelist),
        )
        return matched

    async def _run_account(self, db: AsyncSession, account_id: int) -> int:
        ctx = get_sync_run_context()
        source = sync_log_source(account_id)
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
            for cursor_key, entity, table in _CATALOG_SPECS:
                if self._auth_failed or self._rate_limited:
                    break
                count, status = await self._sync_catalog(
                    db,
                    log.id,
                    account_id=account_id,
                    cursor_key=cursor_key,
                    entity=entity,
                    table=table,
                )
                synced += count
                step_status[cursor_key] = status

            if not self._auth_failed and not self._rate_limited:
                count, status = await self._sync_creative_stats(db, log.id, account_id)
                synced += count
                step_status[REPORT_KEY_CREATIVE_DAILY] = status

            return await self._finalize_log(db, log, synced, step_status, t0)

        except LinkedInAuthError as exc:
            self._auth_failed = True
            log.status = "error"
            log.error_message = str(exc)[:2000]
            log.records_synced = synced
            log.finished_at = datetime.now(UTC)
            await log_sync_event(db, log.id, "error", f"Auth error: {exc}")
            await db.commit()
            raise
        except LinkedInRateLimitError as exc:
            self._rate_limited = True
            log.status = "partial_success" if synced else "error"
            log.error_message = str(exc)[:2000]
            log.records_synced = synced
            log.finished_at = datetime.now(UTC)
            await log_sync_event(db, log.id, "warning", f"Rate limit: {exc}")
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
        failed = [
            k
            for k, v in step_status.items()
            if v.startswith("failed") or v == "rate_limited"
        ]
        if failed and synced > 0:
            log.status = "partial_success"
        elif failed:
            log.status = "error"
        else:
            log.status = "success"

        elapsed = time.monotonic() - t0
        log.records_synced = synced
        log.finished_at = datetime.now(UTC)
        log.error_message = (
            json.dumps(step_status, ensure_ascii=False)[:2000] if failed else None
        )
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
        logger.info("LinkedIn %s: %s", log.source, finish_msg)
        return synced

    async def _get_cursor(
        self,
        db: AsyncSession,
        account_id: int,
        cursor_key: str,
    ) -> LinkedInSyncCursor | None:
        stmt = select(LinkedInSyncCursor).where(
            LinkedInSyncCursor.account_id == account_id,
            LinkedInSyncCursor.cursor_key == cursor_key,
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    async def _set_cursor_date(
        self,
        db: AsyncSession,
        account_id: int,
        cursor_key: str,
        last_synced_date: date,
    ) -> None:
        now = datetime.now(UTC)
        stmt = insert(LinkedInSyncCursor).values(
            account_id=account_id,
            cursor_key=cursor_key,
            last_synced_date=last_synced_date,
            updated_at=now,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_linkedin_sync_cursor",
            set_={
                "last_synced_date": last_synced_date,
                "updated_at": now,
            },
        )
        await db.execute(stmt)

    async def _sync_catalog(
        self,
        db: AsyncSession,
        sync_log_id: int,
        *,
        account_id: int,
        cursor_key: str,
        entity: str,
        table: type,
    ) -> tuple[int, str]:
        t0 = time.monotonic()
        fetchers = {
            "campaign_groups": self._client.search_campaign_groups,
            "campaigns": self._client.search_campaigns,
            "creatives": self._client.search_creatives,
        }
        mappers = {
            "campaign_groups": map_campaign_group_row,
            "campaigns": map_campaign_row,
            "creatives": map_creative_row,
        }
        try:
            raw_items = await fetchers[entity](account_id)
        except LinkedInRateLimitError:
            return 0, "rate_limited"
        except LinkedInAuthError:
            raise

        now = datetime.now(UTC)
        rows: list[dict[str, Any]] = []
        for raw in raw_items:
            mapped = mappers[entity](raw, account_id=account_id)
            if mapped:
                mapped["synced_at"] = now
                rows.append(mapped)

        constraint_map = {
            LinkedInCampaignGroup: "uq_linkedin_campaign_group",
            LinkedInCampaign: "uq_linkedin_campaign",
            LinkedInCreative: "uq_linkedin_creative",
        }
        count = await self._upsert_rows(db, table, rows, constraint=constraint_map[table])
        await self._set_cursor_date(db, account_id, cursor_key, date.today())
        await db.commit()

        elapsed = time.monotonic() - t0
        msg = f"{account_id} {cursor_key}: {count} записей за {elapsed:.1f}s"
        await log_sync_event(db, sync_log_id, "progress", msg)
        await db.commit()
        logger.info("LinkedIn %s", msg)
        return count, "success"

    async def _sync_creative_stats(
        self,
        db: AsyncSession,
        sync_log_id: int,
        account_id: int,
    ) -> tuple[int, str]:
        cursor = await self._get_cursor(db, account_id, REPORT_KEY_CREATIVE_DAILY)
        cursor_date = cursor.last_synced_date if cursor else None
        date_from, date_to = resolve_stats_range(cursor_date)

        if date_from > date_to:
            return 0, "skipped"

        campaign_by_creative = await self._creative_campaign_map(db, account_id)
        chunk_days = max(1, int(self.settings.LINKEDIN_SYNC_CHUNK_DAYS))
        chunks = iter_date_chunks(date_from, date_to, chunk_days)
        total = 0

        for chunk_from, chunk_to in chunks:
            if self._auth_failed or self._rate_limited:
                break
            t0 = time.monotonic()
            try:
                elements = await self._client.fetch_creative_analytics(
                    account_id,
                    chunk_from,
                    chunk_to,
                )
            except LinkedInRateLimitError:
                return total, "rate_limited"
            except LinkedInAuthError:
                raise

            rows = map_creative_analytics_rows(
                elements,
                account_id=account_id,
                campaign_id_by_creative=campaign_by_creative,
            )
            now = datetime.now(UTC)
            for row in rows:
                row["synced_at"] = now

            count = await self._upsert_stats(db, rows)
            await self._set_cursor_date(
                db, account_id, REPORT_KEY_CREATIVE_DAILY, chunk_to
            )
            await db.commit()
            total += count

            elapsed = time.monotonic() - t0
            msg = (
                f"{account_id} {REPORT_KEY_CREATIVE_DAILY} "
                f"{chunk_from}..{chunk_to}: {count} строк за {elapsed:.1f}s"
            )
            await log_sync_event(db, sync_log_id, "progress", msg)
            await db.commit()
            logger.info("LinkedIn %s", msg)

            if len(elements) >= 14_000:
                logger.warning(
                    "LinkedIn %s: near 15k element limit (%d), consider smaller chunks",
                    account_id,
                    len(elements),
                )

        return total, "success"

    async def _creative_campaign_map(
        self,
        db: AsyncSession,
        account_id: int,
    ) -> dict[int, int]:
        stmt = select(LinkedInCreative.id, LinkedInCreative.campaign_id).where(
            LinkedInCreative.account_id == account_id
        )
        result = await db.execute(stmt)
        out: dict[int, int] = {}
        for cid, camp_id in result.all():
            if camp_id is not None:
                out[int(cid)] = int(camp_id)
        return out

    async def _upsert_account_rows(
        self,
        db: AsyncSession,
        rows: list[dict[str, Any]],
    ) -> None:
        if not rows:
            return
        update_cols = {
            c.name: getattr(insert(LinkedInAdAccount).excluded, c.name)
            for c in LinkedInAdAccount.__table__.columns
            if c.name != "id"
        }
        for i in range(0, len(rows), _UPSERT_BATCH):
            batch = rows[i : i + _UPSERT_BATCH]
            stmt = insert(LinkedInAdAccount).values(batch)
            stmt = stmt.on_conflict_do_update(index_elements=["id"], set_=update_cols)
            await db.execute(stmt)

    async def _upsert_rows(
        self,
        db: AsyncSession,
        table: type,
        rows: list[dict[str, Any]],
        *,
        constraint: str,
    ) -> int:
        if not rows:
            return 0
        pk_cols = {c.name for c in table.__table__.primary_key.columns}
        update_cols = {
            c.name: getattr(insert(table).excluded, c.name)
            for c in table.__table__.columns
            if c.name not in pk_cols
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
        count = 0
        exclude = {"id"}
        update_cols = {
            c.name: getattr(insert(LinkedInCreativeStatsDaily).excluded, c.name)
            for c in LinkedInCreativeStatsDaily.__table__.columns
            if c.name not in exclude
        }
        for i in range(0, len(rows), _UPSERT_BATCH):
            batch = rows[i : i + _UPSERT_BATCH]
            stmt = insert(LinkedInCreativeStatsDaily).values(batch)
            stmt = stmt.on_conflict_do_update(
                constraint="uq_linkedin_creative_stats_daily",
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
