"""ETL-коннектор курсов валют ЦБ РФ → exchange_rates."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ssp_connector_core.base import BaseConnector
from ssp_cbr.client import (
    CBR_VAL_EUR,
    CBR_VAL_USD,
    LABEL_EUR_USD,
    LABEL_USD_RUB,
    CbrClient,
)
from ssp_cbr.reference.models import ExchangeRate
from ssp_connector_core.sync_lifecycle import begin_sync_log, finish_sync_log

logger = logging.getLogger(__name__)

SOURCE = "cbr"
_UPSERT_BATCH = 500


def iter_calendar_days(date_from: date, date_to: date) -> list[date]:
    """Все календарные дни в диапазоне включительно."""
    if date_to < date_from:
        return []
    days: list[date] = []
    current = date_from
    while current <= date_to:
        days.append(current)
        current += timedelta(days=1)
    return days


def build_rub_series(
    published: list[dict[str, Any]],
    date_from: date,
    date_to: date,
) -> dict[date, Decimal]:
    """Fill-forward и backfill с начала диапазона.

    До первой даты публикации ЦБ в диапазоне — курс первой публикации
    (чтобы backfill с FX_RATES_START_DATE был полным).
    """
    by_date = {row["date"]: row["rub_per_unit"] for row in published}
    if not by_date:
        return {}

    first_pub = min(by_date.keys())
    last: Decimal | None = by_date[first_pub] if date_from <= first_pub else None

    series: dict[date, Decimal] = {}
    for day in iter_calendar_days(date_from, date_to):
        if day in by_date:
            last = by_date[day]
        if last is not None:
            series[day] = last
    return series


def build_exchange_rate_rows(
    usd_published: list[dict[str, Any]],
    eur_published: list[dict[str, Any]],
    date_from: date,
    date_to: date,
) -> list[dict[str, Any]]:
    """Строки для upsert: USD/RUB и EUR/USD с fill-forward."""
    usd_series = build_rub_series(usd_published, date_from, date_to)
    eur_series = build_rub_series(eur_published, date_from, date_to)
    rows: list[dict[str, Any]] = []

    for day in iter_calendar_days(date_from, date_to):
        rub_usd = usd_series.get(day)
        if rub_usd is not None:
            rows.append(
                {
                    "date": day,
                    "currency_label": LABEL_USD_RUB,
                    "value": rub_usd,
                }
            )
        rub_eur = eur_series.get(day)
        if rub_usd is not None and rub_eur is not None and rub_usd > 0:
            eur_usd = rub_eur / rub_usd
            rows.append(
                {
                    "date": day,
                    "currency_label": LABEL_EUR_USD,
                    "value": eur_usd,
                }
            )
    return rows


class CbrRatesConnector(BaseConnector):
    """ETL: курсы USD/RUB и EUR/USD из API ЦБ РФ."""

    def __init__(self, settings: Any | None = None) -> None:
        if settings is None:
            from ssp_cbr.settings import get_settings

            settings = get_settings()
        super().__init__(settings)
        self._client = CbrClient(base_url=self.settings.CBR_API_BASE_URL)

    async def _resolve_sync_range(self, db: AsyncSession) -> tuple[date, date]:
        """Диапазон загрузки: backfill с FX_RATES_START_DATE или инкремент."""
        result = await db.execute(select(func.max(ExchangeRate.date)))
        last_date: date | None = result.scalar_one_or_none()
        date_to = date.today()
        start: date = self.settings.FX_RATES_START_DATE
        if last_date is None:
            return start, date_to
        return last_date + timedelta(days=1), date_to

    async def fetch(self) -> list[Any]:
        """Запрашивает динамику USD и EUR за вычисленный диапазон."""
        from ssp_connector_core.db import async_session_factory

        async with async_session_factory() as db:
            date_from, date_to = await self._resolve_sync_range(db)

        if date_from > date_to:
            logger.info("CBR: новых дат для загрузки нет (с %s по %s)", date_from, date_to)
            return []

        logger.info("CBR: загрузка курсов %s — %s", date_from.isoformat(), date_to.isoformat())
        usd = await self._client.fetch_dynamic(CBR_VAL_USD, date_from, date_to)
        eur = await self._client.fetch_dynamic(CBR_VAL_EUR, date_from, date_to)
        return [
            {
                "date_from": date_from,
                "date_to": date_to,
                "usd": usd,
                "eur": eur,
            }
        ]

    def parse(self, raw_data: list[Any]) -> list[dict[str, Any]]:
        """Преобразует сырые ряды ЦБ в строки exchange_rates."""
        if not raw_data:
            return []
        blob = raw_data[0]
        if not isinstance(blob, dict):
            return []
        date_from = blob.get("date_from")
        date_to = blob.get("date_to")
        if not isinstance(date_from, date) or not isinstance(date_to, date):
            return []
        usd = blob.get("usd") or []
        eur = blob.get("eur") or []
        if not isinstance(usd, list) or not isinstance(eur, list):
            return []
        return build_exchange_rate_rows(usd, eur, date_from, date_to)

    async def load(self, db: AsyncSession, records: list[Any]) -> int:
        """Upsert в exchange_rates; пишет sync_log."""
        log = await begin_sync_log(db, SOURCE)

        if not records:
            await finish_sync_log(
                db,
                log,
                status="success",
                records_synced=0,
                message="Завершено успешно: 0 записей",
            )
            await db.commit()
            return 0

        now = datetime.now(UTC)
        rows: list[dict[str, Any]] = []
        for r in records:
            if not isinstance(r, dict):
                continue
            rows.append(
                {
                    "date": r["date"],
                    "currency_label": r["currency_label"],
                    "value": r["value"],
                    "created_at": now,
                }
            )

        if not rows:
            await finish_sync_log(
                db,
                log,
                status="success",
                records_synced=0,
                message="Завершено успешно: 0 записей",
            )
            await db.commit()
            return 0

        try:
            for i in range(0, len(rows), _UPSERT_BATCH):
                chunk = rows[i : i + _UPSERT_BATCH]
                stmt = insert(ExchangeRate).values(chunk)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["date", "currency_label"],
                    set_={"value": stmt.excluded.value},
                )
                await db.execute(stmt)

            await finish_sync_log(
                db,
                log,
                status="success",
                records_synced=len(rows),
                message=f"Завершено успешно: {len(rows)} записей",
            )
            log.finished_at = datetime.now(UTC)
            await db.commit()
            return len(rows)
        except Exception as exc:
            await finish_sync_log(
                db,
                log,
                status="error",
                records_synced=0,
                message=f"Ошибка: {exc}",
                error_message=str(exc)[:2000],
            )
            log.finished_at = datetime.now(UTC)
            await db.commit()
            raise
