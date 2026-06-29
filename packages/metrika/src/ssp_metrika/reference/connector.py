"""ETL Яндекс.Метрика → metrika_* (Reports API)."""

from __future__ import annotations

import json
import logging
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ssp_connector_core.base import BaseConnector
from ssp_metrika.client import (
    MAX_PAGES_PER_CHUNK,
    MetrikaClient,
    MetrikaClientError,
    MetrikaDailyQuotaExceeded,
    MetrikaRateLimitError,
    MetrikaServerError,
)
from ssp_metrika.mapper import (
    parse_bytime_daily_rows,
    parse_goals,
    parse_stat_table_rows,
)
from ssp_metrika.reports import (
    CORE_DIMENSION_REPORTS,
    DAILY_TOTALS_METRICS,
    METRIC_NAMES_DAILY,
    MetrikaReportDef,
    iter_date_chunks,
    sync_log_source,
)
from ssp_metrika.reference.models import (
    MetrikaDailyTotal,
    MetrikaGoal,
    MetrikaReportRow,
    MetrikaSyncCursor,
)
from ssp_connector_core.sync_models import SyncLog
from ssp_connector_core.sync_context import get_sync_run_context
from ssp_connector_core.sync_events import log_sync_event

logger = logging.getLogger(__name__)

_REPORT_KEY_DAILY = "daily_totals"
_UPSERT_BATCH = 500


def sync_end_date() -> date:
    return date.today() - timedelta(days=1)


