"""Юнит-тесты CbrRatesConnector (parse, fill-forward, load)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from ssp_cbr.reference.connector import (
    CbrRatesConnector,
    build_exchange_rate_rows,
    build_rub_series,
)
from ssp_cbr.client import LABEL_EUR_USD, LABEL_USD_RUB
from ssp_cbr.reference.models import ExchangeRate


def test_build_rub_series_backfill_before_first_publish():
    published = [{"date": date(2025, 1, 10), "rub_per_unit": Decimal("90")}]
    series = build_rub_series(published, date(2025, 1, 1), date(2025, 1, 12))
    assert series[date(2025, 1, 1)] == Decimal("90")
    assert series[date(2025, 1, 9)] == Decimal("90")
    assert series[date(2025, 1, 10)] == Decimal("90")


def test_build_rub_series_fill_forward():
    published = [
        {"date": date(2025, 1, 3), "rub_per_unit": Decimal("100")},
        {"date": date(2025, 1, 6), "rub_per_unit": Decimal("101")},
    ]
    series = build_rub_series(published, date(2025, 1, 3), date(2025, 1, 7))
    assert series[date(2025, 1, 3)] == Decimal("100")
    assert series[date(2025, 1, 4)] == Decimal("100")
    assert series[date(2025, 1, 5)] == Decimal("100")
    assert series[date(2025, 1, 6)] == Decimal("101")
    assert series[date(2025, 1, 7)] == Decimal("101")


def test_build_exchange_rate_rows_eur_usd():
    usd = [{"date": date(2025, 1, 10), "rub_per_unit": Decimal("100")}]
    eur = [{"date": date(2025, 1, 10), "rub_per_unit": Decimal("110")}]
    rows = build_exchange_rate_rows(usd, eur, date(2025, 1, 10), date(2025, 1, 10))
    labels = {r["currency_label"]: r["value"] for r in rows}
    assert labels[LABEL_USD_RUB] == Decimal("100")
    assert labels[LABEL_EUR_USD] == Decimal("1.1")


def test_cbr_parse():
    connector = CbrRatesConnector()
    raw = [
        {
            "date_from": date(2025, 1, 10),
            "date_to": date(2025, 1, 10),
            "usd": [{"date": date(2025, 1, 10), "rub_per_unit": Decimal("90")}],
            "eur": [{"date": date(2025, 1, 10), "rub_per_unit": Decimal("99")}],
        }
    ]
    records = connector.parse(raw)
    assert len(records) == 2
    assert all(r["date"] == date(2025, 1, 10) for r in records)


@pytest.mark.asyncio
async def test_cbr_load_upsert(db_session):
    connector = CbrRatesConnector()
    records = connector.parse(
        [
            {
                "date_from": date(2025, 1, 1),
                "date_to": date(2025, 1, 1),
                "usd": [{"date": date(2025, 1, 1), "rub_per_unit": Decimal("90")}],
                "eur": [{"date": date(2025, 1, 1), "rub_per_unit": Decimal("99")}],
            }
        ]
    )
    count = await connector.load(db_session, records)
    assert count == 2

    total = await db_session.scalar(select(func.count()).select_from(ExchangeRate))
    assert total == 2

    count2 = await connector.load(db_session, records)
    assert count2 == 2
    total2 = await db_session.scalar(select(func.count()).select_from(ExchangeRate))
    assert total2 == 2
