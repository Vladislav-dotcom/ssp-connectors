"""Юнит-тесты FinologConnector parse/load (SQLite)."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from ssp_finolog.reference.connector import FinologConnector
from ssp_finolog.reference.models import Article, Order, Transaction
from ssp_finolog.utils.order_category import PAUSH_MIR_CATEGORY


SNAPSHOT = {
    "currencies": [{"id": 1, "code": "USD"}],
    "categories": [
        {"id": 1, "name": "Продажи", "type": "in"},
        {"id": 2, "name": "Аренда", "type": "out"},
    ],
    "transactions": [
        {
            "id": 1001,
            "date": "2026-05-01",
            "value": 100000,
            "category_id": 1,
            "currency_id": 1,
            "description": "Клиент А",
        },
        {
            "id": 1002,
            "date": "2026-05-10",
            "value": 50000,
            "category_id": 2,
            "currency_id": 1,
        },
    ],
    "orders": [
        {
            "id": 5001,
            "date": "2026-05-15",
            "shipped_at": "2026-05-15",
            "package": {
                "base_total_price": 33000,
                "items": [
                    {
                        "item_id": 129190,
                        "item_name": "Паушальный взнос",
                    }
                ],
            },
        },
    ],
}


def test_finolog_parse():
    connector = FinologConnector()
    records = connector.parse([SNAPSHOT])
    assert len(records) == 1
    assert len(records[0]["articles"]) == 2
    assert len(records[0]["transactions"]) == 2
    assert len(records[0]["orders"]) == 1
    assert records[0]["orders"][0]["category_name"] == PAUSH_MIR_CATEGORY


@pytest.mark.asyncio
async def test_finolog_load_upsert(db_session):
    connector = FinologConnector()
    records = connector.parse([SNAPSHOT])
    count = await connector.load(db_session, records)
    assert count == 3

    art_count = await db_session.scalar(select(func.count()).select_from(Article))
    assert art_count == 2

    tx_count = await db_session.scalar(select(func.count()).select_from(Transaction))
    assert tx_count == 2

    order = await db_session.scalar(
        select(Order).where(Order.external_id == "5001")
    )
    assert order is not None
    assert order.category_name == PAUSH_MIR_CATEGORY

    # Повторный load — идемпотентность
    count2 = await connector.load(db_session, records)
    assert count2 == 3
    tx_count2 = await db_session.scalar(select(func.count()).select_from(Transaction))
    assert tx_count2 == 2
