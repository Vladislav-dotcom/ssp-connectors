"""Timeline events for sync runs."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ssp_connector_core.sync_models import SyncEvent

logger = logging.getLogger(__name__)


async def log_sync_event(
    db: AsyncSession,
    sync_log_id: int,
    event_type: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> None:
    try:
        db.add(
            SyncEvent(
                sync_log_id=sync_log_id,
                event_type=event_type,
                message=message,
                details=details,
            )
        )
        await db.flush()
    except Exception as exc:
        logger.warning(
            "Не удалось записать sync_event log_id=%s: %s", sync_log_id, exc
        )
