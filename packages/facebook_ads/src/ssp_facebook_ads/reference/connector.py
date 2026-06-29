"""ETL Facebook Ads → facebook_* (Meta Marketing API)."""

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
from ssp_facebook_ads.client import (
    FacebookAdsApiError,
    FacebookAdsAuthError,
    FacebookAdsClient,
    FacebookAdsRateLimitError,
)
from ssp_facebook_ads.mapper import (
    map_ad_account_row,
    map_ad_row,
    map_adset_row,
    map_campaign_row,
    map_insights_rows,
)
from ssp_facebook_ads.reports import (
    AD_ACCOUNT_FIELDS,
    AD_FIELDS,
    ADSET_FIELDS,
    CAMPAIGN_FIELDS,
    INSIGHTS_FIELDS,
    REPORT_KEY_AD_INSIGHTS,
    iter_date_chunks,
    match_account_name,
    normalize_ad_account_id,
    resolve_stats_range,
    sync_log_source,
)
from ssp_facebook_ads.reference.models import (
    FacebookAd,
    FacebookAdAccount,
    FacebookAdSet,
    FacebookAdStatsDaily,
    FacebookCampaign,
    FacebookSyncCursor,
)
from ssp_connector_core.sync_models import SyncLog
from ssp_connector_core.sync_context import get_sync_run_context
from ssp_connector_core.sync_events import log_sync_event

logger = logging.getLogger(__name__)

_CATALOG_SPECS: tuple[tuple[str, str, tuple[str, ...], type], ...] = (
    ("catalog:campaigns", "campaigns", CAMPAIGN_FIELDS, FacebookCampaign),
    ("catalog:adsets", "adsets", ADSET_FIELDS, FacebookAdSet),
    ("catalog:ads", "ads", AD_FIELDS, FacebookAd),
)


