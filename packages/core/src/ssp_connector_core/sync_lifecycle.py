"""Sync log lifecycle helpers for reference connectors."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from ssp_connector_core.sync_context import SyncRunContext, get_sync_run_context
from ssp_connector_core.sync_events import log_sync_event
from ssp_connector_core.sync_models import SyncLog


def format_started_message(ctx: SyncRunContext) -> str:
    if ctx.trigger == "scheduled":
        origin = ctx.triggered_from or "cron"
        return f"Синхронизация запущена автоматически ({origin})"
    if ctx.trigger == "cli":
        return f"Синхронизация запущена из CLI ({ctx.triggered_from or 'cli'})"
    page = ctx.triggered_from or "неизвестная страница"
    user = f", пользователь {ctx.actor_username}" if ctx.actor_username else ""
    return f"Синхронизация запущена вручную со страницы {page}{user}"


def apply_sync_context(log: SyncLog) -> None:
    ctx = get_sync_run_context()
    log.trigger = ctx.trigger
    log.triggered_from = ctx.triggered_from
    log.actor_username = ctx.actor_username


async def begin_sync_log(db: AsyncSession, source: str) -> SyncLog:
    log = SyncLog(
        source=source,
        status="running",
        started_at=datetime.now(UTC),
    )
    apply_sync_context(log)
    db.add(log)
    await db.flush()
    await log_sync_event(
        db,
        log.id,
        "started",
        format_started_message(get_sync_run_context()),
    )
    return log


async def finish_sync_log(
    db: AsyncSession,
    log: SyncLog,
    *,
    status: str,
    records_synced: int,
    message: str,
    error_message: str | None = None,
) -> None:
    log.status = status
    log.records_synced = records_synced
    log.error_message = error_message
    log.finished_at = datetime.now(UTC)
    event_type = "finished"
    if status == "error":
        event_type = "error"
    elif status == "partial_success":
        event_type = "warning"
    await log_sync_event(db, log.id, event_type, message)
