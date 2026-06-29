"""Маппинг снимка Finolog API → поля ORM (без SQLAlchemy)."""

from __future__ import annotations

import hashlib
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from ssp_finolog.utils.order_category import (
    resolve_order_category_name,
    warn_unclassified_paush,
)

SOURCE = "finolog"


def _first_present(row: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in row and row[key] is not None:
            return row[key]
    return None


def parse_finolog_date(raw: Any) -> date | None:
    """Парсит дату из ISO datetime или YYYY-MM-DD."""
    if raw is None:
        return None
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    s = str(raw).strip()
    if not s:
        return None
    if "T" in s:
        s = s.split("T", 1)[0]
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        try:
            return date.fromisoformat(s[:10])
        except ValueError:
            return None
    parts = s.replace("/", ".").split(".")
    if len(parts) == 3:
        try:
            d, m, y = (int(parts[0]), int(parts[1]), int(parts[2]))
            if y < 100:
                y += 2000
            return date(y, m, d)
        except ValueError:
            return None
    return None


def map_category_activities(category: dict[str, Any]) -> str | None:
    """Finolog category activities → operating | investing | financing."""
    raw = _first_present(category, "activities", "activity", "activity_type")
    if raw is None:
        return None
    value = str(raw).strip().lower()
    if value in ("operating", "операционная", "операционный"):
        return "operating"
    if value in ("investing", "инвестиционная", "инвестиционный"):
        return "investing"
    if value in ("financing", "финансовая", "финансовый"):
        return "financing"
    return value or None


def report_type_for_activities(activities: str | None) -> str:
    """operating → both (ОДДС и ОПИУ), иначе только ОДДС."""
    if activities == "operating":
        return "both"
    return "oddc"


def map_category_direction(category_type: Any) -> str:
    """Finolog type in/out → income/expense."""
    t = str(category_type or "").strip().lower()
    if t in ("in", "income", "приход", "поступление"):
        return "income"
    return "expense"


def build_currency_code_map(currencies: list[dict[str, Any]]) -> dict[int, str]:
    """currency_id → ISO-код (или name)."""
    out: dict[int, str] = {}
    for row in currencies:
        cid = row.get("id")
        if cid is None:
            continue
        code = _first_present(row, "code", "currency_code", "name", "short_name")
        if code is not None and str(code).strip():
            out[int(cid)] = str(code).strip()[:3].upper()
    return out


def map_article_from_category(category: dict[str, Any]) -> dict[str, Any] | None:
    """Категория Finolog → поля Article."""
    cid = category.get("id")
    if cid is None:
        return None
    name = _first_present(category, "name", "title")
    if not name or not str(name).strip():
        return None
    finolog_parent = category.get("parent_id")
    activities = map_category_activities(category)
    return {
        "external_id": str(cid),
        "source": SOURCE,
        "name": str(name).strip(),
        "code": f"finolog:{cid}",
        "report_type": report_type_for_activities(activities),
        "activities": activities,
        "direction": map_category_direction(
            _first_present(category, "type", "direction", "flow_type")
        ),
        "sort_order": int(category.get("sort") or category.get("sort_order") or 0),
        "finolog_parent_id": (
            str(finolog_parent) if finolog_parent is not None else None
        ),
        "raw_json": category,
    }


def _parse_amount(raw: Any) -> Decimal | None:
    if raw is None:
        return None
    if isinstance(raw, Decimal):
        return abs(raw)
    s = str(raw).strip().replace("\u00a0", "").replace(" ", "").replace(",", ".")
    if not s or s in ("-", "—"):
        return None
    try:
        return abs(Decimal(s))
    except InvalidOperation:
        return None


def finolog_pnl_net_amount(
    amount: Decimal,
    raw_json: dict[str, Any] | None,
) -> Decimal:
    """Сумма для ОПИУ Finolog: base_value − base_vat (как в отчёте «О прибылях и убытках»)."""
    raw = raw_json or {}
    vat = _parse_amount(_first_present(raw, "base_vat")) or Decimal("0")
    return Decimal(str(amount)) - vat


def _shipment_documents(order: dict[str, Any]) -> list[dict[str, Any]]:
    """Документы отгрузки из заказа Finolog (kind=shipment)."""
    documents = order.get("documents")
    if not isinstance(documents, list):
        return []
    return [
        doc
        for doc in documents
        if isinstance(doc, dict) and str(doc.get("kind") or "").lower() == "shipment"
    ]


def _order_shipment_date(order: dict[str, Any]) -> date | None:
    """Дата отгрузки для ОПИУ «по отгрузкам» — как вкладка «ПО ОТГРУЗКАМ» в Finolog."""
    shipped_at = parse_finolog_date(_first_present(order, "shipped_at"))
    if shipped_at is not None:
        return shipped_at

    shipment_dates: list[date] = []
    for doc in _shipment_documents(order):
        doc_date = parse_finolog_date(doc.get("date"))
        if doc_date is not None:
            shipment_dates.append(doc_date)
    if shipment_dates:
        return max(shipment_dates)

    return parse_finolog_date(_first_present(order, "shipment_date", "report_date"))


def _order_shipment_usd(order: dict[str, Any]) -> Decimal | None:
    """Сумма отгрузки в USD: документ shipment → верхний уровень → package заказа."""
    for doc in _shipment_documents(order):
        package = doc.get("package")
        if isinstance(package, dict):
            shipment = _parse_amount(
                _first_present(
                    package,
                    "base_total_price",
                    "base_total",
                    "total_price",
                )
            )
            if shipment is not None and shipment != 0:
                return shipment

    shipment = _parse_amount(
        _first_present(
            order,
            "shipment",
            "shipment_usd",
            "base_value",
            "value",
            "sum",
            "amount",
            "total",
            "cost",
        )
    )
    if shipment is not None and shipment != 0:
        return shipment

    package = order.get("package")
    if isinstance(package, dict):
        shipment = _parse_amount(
            _first_present(
                package,
                "base_total_price",
                "base_total",
                "total_price",
            )
        )
        if shipment is not None and shipment != 0:
            return shipment

    return None


def _contractor_name(tx: dict[str, Any]) -> str | None:
    contractor = tx.get("contractor")
    if isinstance(contractor, dict):
        name = _first_present(contractor, "name", "title", "short_name")
        if name:
            return str(name).strip()[:256]
    name = _first_present(tx, "contractor_name", "contractor_title")
    if name:
        return str(name).strip()[:256]
    return None


def _has_order_link(tx: dict[str, Any]) -> bool:
    """Есть привязка к заказу (для «прочей выручки» — без заказа)."""
    for key in ("order_ids", "order_id", "orders"):
        val = tx.get(key)
        if val is None:
            continue
        if isinstance(val, list):
            if len(val) > 0:
                return True
        elif isinstance(val, (int, str)) and str(val).strip():
            return True
    return False


def map_transaction_from_row(
    tx: dict[str, Any],
    *,
    category_direction_by_id: dict[str, str],
    category_activities_by_id: dict[str, str | None],
    currency_code_by_id: dict[int, str],
) -> dict[str, Any] | None:
    """Операция Finolog → поля Transaction (article_id подставляется при load)."""
    tid = tx.get("id")
    if tid is None:
        return None

    tx_date = parse_finolog_date(
        _first_present(tx, "date", "report_date", "payment_date", "created_at")
    )
    if tx_date is None:
        return None

    # ОДДС/PBI: суммы в базовой валюте (USD), не в валюте счёта (value).
    amount = _parse_amount(
        _first_present(tx, "base_value", "value", "sum", "amount", "total")
    )
    if amount is None or amount == 0:
        return None

    category_id = _first_present(tx, "category_id", "category", "article_id")
    if isinstance(category_id, dict):
        category_id = category_id.get("id")
    cat_key = str(category_id) if category_id is not None else None

    direction = map_category_direction(_first_present(tx, "type", "direction"))
    if cat_key and cat_key in category_direction_by_id:
        direction = category_direction_by_id[cat_key]

    currency_id = tx.get("currency_id")
    currency = "USD"
    if currency_id is not None:
        try:
            currency = currency_code_by_id.get(int(currency_id), currency)
        except (TypeError, ValueError):
            pass
    currency_raw = _first_present(tx, "currency", "currency_code")
    if currency_raw and isinstance(currency_raw, str) and len(currency_raw.strip()) <= 3:
        currency = currency_raw.strip().upper()

    comment_raw = _first_present(tx, "description", "comment", "note", "title")
    comment = str(comment_raw).strip()[:512] if comment_raw else None

    activities = category_activities_by_id.get(cat_key) if cat_key else None
    report_type = report_type_for_activities(activities)

    return {
        "external_id": str(tid),
        "source": SOURCE,
        "date": tx_date,
        "amount": amount,
        "currency": currency,
        "finolog_category_id": cat_key,
        "direction": direction,
        "report_type": report_type,
        "entity_id": "default",
        "comment": comment,
        "contractor": _contractor_name(tx),
        "has_order_link": _has_order_link(tx),
        "raw_json": tx,
    }


def _parse_decimal(raw: Any) -> Decimal | None:
    if raw is None:
        return None
    try:
        return Decimal(str(raw).replace(" ", "").replace(",", "."))
    except (InvalidOperation, ValueError):
        return None


def _account_balance_from_summary(row: dict[str, Any]) -> tuple[Decimal, Decimal | None]:
    """Баланс из summary[] Finolog: native + base_balance (USD), если есть."""
    summary = row.get("summary")
    if not isinstance(summary, list) or not summary:
        flat = _parse_decimal(
            _first_present(row, "balance", "current_balance", "amount", "sum")
        )
        return flat if flat is not None else Decimal("0"), None

    entry = summary[-1] if isinstance(summary[-1], dict) else {}
    native = _parse_decimal(entry.get("balance"))
    base_usd = _parse_decimal(entry.get("base_balance"))
    if native is None:
        native = base_usd if base_usd is not None else Decimal("0")
    return native, base_usd


def map_account_from_row(
    row: dict[str, Any],
    *,
    currency_code_by_id: dict[int, str],
) -> dict[str, Any] | None:
    """Счёт Finolog → поля FinologAccount."""
    ext = row.get("id")
    if ext is None:
        return None
    name = _first_present(row, "name", "title")
    if not name or not str(name).strip():
        return None
    balance_native, balance_usd = _account_balance_from_summary(row)
    currency_id = row.get("currency_id")
    currency = "USD"
    if currency_id is not None:
        currency = currency_code_by_id.get(int(currency_id), "USD")
    closed_raw = _first_present(row, "is_closed", "is_archive", "archived", "is_archived")
    is_archived = bool(closed_raw) if closed_raw is not None else False
    return {
        "external_id": str(ext),
        "name": str(name).strip(),
        "currency": currency[:3].upper(),
        "balance_native": balance_native,
        "balance_usd": balance_usd,
        "is_archived": is_archived,
        "raw_json": row,
    }


def map_order_from_row(
    order: dict[str, Any],
    *,
    category_names_by_id: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """Заказ Finolog → поля Order."""
    oid = order.get("id")
    if oid is None:
        return None

    order_date = _order_shipment_date(order)
    if order_date is None:
        return None

    shipment = _order_shipment_usd(order)
    if shipment is None:
        return None

    currency_raw = _first_present(order, "currency", "currency_code")
    currency = "USD"
    if currency_raw and isinstance(currency_raw, str) and len(currency_raw.strip()) <= 3:
        currency = currency_raw.strip().upper()

    category_name, finolog_category_id = resolve_order_category_name(
        order, category_names_by_id
    )
    if category_name is None:
        warn_unclassified_paush(str(oid), order)

    return {
        "external_id": str(oid),
        "source": SOURCE,
        "order_date": order_date,
        "shipment_usd": shipment,
        "currency": currency,
        "entity_id": "default",
        "category_name": category_name,
        "finolog_category_id": finolog_category_id,
        "raw_json": order,
    }


def parse_snapshot(snapshot: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Преобразует снимок FinologClient.fetch_snapshot в записи для load."""
    categories = snapshot.get("categories") or []
    transactions = snapshot.get("transactions") or []
    orders = snapshot.get("orders") or []
    currencies = snapshot.get("currencies") or []
    accounts_raw = snapshot.get("accounts") or []

    currency_code_by_id = build_currency_code_map(currencies)

    accounts_by_ext: dict[str, dict[str, Any]] = {}
    for acc in accounts_raw:
        if not isinstance(acc, dict):
            continue
        mapped = map_account_from_row(acc, currency_code_by_id=currency_code_by_id)
        if mapped is not None:
            accounts_by_ext[mapped["external_id"]] = mapped

    articles_by_ext: dict[str, dict[str, Any]] = {}
    category_direction_by_id: dict[str, str] = {}
    category_activities_by_id: dict[str, str | None] = {}
    category_names_by_id: dict[str, str] = {}
    for cat in categories:
        if not isinstance(cat, dict):
            continue
        mapped = map_article_from_category(cat)
        if mapped is None:
            continue
        articles_by_ext[mapped["external_id"]] = mapped
        category_direction_by_id[mapped["external_id"]] = mapped["direction"]
        category_activities_by_id[mapped["external_id"]] = mapped.get("activities")
        category_names_by_id[mapped["external_id"]] = mapped["name"]

    tx_by_ext: dict[str, dict[str, Any]] = {}
    for tx in transactions:
        if not isinstance(tx, dict):
            continue
        mapped = map_transaction_from_row(
            tx,
            category_direction_by_id=category_direction_by_id,
            category_activities_by_id=category_activities_by_id,
            currency_code_by_id=currency_code_by_id,
        )
        if mapped is not None:
            tx_by_ext[mapped["external_id"]] = mapped

    orders_by_ext: dict[str, dict[str, Any]] = {}
    for order in orders:
        if not isinstance(order, dict):
            continue
        mapped = map_order_from_row(order, category_names_by_id=category_names_by_id)
        if mapped is not None:
            orders_by_ext[mapped["external_id"]] = mapped

    return {
        "articles": list(articles_by_ext.values()),
        "transactions": list(tx_by_ext.values()),
        "orders": list(orders_by_ext.values()),
        "accounts": list(accounts_by_ext.values()),
    }


def royalty_external_key(record: dict[str, Any]) -> str:
    """Стабильный ключ строки роялти для upsert."""
    parts = [
        str(record.get("year") or ""),
        str(record.get("month_name") or ""),
        str(record.get("partner") or ""),
        str(record.get("sequence_number") or ""),
        str(record.get("invoice_number") or ""),
        str(record.get("operation_date") or ""),
    ]
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def subscriptions_external_key(record: dict[str, Any]) -> str:
    """Стабильный ключ строки подписок РФ для upsert."""
    parts = [
        str(record.get("year") or ""),
        str(record.get("month_name") or ""),
        str(record.get("partner") or ""),
        str(record.get("city") or ""),
        str(record.get("deadline_raw") or ""),
    ]
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def json_safe_row(record: dict[str, Any]) -> dict[str, Any]:
    """Копия записи для JSON-колонки (date/Decimal → str)."""
    out: dict[str, Any] = {}
    for key, val in record.items():
        if isinstance(val, date):
            out[key] = val.isoformat()
        elif isinstance(val, Decimal):
            out[key] = str(val)
        else:
            out[key] = val
    return out


def correction_external_key(record: dict[str, Any]) -> str:
    """Стабильный ключ корректировки для upsert."""
    parts = [
        str(record.get("period_date") or ""),
        str(record.get("article_code") or ""),
        str(record.get("amount") or ""),
        str(record.get("comment") or ""),
    ]
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