class MetrikaConnector(BaseConnector):
    """Загрузка агрегатов Reports API для настроенных счётчиков."""

    def __init__(self, settings: Any | None = None) -> None:
        super().__init__(settings)
        token = (self.settings.METRIKA_OAUTH_TOKEN or "").strip()
        if not token:
            raise ValueError("METRIKA_OAUTH_TOKEN не задан")
        self._client = MetrikaClient(
            token,
            timezone=self.settings.METRIKA_TIMEZONE,
        )
        self._counter_ids = self.settings.metrika_counter_ids_list
        self._daily_quota_hit = False

    async def fetch(self) -> list[dict[str, Any]]:
        return [{"date_to": sync_end_date(), "counters": []}]

    def parse(self, raw_data: list[Any]) -> list[dict[str, Any]]:
        return raw_data if raw_data else []

    async def load(self, db: AsyncSession, records: list[Any]) -> int:
        return await self.run(db)

    async def run(self, db: AsyncSession) -> int:
        """Инкрементальный ETL с commit после каждого чанка."""
        if not self._counter_ids:
            logger.warning("Metrika: список счётчиков пуст")
            return 0

        date_to = sync_end_date()
        total = 0
        for counter_id in self._counter_ids:
            if self._daily_quota_hit:
                break
            total += await self._run_counter(db, counter_id, date_to)
        return total

    async def _run_counter(self, db: AsyncSession, counter_id: int, date_to: date) -> int:
        ctx = get_sync_run_context()
        source = sync_log_source(counter_id)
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

        trigger_msg = _format_started_message(ctx)
        await log_sync_event(db, log.id, "started", trigger_msg)
        await db.commit()

        report_status: dict[str, str] = {}
        synced = 0
        t0 = time.monotonic()
        logger.info(
            "Metrika %s: старт ETL, период %s..%s, отчётов %d",
            counter_id,
            self.settings.METRIKA_SYNC_START_DATE,
            date_to,
            len(CORE_DIMENSION_REPORTS),
        )

        try:
            if self._daily_quota_hit:
                return 0

            count, status = await self._sync_daily_totals(db, log.id, counter_id, date_to)
            synced += count
            report_status[_REPORT_KEY_DAILY] = status

            if self._daily_quota_hit:
                return await self._finalize_log(db, log, synced, report_status, t0)

            count, status = await self._sync_goals(db, log.id, counter_id)
            synced += count
            report_status["goals"] = status

            for report_def in CORE_DIMENSION_REPORTS:
                if self._daily_quota_hit:
                    break
                count, status = await self._sync_dimension_report(
                    db, log.id, counter_id, report_def, date_to
                )
                synced += count
                report_status[report_def.key] = status

            return await self._finalize_log(db, log, synced, report_status, t0)

        except MetrikaDailyQuotaExceeded as exc:
            self._daily_quota_hit = True
            await log_sync_event(
                db,
                log.id,
                "error",
                f"Дневная квота API исчерпана: {exc}",
            )
            log.status = "partial_success" if synced > 0 else "error"
            log.error_message = json.dumps(report_status, ensure_ascii=False)[:2000]
            log.records_synced = synced
            log.finished_at = datetime.now(UTC)
            await db.commit()
            logger.info(
                "Metrika %s: дневная квота, ETL остановлен (курсоры сохранены)",
                counter_id,
            )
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
        report_status: dict[str, str],
        t0: float,
    ) -> int:
        failed = [k for k, v in report_status.items() if v.startswith("failed")]
        if failed and synced > 0:
            log.status = "partial_success"
        elif failed:
            log.status = "error"
        else:
            log.status = "success"

        elapsed = time.monotonic() - t0
        log.records_synced = synced
        log.finished_at = datetime.now(UTC)
        log.error_message = json.dumps(report_status, ensure_ascii=False)[:2000] if failed else None

        finish_msg = (
            f"Завершено: {synced} записей за {elapsed:.0f}s"
            + (f", предупреждения: {', '.join(failed)}" if failed else "")
        )
        await log_sync_event(
            db,
            log.id,
            "finished" if log.status == "success" else "warning",
            finish_msg,
            details={"report_status": report_status},
        )
        await db.commit()
        logger.info("Metrika %s: %s", log.source.replace("metrika:", ""), finish_msg)
        return synced

    async def _resolve_range(
        self,
        db: AsyncSession,
        counter_id: int,
        report_key: str,
    ) -> tuple[date, date]:
        date_to = sync_end_date()
        start: date = self.settings.METRIKA_SYNC_START_DATE
        stmt = select(MetrikaSyncCursor.last_synced_date).where(
            MetrikaSyncCursor.counter_id == counter_id,
            MetrikaSyncCursor.report_key == report_key,
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is not None:
            lookback = max(0, self.settings.METRIKA_SYNC_LOOKBACK_DAYS)
            start = row - timedelta(days=lookback)
        if start > date_to:
            return date_to + timedelta(days=1), date_to
        return start, date_to

    async def _sync_daily_totals(
        self,
        db: AsyncSession,
        sync_log_id: int,
        counter_id: int,
        date_to: date,
    ) -> tuple[int, str]:
        date_from, _ = await self._resolve_range(db, counter_id, _REPORT_KEY_DAILY)
        if date_from > date_to:
            return 0, "skipped"

        t0 = time.monotonic()
        bytime = await self._client.get_stat_bytime(
            counter_id,
            date1=date_from.isoformat(),
            date2=date_to.isoformat(),
            metrics=DAILY_TOTALS_METRICS,
        )
        daily_rows = parse_bytime_daily_rows(counter_id, bytime, METRIC_NAMES_DAILY)
        now = datetime.now(UTC)
        count = await self._upsert_daily(db, daily_rows, now)
        await self._set_cursor(db, counter_id, _REPORT_KEY_DAILY, date_to)
        await db.commit()

        elapsed = time.monotonic() - t0
        msg = f"daily_totals: {count} строк за {elapsed:.1f}s"
        await log_sync_event(db, sync_log_id, "progress", msg)
        await db.commit()
        logger.info("Metrika %s %s", counter_id, msg)
        return count, "success"

    async def _sync_goals(
        self,
        db: AsyncSession,
        sync_log_id: int,
        counter_id: int,
    ) -> tuple[int, str]:
        t0 = time.monotonic()
        goals_raw = await self._client.get_goals(counter_id)
        goal_rows = parse_goals(counter_id, goals_raw)
        now = datetime.now(UTC)
        count = await self._upsert_goals(db, goal_rows, now)
        await db.commit()
        elapsed = time.monotonic() - t0
        msg = f"goals: {count} целей за {elapsed:.1f}s"
        await log_sync_event(db, sync_log_id, "progress", msg)
        await db.commit()
        logger.info("Metrika %s %s", counter_id, msg)
        return count, "success"

    async def _sync_dimension_report(
        self,
        db: AsyncSession,
        sync_log_id: int,
        counter_id: int,
        report_def: MetrikaReportDef,
        date_to: date,
    ) -> tuple[int, str]:
        date_from, date_end = await self._resolve_range(db, counter_id, report_def.key)
        if date_from > date_end:
            return 0, "skipped"

        chunk_days = max(1, self.settings.METRIKA_SYNC_CHUNK_DAYS)
        chunks = iter_date_chunks(date_from, date_end, chunk_days)
        total_rows = 0
        last_ok_end: date | None = None

        for idx, (chunk_from, chunk_to) in enumerate(chunks, start=1):
            if self._daily_quota_hit:
                break
            try:
                t0 = time.monotonic()
                rows = await self._fetch_report_chunk(
                    counter_id, report_def, chunk_from, chunk_to
                )
                now = datetime.now(UTC)
                count = await self._upsert_report_rows(db, rows, now)
                await self._set_cursor(db, counter_id, report_def.key, chunk_to)
                await db.commit()
                total_rows += count
                last_ok_end = chunk_to
                elapsed = time.monotonic() - t0
                msg = (
                    f"{report_def.key} chunk {idx}/{len(chunks)} "
                    f"[{chunk_from}..{chunk_to}]: {count} строк за {elapsed:.1f}s"
                )
                await log_sync_event(db, sync_log_id, "progress", msg)
                await db.commit()
                logger.info("Metrika %s %s", counter_id, msg)
            except MetrikaDailyQuotaExceeded:
                self._daily_quota_hit = True
                await log_sync_event(
                    db,
                    sync_log_id,
                    "error",
                    "Дневная квота API — остановка ETL",
                )
                await db.commit()
                raise
            except (MetrikaRateLimitError, MetrikaServerError) as exc:
                warn = (
                    f"{report_def.key} chunk {idx}/{len(chunks)} "
                    f"[{chunk_from}..{chunk_to}]: {exc}"
                )
                await log_sync_event(db, sync_log_id, "warning", warn)
                await db.commit()
                logger.warning("Metrika %s %s", counter_id, warn)
                return total_rows, f"failed: {exc}"
            except MetrikaClientError as exc:
                err = f"{report_def.key}: {exc}"
                await log_sync_event(db, sync_log_id, "error", err)
                await db.commit()
                logger.error("Metrika %s %s", counter_id, err)
                return total_rows, f"client_error: {exc}"

        if last_ok_end is not None and last_ok_end < date_end and not self._daily_quota_hit:
            return total_rows, "partial"
        return total_rows, "success"

    async def _fetch_report_chunk(
        self,
        counter_id: int,
        report_def: MetrikaReportDef,
        date_from: date,
        date_to: date,
    ) -> list[dict[str, Any]]:
        all_rows: list[dict[str, Any]] = []
        offset = 1
        pages = 0
        date1 = date_from.isoformat()
        date2 = date_to.isoformat()

        while pages < MAX_PAGES_PER_CHUNK:
            resp = await self._client.get_stat_data(
                counter_id,
                date1=date1,
                date2=date2,
                metrics=report_def.metrics,
                dimensions=report_def.dimensions,
                limit=report_def.row_limit,
                offset=offset,
                include_undefined=report_def.include_undefined,
            )
            if resp.get("sampled"):
                logger.warning(
                    "Metrika %s %s [%s..%s]: sampled=true share=%s",
                    counter_id,
                    report_def.key,
                    date1,
                    date2,
                    resp.get("sample_share"),
                )
            parsed = parse_stat_table_rows(
                counter_id,
                report_def.key,
                date_from,
                resp,
            )
            all_rows.extend(parsed)
            total = resp.get("total_rows")
            pages += 1
            if not isinstance(total, int) or offset + report_def.row_limit > total:
                break
            if len(parsed) == 0:
                break
            offset += report_def.row_limit

        if pages >= MAX_PAGES_PER_CHUNK:
            logger.warning(
                "Metrika %s %s [%s..%s]: достигнут лимит страниц %d",
                counter_id,
                report_def.key,
                date1,
                date2,
                MAX_PAGES_PER_CHUNK,
            )
        return all_rows

    async def _set_cursor(
        self,
        db: AsyncSession,
        counter_id: int,
        report_key: str,
        synced_date: date,
    ) -> None:
        stmt = insert(MetrikaSyncCursor).values(
            {
                "counter_id": counter_id,
                "report_key": report_key,
                "last_synced_date": synced_date,
            }
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_metrika_cursor",
            set_={"last_synced_date": stmt.excluded.last_synced_date},
        )
        await db.execute(stmt)

    async def _upsert_daily(
        self,
        db: AsyncSession,
        rows: list[dict[str, Any]],
        now: datetime,
    ) -> int:
        if not rows:
            return 0
        payload: list[dict[str, Any]] = []
        for r in rows:
            payload.append(
                {
                    "counter_id": r["counter_id"],
                    "report_date": r["report_date"],
                    "visits": r.get("visits"),
                    "users": r.get("users"),
                    "bounce_rate": _to_decimal(r.get("bounce_rate")),
                    "page_depth": _to_decimal(r.get("page_depth")),
                    "avg_visit_duration_seconds": _to_decimal(
                        r.get("avg_visit_duration_seconds")
                    ),
                    "sampled": bool(r.get("sampled")),
                    "sample_share": _to_decimal(r.get("sample_share")),
                    "synced_at": now,
                }
            )
        for i in range(0, len(payload), _UPSERT_BATCH):
            chunk = payload[i : i + _UPSERT_BATCH]
            stmt = insert(MetrikaDailyTotal).values(chunk)
            stmt = stmt.on_conflict_do_update(
                constraint="uq_metrika_daily_counter_date",
                set_={
                    "visits": stmt.excluded.visits,
                    "users": stmt.excluded.users,
                    "bounce_rate": stmt.excluded.bounce_rate,
                    "page_depth": stmt.excluded.page_depth,
                    "avg_visit_duration_seconds": stmt.excluded.avg_visit_duration_seconds,
                    "sampled": stmt.excluded.sampled,
                    "sample_share": stmt.excluded.sample_share,
                    "synced_at": stmt.excluded.synced_at,
                },
            )
            await db.execute(stmt)
        return len(payload)

    async def _upsert_report_rows(
        self,
        db: AsyncSession,
        rows: list[dict[str, Any]],
        now: datetime,
    ) -> int:
        if not rows:
            return 0
        payload: list[dict[str, Any]] = []
        for r in rows:
            payload.append(
                {
                    "counter_id": r["counter_id"],
                    "report_key": r["report_key"],
                    "report_date": r["report_date"],
                    "dimension_key": r["dimension_key"],
                    "dimension_values": r["dimension_values"],
                    "metrics": r["metrics"],
                    "synced_at": now,
                }
            )
        for i in range(0, len(payload), _UPSERT_BATCH):
            chunk = payload[i : i + _UPSERT_BATCH]
            stmt = insert(MetrikaReportRow).values(chunk)
            stmt = stmt.on_conflict_do_update(
                constraint="uq_metrika_report_row_natural",
                set_={
                    "dimension_values": stmt.excluded.dimension_values,
                    "metrics": stmt.excluded.metrics,
                    "synced_at": stmt.excluded.synced_at,
                },
            )
            await db.execute(stmt)
        return len(payload)

    async def _upsert_goals(
        self,
        db: AsyncSession,
        rows: list[dict[str, Any]],
        now: datetime,
    ) -> int:
        if not rows:
            return 0
        payload: list[dict[str, Any]] = []
        for r in rows:
            payload.append(
                {
                    "counter_id": r["counter_id"],
                    "goal_id": r["goal_id"],
                    "name": r["name"],
                    "goal_type": r["goal_type"],
                    "is_favorite": r["is_favorite"],
                    "raw_json": r.get("raw_json"),
                    "synced_at": now,
                }
            )
        stmt = insert(MetrikaGoal).values(payload)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_metrika_goal",
            set_={
                "name": stmt.excluded.name,
                "goal_type": stmt.excluded.goal_type,
                "is_favorite": stmt.excluded.is_favorite,
                "raw_json": stmt.excluded.raw_json,
                "synced_at": stmt.excluded.synced_at,
            },
        )
        await db.execute(stmt)
        return len(payload)


def _format_started_message(ctx: Any) -> str:
    if ctx.trigger == "scheduled":
        origin = ctx.triggered_from or "cron"
        return f"Синхронизация запущена автоматически ({origin})"
    if ctx.trigger == "cli":
        return f"Синхронизация запущена из CLI ({ctx.triggered_from or 'cli'})"
    page = ctx.triggered_from or "неизвестная страница"
    user = f", пользователь {ctx.actor_username}" if ctx.actor_username else ""
    return f"Синхронизация запущена вручную со страницы {page}{user}"


def _to_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except Exception:
        return None
