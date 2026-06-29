"""Юнит-тесты маппинга Finolog → ORM-поля."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ssp_finolog.mapper import (
    map_account_from_row,
    finolog_pnl_net_amount,
    map_article_from_category,
    map_category_direction,
    map_order_from_row,
    map_transaction_from_row,
    parse_snapshot,
    report_type_for_activities,
)
from ssp_finolog.utils.order_category import PAUSH_MIR_CATEGORY, PAUSH_RF_CATEGORY


def test_map_category_direction():
    assert map_category_direction("in") == "income"
    assert map_category_direction("out") == "expense"


def test_finolog_pnl_net_amount_subtracts_base_vat():
    assert finolog_pnl_net_amount(Decimal("100"), {"base_vat": 12.5}) == Decimal("87.5")
    assert finolog_pnl_net_amount(Decimal("50"), None) == Decimal("50")


def test_map_article_from_category():
    cat = {
        "id": 10,
        "name": "Выручка",
        "type": "in",
        "parent_id": 5,
        "activities": "operating",
    }
    out = map_article_from_category(cat)
    assert out is not None
    assert out["external_id"] == "10"
    assert out["code"] == "finolog:10"
    assert out["direction"] == "income"
    assert out["activities"] == "operating"
    assert out["report_type"] == "both"
    assert out["finolog_parent_id"] == "5"


def test_report_type_for_activities():
    assert report_type_for_activities("operating") == "both"
    assert report_type_for_activities("investing") == "oddc"


def test_map_order_from_row():
    order = {
        "id": 42,
        "shipment_date": "2026-05-10",
        "shipment_usd": 1500.25,
    }
    out = map_order_from_row(order)
    assert out is not None
    assert out["external_id"] == "42"
    assert out["order_date"] == date(2026, 5, 10)
    assert out["shipment_usd"] == Decimal("1500.25")


def test_map_order_paush_rf_by_item_id():
    order = {
        "id": 1,
        "date": "2026-05-10",
        "shipped_at": "2026-05-10",
        "package": {
            "base_total_price": 1000,
            "items": [
                {
                    "item_id": 129464,
                    "item_name": "Паушальный взнос",
                }
            ],
        },
    }
    out = map_order_from_row(order)
    assert out is not None
    assert out["category_name"] == PAUSH_RF_CATEGORY


def test_map_order_paush_mir_default():
    order = {
        "id": 2,
        "date": "2026-05-11",
        "shipped_at": "2026-05-11",
        "package": {
            "base_total_price": 2000,
            "items": [
                {
                    "item_id": 129190,
                    "item_name": "Паушальный взнос",
                }
            ],
        },
    }
    out = map_order_from_row(order)
    assert out is not None
    assert out["category_name"] == PAUSH_MIR_CATEGORY


def test_map_order_direct_finolog_category():
    order = {
        "id": 3,
        "date": "2026-05-12",
        "shipped_at": "2026-05-12",
        "shipment_usd": 500,
        "category": {"id": 99, "name": PAUSH_MIR_CATEGORY},
    }
    out = map_order_from_row(order, category_names_by_id={})
    assert out is not None
    assert out["category_name"] == PAUSH_MIR_CATEGORY
    assert out["finolog_category_id"] == "99"


def test_map_order_from_row_package_base_total():
    order = {
        "id": 99,
        "date": "2025-06-15 10:00:00",
        "shipped_at": "2025-06-15 10:00:00",
        "cost": 0,
        "package": {"base_total_price": 33520, "total_price": 33520},
    }
    out = map_order_from_row(order)
    assert out is not None
    assert out["shipment_usd"] == Decimal("33520")
    assert out["order_date"] == date(2025, 6, 15)


def test_map_order_uses_shipped_at_not_order_date():
    """ОПИУ «по отгрузкам»: дата отгрузки, не дата создания заказа."""
    order = {
        "id": 619790,
        "date": "2026-04-09 11:32:06",
        "shipped_at": "2026-04-02 00:00:00",
        "shipment": 27018,
        "documents": [
            {
                "kind": "shipment",
                "number": "529",
                "date": "2026-04-02 00:00:00",
                "package": {"base_total_price": 27018},
            }
        ],
        "package": {"base_total_price": 27018},
    }
    out = map_order_from_row(order)
    assert out is not None
    assert out["order_date"] == date(2026, 4, 2)
    assert out["shipment_usd"] == Decimal("27018")


def test_map_order_skipped_without_shipment_date():
    order = {
        "id": 1,
        "date": "2026-04-09 11:32:06",
        "package": {"base_total_price": 1000},
    }
    assert map_order_from_row(order) is None


def test_map_transaction_from_row():
    snap_categories = {"10": "income"}
    tx = {
        "id": 99,
        "date": "2026-05-15",
        "value": -1500.50,
        "category_id": 10,
        "description": "Оплата",
        "currency_id": 1,
    }
    currencies = {1: "RUB"}
    out = map_transaction_from_row(
        tx,
        category_direction_by_id=snap_categories,
        category_activities_by_id={"10": "operating"},
        currency_code_by_id=currencies,
    )
    assert out is not None
    assert out["external_id"] == "99"
    assert out["date"] == date(2026, 5, 15)
    assert out["amount"] == Decimal("1500.50")
    assert out["direction"] == "income"
    assert out["currency"] == "RUB"
    assert out["finolog_category_id"] == "10"


def test_map_transaction_prefers_base_value_over_value():
    """ОДДС суммирует base_value (USD), а не value (валюта счёта)."""
    snap_categories = {"10": "income"}
    tx = {
        "id": 100,
        "date": "2026-05-01",
        "value": 66402.11,
        "base_value": 907.9,
        "category_id": 10,
        "currency_id": 1,
    }
    out = map_transaction_from_row(
        tx,
        category_direction_by_id=snap_categories,
        category_activities_by_id={"10": "operating"},
        currency_code_by_id={1: "RUB"},
    )
    assert out is not None
    assert out["amount"] == Decimal("907.9")
    assert out["report_type"] == "both"


def test_map_account_from_row():
    row = {
        "id": 42,
        "name": "Р/с RUB",
        "balance": "150000.50",
        "currency_id": 1,
        "is_archive": False,
    }
    out = map_account_from_row(row, currency_code_by_id={1: "RUB"})
    assert out is not None
    assert out["external_id"] == "42"
    assert out["balance_native"] == Decimal("150000.50")
    assert out["currency"] == "RUB"
    assert out["is_archived"] is False


def test_map_account_from_summary():
    row = {
        "id": 107778,
        "name": "Наличка",
        "currency_id": 1,
        "is_closed": False,
        "summary": [
            {
                "balance": 1621366,
                "base_balance": 22903.82,
            }
        ],
    }
    out = map_account_from_row(row, currency_code_by_id={1: "RUB"})
    assert out is not None
    assert out["balance_native"] == Decimal("1621366")
    assert out["balance_usd"] == Decimal("22903.82")


def test_parse_snapshot_fixture():
    snapshot = {
        "currencies": [{"id": 1, "code": "RUB"}],
        "categories": [
            {"id": 1, "name": "Доходы", "type": "in"},
            {"id": 2, "name": "Расходы", "type": "out", "parent_id": None},
        ],
        "transactions": [
            {
                "id": 100,
                "date": "2026-04-01",
                "value": 50000,
                "category_id": 1,
                "currency_id": 1,
            },
            {
                "id": 101,
                "date": "2026-04-02",
                "value": 12000,
                "category_id": 2,
                "currency_id": 1,
            },
        ],
        "accounts": [
            {"id": 5, "name": "Касса", "balance": 1000, "currency_id": 1},
        ],
    }
    parsed = parse_snapshot(snapshot)
    assert len(parsed["accounts"]) == 1
    assert parsed["accounts"][0]["external_id"] == "5"
    assert len(parsed["articles"]) == 2
    assert len(parsed["transactions"]) == 2
    assert parsed["orders"] == []
    assert parsed["transactions"][0]["direction"] == "income"
    assert parsed["transactions"][1]["direction"] == "expense"