class FacebookAdsConnector(BaseConnector):
    """Discovery ad accounts, справочники и Insights daily."""

    def __init__(
        self,
        settings: Any | None = None,
        *,
        force_full_history: bool = False,
    ) -> None:
        super().__init__(settings)
        token = (self.settings.FACEBOOK_ADS_ACCESS_TOKEN or "").strip()
        if not token:
            raise ValueError("FACEBOOK_ADS_ACCESS_TOKEN не задан")
        self._force_full_history = force_full_history
        self._client = FacebookAdsClient(
            token,
            app_secret=(self.settings.FACEBOOK_ADS_APP_SECRET or "").strip(),
            api_version=(self.settings.FACEBOOK_ADS_API_VERSION or "v21.0").strip(),
            max_parallel=int(self.settings.FACEBOOK_PARALLEL),
            max_retries_rate=int(self.settings.FACEBOOK_MAX_RETRIES_RATE),
            max_retries_http=int(self.settings.FACEBOOK_MAX_RETRIES_HTTP),
            throttle_soft_pct=int(self.settings.FACEBOOK_THROTTLE_SOFT_PCT),
            throttle_hard_pct=int(self.settings.FACEBOOK_THROTTLE_HARD_PCT),
        )
        self._auth_failed = False
        self._page_log_every = max(1, int(self.settings.FACEBOOK_PAGE_LOG_EVERY))
        self._upsert_batch = max(1, int(self.settings.FACEBOOK_UPSERT_PAGE_SIZE))

    async def fetch(self) -> list[dict[str, Any]]:
        return [{"accounts": []}]

    def parse(self, raw_data: list[Any]) -> list[dict[str, Any]]:
        return raw_data if raw_data else []

    async def load(self, db: AsyncSession, records: list[Any]) -> int:
        return await self.run(db)

    async def run(self, db: AsyncSession) -> int:
        """ETL по всем отфильтрованным ad accounts."""
        if self._auth_failed:
            return 0

        account_ids = await self._discover_accounts(db)
        if not account_ids:
            logger.warning("Facebook Ads: нет ad accounts после фильтра")
            return 0

        total = 0
        for ad_account_id in account_ids:
            if self._auth_failed:
                break
            total += await self._run_account(db, ad_account_id)
        return total

    async def _discover_accounts(self, db: AsyncSession) -> list[str]:
        """Загрузка ad accounts и фильтр по имени."""
        raw_accounts = await self._client.get_ad_accounts(fields=list(AD_ACCOUNT_FIELDS))
        now = datetime.now(UTC)
        rows: list[dict[str, Any]] = []
        matched_ids: list[str] = []

        for raw in raw_accounts:
            mapped = map_ad_account_row(raw)
            if not mapped:
                continue
            if not match_account_name(mapped["name"]):
                continue
            mapped["synced_at"] = now
            rows.append(mapped)
            matched_ids.append(mapped["id"])

        if rows:
            await self._upsert_account_rows(db, rows)
            await db.commit()

        logger.info(
            "Facebook Ads: discovery %d/%d accounts (filter=%s)",
            len(matched_ids),
            len(raw_accounts),
            self.settings.facebook_account_name_filters,
        )
        return matched_ids

    async def _run_account(self, db: AsyncSession, ad_account_id: str) -> int:
        account_id = normalize_ad_account_id(ad_account_id)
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

        usage = self._client.last_usage
        started_details: dict[str, Any] = {
            "account_id": account_id,
            "filter": self.settings.facebook_account_name_filters,
            "force_full_history": self._force_full_history,
        }
        if usage:
            started_details["usage"] = usage.to_dict()
            started_details["tier"] = usage.tier

        await log_sync_event(
            db,
            log.id,
            "started",
            _format_started_message(ctx, account_id=account_id),
            details=started_details,
        )
        await db.commit()

        step_status: dict[str, str] = {}
        synced = 0
        t0 = time.monotonic()

        for cursor_key, entity, fields, table in _CATALOG_SPECS:
            if self._auth_failed:
                break
            try:
                count, status = await self._sync_catalog(
                    db,
                    log.id,
                    ad_account_id=account_id,
                    cursor_key=cursor_key,
                    entity=entity,
                    fields=list(fields),
                    table=table,
                )
                synced += count
                step_status[cursor_key] = status
            except FacebookAdsAuthError as exc:
                await self._handle_auth_error(db, log, synced, exc)
                raise
            except FacebookAdsRateLimitError as exc:
                step_status[cursor_key] = "rate_limited"
                await self._log_step_warning(
                    db,
                    log.id,
                    f"Rate limit на {cursor_key}: {exc}",
                    exc,
                )
                break
            except FacebookAdsApiError as exc:
                step_status[cursor_key] = f"failed:{exc.error_code}"
                await self._log_step_warning(db, log.id, f"Ошибка {cursor_key}: {exc}", exc)
            except Exception as exc:
                step_status[cursor_key] = "failed"
                await self._log_step_warning(db, log.id, f"Ошибка {cursor_key}: {exc}", exc)

        if not self._auth_failed and "rate_limited" not in step_status.values():
            try:
                count, status = await self._sync_insights(db, log.id, account_id)
                synced += count
                step_status[REPORT_KEY_AD_INSIGHTS] = status
            except FacebookAdsAuthError as exc:
                await self._handle_auth_error(db, log, synced, exc)
                raise
            except FacebookAdsRateLimitError as exc:
                step_status[REPORT_KEY_AD_INSIGHTS] = "rate_limited"
                await self._log_step_warning(
                    db,
                    log.id,
                    f"Rate limit на insights: {exc}",
                    exc,
                )
            except FacebookAdsApiError as exc:
                step_status[REPORT_KEY_AD_INSIGHTS] = f"failed:{exc.error_code}"
                await self._log_step_warning(db, log.id, f"Ошибка insights: {exc}", exc)
            except Exception as exc:
                step_status[REPORT_KEY_AD_INSIGHTS] = "failed"
                await self._log_step_warning(db, log.id, f"Ошибка insights: {exc}", exc)

        return await self._finalize_log(db, log, synced, step_status, t0)

    async def _handle_auth_error(
        self,
        db: AsyncSession,
        log: SyncLog,
        synced: int,
        exc: FacebookAdsAuthError,
    ) -> None:
        self._auth_failed = True
        log.status = "error"
        log.error_message = str(exc)[:2000]
        log.records_synced = synced
        log.finished_at = datetime.now(UTC)
        await log_sync_event(db, log.id, "error", f"Auth error: {exc}", details={"code": 190})
        await db.commit()

    async def _log_step_warning(
        self,
        db: AsyncSession,
        sync_log_id: int,
        message: str,
        exc: Exception,
    ) -> None:
        details: dict[str, Any] = {"error": str(exc)[:500]}
        if isinstance(exc, FacebookAdsApiError):
            details["error_code"] = exc.error_code
            details["error_subcode"] = exc.error_subcode
            details["http_status"] = exc.http_status
        usage = self._client.last_usage
        if usage:
            details["usage"] = usage.to_dict()
        await log_sync_event(db, sync_log_id, "warning", message[:2000], details=details)
        await db.commit()
        logger.warning("Facebook Ads %s", message)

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
        succeeded = [k for k, v in step_status.items() if v == "success"]
        if failed and succeeded:
            log.status = "partial_success"
        elif failed and not succeeded:
            log.status = "error"
        elif step_status:
            log.status = "success"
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
        event_type = "finished" if log.status == "success" else "warning"
        await log_sync_event(
            db,
            log.id,
            event_type,
            finish_msg,
            details={"step_status": step_status},
        )
        await db.commit()
        logger.info("Facebook Ads %s: %s", log.source, finish_msg)
        return synced

    async def _get_cursor(
        self,
        db: AsyncSession,
        ad_account_id: str,
        cursor_key: str,
    ) -> FacebookSyncCursor | None:
        stmt = select(FacebookSyncCursor).where(
            FacebookSyncCursor.ad_account_id == ad_account_id,
            FacebookSyncCursor.cursor_key == cursor_key,
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    async def _set_cursor_date(
        self,
        db: AsyncSession,
        ad_account_id: str,
        cursor_key: str,
        last_synced_date: date,
    ) -> None:
        now = datetime.now(UTC)
        stmt = insert(FacebookSyncCursor).values(
            ad_account_id=ad_account_id,
            cursor_key=cursor_key,
            last_synced_date=last_synced_date,
            last_modified_at=now,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_facebook_cursor",
            set_={
                "last_synced_date": last_synced_date,
                "last_modified_at": now,
            },
        )
        await db.execute(stmt)

    async def _set_cursor_modified(
        self,
        db: AsyncSession,
        ad_account_id: str,
        cursor_key: str,
    ) -> None:
        now = datetime.now(UTC)
        stmt = insert(FacebookSyncCursor).values(
            ad_account_id=ad_account_id,
            cursor_key=cursor_key,
            last_modified_at=now,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_facebook_cursor",
            set_={"last_modified_at": now},
        )
        await db.execute(stmt)

    async def _sync_catalog(
        self,
        db: AsyncSession,
        sync_log_id: int,
        *,
        ad_account_id: str,
        cursor_key: str,
        entity: str,
        fields: list[str],
        table: type,
    ) -> tuple[int, str]:
        t0 = time.monotonic()
        iterators = {
            "campaigns": self._client.iter_campaigns,
            "adsets": self._client.iter_adsets,
            "ads": self._client.iter_ads,
        }
        mappers = {
            "campaigns": map_campaign_row,
            "adsets": map_adset_row,
            "ads": map_ad_row,
        }
        constraint_map = {
            FacebookCampaign: "uq_facebook_campaign",
            FacebookAdSet: "uq_facebook_ad_set",
            FacebookAd: "uq_facebook_ad",
        }

        total = 0
        async for page in iterators[entity](ad_account_id, fields=fields):
            now = datetime.now(UTC)
            rows: list[dict[str, Any]] = []
            for raw in page["items"]:
                mapped = mappers[entity](raw, ad_account_id=ad_account_id)
                if mapped:
                    mapped["synced_at"] = now
                    rows.append(mapped)

            if rows:
                total += await self._upsert_rows(
                    db,
                    table,
                    rows,
                    constraint=constraint_map[table],
                )
                await db.commit()

            page_num = page["page"]
            if page_num == 1 or page_num % self._page_log_every == 0:
                msg = (
                    f"{ad_account_id} {cursor_key} page={page_num} "
                    f"batch={len(rows)} total={total}"
                )
                await log_sync_event(
                    db,
                    sync_log_id,
                    "progress",
                    msg,
                    details={"usage": page.get("usage"), "page": page_num, "total": total},
                )
                await db.commit()
                logger.info("Facebook Ads %s", msg)

        await self._set_cursor_modified(db, ad_account_id, cursor_key)
        await db.commit()

        elapsed = time.monotonic() - t0
        msg = f"{ad_account_id} {cursor_key}: {total} записей за {elapsed:.1f}s"
        await log_sync_event(db, sync_log_id, "progress", msg, details={"total": total})
        await db.commit()
        logger.info("Facebook Ads %s", msg)
        return total, "success"

    async def _sync_insights(
        self,
        db: AsyncSession,
        sync_log_id: int,
        ad_account_id: str,
    ) -> tuple[int, str]:
        cursor = await self._get_cursor(db, ad_account_id, REPORT_KEY_AD_INSIGHTS)
        cursor_date = None if self._force_full_history else (
            cursor.last_synced_date if cursor else None
        )
        date_from, date_to = resolve_stats_range(cursor_date)

        if date_from > date_to:
            return 0, "skipped"

        chunk_days = max(1, int(self.settings.FACEBOOK_SYNC_CHUNK_DAYS))
        force_async_days = max(1, int(self.settings.FACEBOOK_INSIGHTS_FORCE_ASYNC_DAYS))
        chunks = iter_date_chunks(date_from, date_to, chunk_days)
        total = 0
        fields = list(INSIGHTS_FIELDS)

        for chunk_from, chunk_to in chunks:
            if self._auth_failed:
                break
            t0 = time.monotonic()
            chunk_span = (chunk_to - chunk_from).days
            use_async = self._force_full_history or chunk_span >= force_async_days
            items = await self._client.fetch_insights(
                ad_account_id,
                date_from=chunk_from.isoformat(),
                date_to=chunk_to.isoformat(),
                fields=fields,
                force_async=use_async,
            )
            rows = map_insights_rows(items, ad_account_id=ad_account_id)
            now = datetime.now(UTC)
            for row in rows:
                row["synced_at"] = now

            count = await self._upsert_stats(db, rows)
            await self._set_cursor_date(db, ad_account_id, REPORT_KEY_AD_INSIGHTS, chunk_to)
            await db.commit()
            total += count

            elapsed = time.monotonic() - t0
            usage = self._client.last_usage
            msg = (
                f"{ad_account_id} {REPORT_KEY_AD_INSIGHTS} "
                f"{chunk_from}..{chunk_to}: {count} строк за {elapsed:.1f}s"
            )
            await log_sync_event(
                db,
                sync_log_id,
                "progress",
                msg,
                details={
                    "usage": usage.to_dict() if usage else {},
                    "chunk_days": chunk_days,
                    "async": use_async,
                    "count": count,
                },
            )
            await db.commit()
            logger.info("Facebook Ads %s", msg)

        return total, "success"

    async def _upsert_account_rows(
        self,
        db: AsyncSession,
        rows: list[dict[str, Any]],
    ) -> None:
        if not rows:
            return
        update_cols = {
            c.name: getattr(insert(FacebookAdAccount).excluded, c.name)
            for c in FacebookAdAccount.__table__.columns
            if c.name != "id"
        }
        for i in range(0, len(rows), self._upsert_batch):
            batch = rows[i : i + self._upsert_batch]
            stmt = insert(FacebookAdAccount).values(batch)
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
        for i in range(0, len(rows), self._upsert_batch):
            batch = rows[i : i + self._upsert_batch]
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
            c.name: getattr(insert(FacebookAdStatsDaily).excluded, c.name)
            for c in FacebookAdStatsDaily.__table__.columns
            if c.name not in exclude
        }
        for i in range(0, len(rows), self._upsert_batch):
            batch = rows[i : i + self._upsert_batch]
            stmt = insert(FacebookAdStatsDaily).values(batch)
            stmt = stmt.on_conflict_do_update(
                constraint="uq_facebook_ad_stats_daily",
                set_=update_cols,
            )
            await db.execute(stmt)
            count += len(batch)
        return count


def _format_started_message(ctx: Any, *, account_id: str = "") -> str:
    parts = [f"trigger={ctx.trigger}"]
    if account_id:
        parts.append(f"account={account_id}")
    if ctx.triggered_from:
        parts.append(f"from={ctx.triggered_from}")
    if ctx.actor_username:
        parts.append(f"user={ctx.actor_username}")
    return ", ".join(parts)
