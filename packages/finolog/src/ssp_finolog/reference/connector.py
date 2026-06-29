"""ETL-коннектор Finolog (снимок справочников + операций)."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ssp_connector_core.base import BaseConnector
from ssp_finolog.client import FinologClient
from ssp_finolog.mapper import SOURCE, parse_snapshot
from ssp_finolog.reference.models import Article
from ssp_finolog.reference.models import FinologAccount
from ssp_finolog.reference.models import Order
from ssp_finolog.reference.models import Transaction
from ssp_finolog.reference.fx_rates import (
    normalize_sheet_currency,
    preload_fx_rates,
    sheet_amount_to_usd_cached,
)
from ssp_connector_core.sync_lifecycle import begin_sync_log, finish_sync_log
from ssp_finolog.utils.order_category import is_paush_order_item

logger = logging.getLogger(__name__)

_UPSERT_BATCH = 500


class FinologConnector(BaseConnector):
    """ETL-коннектор Finolog: fetch → parse → load в articles и transactions."""

    def __init__(self, settings: Any | None = None) -> None:
        if settings is None:
            from ssp_finolog.settings import get_settings

            settings = get_settings()
        super().__init__(settings)
        self._client = FinologClient(
            api_url=self.settings.FINOLOG_API_URL,
            api_token=self.settings.FINOLOG_API_TOKEN,
            biz_id=self.settings.FINOLOG_BIZ_ID,
        )

    async def fetch(self) -> list[Any]:
        """Возвращает ``[snapshot_dict]`` для совместимости с ``parse``."""
        if not self.settings.FINOLOG_API_TOKEN:
            logger.warning("FINOLOG_API_TOKEN не задан. Пропускаем.")
            return []
        if not self.settings.FINOLOG_BIZ_ID:
            logger.warning("FINOLOG_BIZ_ID не задан. Пропускаем.")
            return []
        try:
            snapshot = await self._client.fetch_snapshot()
            return [snapshot]
        except Exception:
            logger.exception("Ошибка запроса к Finolog API")
            raise

    def parse(self, raw_data: list[Any]) -> list[Any]:
        """Преобразует снимок в структуру для load."""
        if not raw_data:
            return []
        snapshot = raw_data[0]
        if not isinstance(snapshot, dict):
            return []
        parsed = parse_snapshot(snapshot)
        if (
            not parsed["articles"]
            and not parsed["transactions"]
            and not parsed.get("orders")
            and not parsed.get("accounts")
        ):
            return []
        return [parsed]

    async def load(self, db: AsyncSession, records: list[Any]) -> int:
        """Upsert статей и транзакций; пишет sync_log."""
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

        payload = records[0]
        articles_data: list[dict[str, Any]] = payload.get("articles") or []
        transactions_data: list[dict[str, Any]] = payload.get("transactions") or []
        orders_data: list[dict[str, Any]] = payload.get("orders") or []
        accounts_data: list[dict[str, Any]] = payload.get("accounts") or []

        count = 0
        try:
            article_id_by_external = await self._upsert_articles(db, articles_data)
            await self._link_article_parents(db, articles_data, article_id_by_external)
            tx_count = await self._upsert_transactions(
                db, transactions_data, article_id_by_external
            )
            orders_count = await self._upsert_orders(db, orders_data)
            accounts_count = await self._upsert_accounts(db, accounts_data)
            self._log_paush_classification(orders_data)
            count = tx_count + orders_count + accounts_count
            log.status = "success"
            log.records_synced = count
            logger.info(
                "Finolog: статей %d, транзакций %d, заказов %d, счетов %d",
                len(articles_data),
                tx_count,
                orders_count,
                accounts_count,
            )
            await finish_sync_log(
                db,
                log,
                status="success",
                records_synced=count,
                message=f"Завершено успешно: {count} записей",
            )
        except Exception as e:
            log.status = "error"
            log.error_message = str(e)
            await finish_sync_log(
                db,
                log,
                status="error",
                records_synced=count,
                message=f"Ошибка: {e}",
                error_message=str(e)[:2000],
            )
            raise
        finally:
            log.finished_at = datetime.now(UTC)
            await db.commit()

        return count

    async def _upsert_articles(
        self,
        db: AsyncSession,
        articles_data: list[dict[str, Any]],
    ) -> dict[str, int]:
        """Upsert статей; возвращает external_id → local id."""
        if not articles_data:
            return {}

        by_ext: dict[str, dict[str, Any]] = {}
        for a in articles_data:
            by_ext[a["external_id"]] = {
                "name": a["name"],
                "code": a["code"],
                "report_type": a["report_type"],
                "activities": a.get("activities"),
                "direction": a["direction"],
                "sort_order": a.get("sort_order", 0),
                "external_id": a["external_id"],
                "source": a["source"],
            }
        rows = list(by_ext.values())

        for i in range(0, len(rows), _UPSERT_BATCH):
            chunk = rows[i : i + _UPSERT_BATCH]
            stmt = insert(Article).values(chunk)
            stmt = stmt.on_conflict_do_update(
                index_elements=["source", "external_id"],
                index_where=text("external_id IS NOT NULL"),
                set_={
                    "name": stmt.excluded.name,
                    "direction": stmt.excluded.direction,
                    "report_type": stmt.excluded.report_type,
                    "activities": stmt.excluded.activities,
                    "sort_order": stmt.excluded.sort_order,
                },
            )
            await db.execute(stmt)

        ext_ids = [a["external_id"] for a in articles_data]
        result = await db.execute(
            select(Article.id, Article.external_id).where(
                Article.source == SOURCE,
                Article.external_id.in_(ext_ids),
            )
        )
        return {row.external_id: row.id for row in result if row.external_id}

    async def _link_article_parents(
        self,
        db: AsyncSession,
        articles_data: list[dict[str, Any]],
        article_id_by_external: dict[str, int],
    ) -> None:
        """Второй проход: parent_id по finolog parent."""
        for a in articles_data:
            parent_ext = a.get("finolog_parent_id")
            if not parent_ext:
                continue
            child_id = article_id_by_external.get(a["external_id"])
            parent_id = article_id_by_external.get(parent_ext)
            if child_id is None or parent_id is None:
                continue
            await db.execute(
                update(Article)
                .where(Article.id == child_id)
                .values(parent_id=parent_id)
            )

    async def _upsert_transactions(
        self,
        db: AsyncSession,
        transactions_data: list[dict[str, Any]],
        article_id_by_external: dict[str, int],
    ) -> int:
        if not transactions_data:
            return 0

        unique_tx: dict[str, dict[str, Any]] = {}
        for t in transactions_data:
            unique_tx[t["external_id"]] = t
        transactions_data = list(unique_tx.values())

        now = datetime.now(UTC)
        rows_by_ext: dict[str, dict[str, Any]] = {}
        for t in transactions_data:
            cat_ext = t.get("finolog_category_id")
            article_id = (
                article_id_by_external.get(cat_ext) if cat_ext else None
            )
            ext = t["external_id"]
            rows_by_ext[ext] = {
                "date": t["date"],
                "amount": t["amount"],
                "currency": t["currency"],
                "article_id": article_id,
                "direction": t["direction"],
                "report_type": t["report_type"],
                "entity_id": t["entity_id"],
                "source": t["source"],
                "external_id": ext,
                "comment": t.get("comment"),
                "contractor": t.get("contractor"),
                "raw_json": t.get("raw_json"),
                "created_at": now,
            }
        rows = list(rows_by_ext.values())

        for i in range(0, len(rows), _UPSERT_BATCH):
            chunk = rows[i : i + _UPSERT_BATCH]
            stmt = insert(Transaction).values(chunk)
            stmt = stmt.on_conflict_do_update(
                index_elements=["source", "external_id"],
                index_where=text("external_id IS NOT NULL"),
                set_={
                    "date": stmt.excluded.date,
                    "amount": stmt.excluded.amount,
                    "currency": stmt.excluded.currency,
                    "article_id": stmt.excluded.article_id,
                    "direction": stmt.excluded.direction,
                    "report_type": stmt.excluded.report_type,
                    "comment": stmt.excluded.comment,
                    "contractor": stmt.excluded.contractor,
                    "raw_json": stmt.excluded.raw_json,
                },
            )
            await db.execute(stmt)
        return len(rows)

    @staticmethod
    def _log_paush_classification(orders_data: list[dict[str, Any]]) -> None:
        paush = [
            o
            for o in orders_data
            if is_paush_order_item(o.get("raw_json") or {})
        ]
        if not paush:
            return
        classified = sum(1 for o in paush if o.get("category_name"))
        total = len(paush)
        pct = (classified / total * 100) if total else 0.0
        logger.info(
            "Finolog orders paush: classified %d/%d (%.1f%%)",
            classified,
            total,
            pct,
        )

    async def _upsert_accounts(
        self,
        db: AsyncSession,
        accounts_data: list[dict[str, Any]],
    ) -> int:
        if not accounts_data:
            return 0

        unique: dict[str, dict[str, Any]] = {}
        for a in accounts_data:
            unique[a["external_id"]] = a
        accounts_data = list(unique.values())

        on_date = date.today()
        fx_cache = await preload_fx_rates(db, on_date, on_date)
        now = datetime.now(UTC)
        rows: list[dict[str, Any]] = []
        for a in accounts_data:
            native = Decimal(str(a["balance_native"]))
            preset_usd = a.get("balance_usd")
            if preset_usd is not None:
                balance_usd = Decimal(str(preset_usd))
            else:
                sheet_cur = normalize_sheet_currency(a.get("currency"))
                balance_usd = sheet_amount_to_usd_cached(
                    fx_cache, native, sheet_cur, on_date
                )
            rows.append(
                {
                    "external_id": a["external_id"],
                    "name": a["name"],
                    "currency": a.get("currency", "USD")[:3],
                    "balance_native": native,
                    "balance_usd": balance_usd,
                    "is_archived": a.get("is_archived", False),
                    "raw_json": a.get("raw_json"),
                    "synced_at": now,
                }
            )

        for i in range(0, len(rows), _UPSERT_BATCH):
            chunk = rows[i : i + _UPSERT_BATCH]
            stmt = insert(FinologAccount).values(chunk)
            stmt = stmt.on_conflict_do_update(
                index_elements=["external_id"],
                set_={
                    "name": stmt.excluded.name,
                    "currency": stmt.excluded.currency,
                    "balance_native": stmt.excluded.balance_native,
                    "balance_usd": stmt.excluded.balance_usd,
                    "is_archived": stmt.excluded.is_archived,
                    "raw_json": stmt.excluded.raw_json,
                    "synced_at": stmt.excluded.synced_at,
                },
            )
            await db.execute(stmt)
        return len(rows)

    async def _upsert_orders(
        self,
        db: AsyncSession,
        orders_data: list[dict[str, Any]],
    ) -> int:
        if not orders_data:
            return 0

        unique: dict[str, dict[str, Any]] = {}
        for o in orders_data:
            unique[o["external_id"]] = o
        orders_data = list(unique.values())

        now = datetime.now(UTC)
        rows: list[dict[str, Any]] = []
        for o in orders_data:
            rows.append(
                {
                    "source": o["source"],
                    "external_id": o["external_id"],
                    "order_date": o["order_date"],
                    "shipment_usd": o["shipment_usd"],
                    "currency": o.get("currency", "USD"),
                    "entity_id": o.get("entity_id", "default"),
                    "category_name": o.get("category_name"),
                    "finolog_category_id": o.get("finolog_category_id"),
                    "raw_json": o.get("raw_json"),
                    "created_at": now,
                }
            )

        for i in range(0, len(rows), _UPSERT_BATCH):
            chunk = rows[i : i + _UPSERT_BATCH]
            stmt = insert(Order).values(chunk)
            stmt = stmt.on_conflict_do_update(
                index_elements=["source", "external_id"],
                set_={
                    "order_date": stmt.excluded.order_date,
                    "shipment_usd": stmt.excluded.shipment_usd,
                    "currency": stmt.excluded.currency,
                    "category_name": stmt.excluded.category_name,
                    "finolog_category_id": stmt.excluded.finolog_category_id,
                    "raw_json": stmt.excluded.raw_json,
                },
            )
            await db.execute(stmt)
        return len(rows)
