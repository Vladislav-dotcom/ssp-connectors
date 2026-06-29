"""Категория заказа Finolog для ОПИУ (паушалки РФ / зарубеж)."""

from __future__ import annotations

import logging
from typing import Any

from ssp_finolog.utils.segment import is_segment_mir, is_segment_rf, normalize_segment

logger = logging.getLogger(__name__)

PAUSH_RF_CATEGORY = "Паушальный платеж РФ"
PAUSH_MIR_CATEGORY = "Паушальный платеж зарубеж"

PAUSH_TARGET_CATEGORIES = frozenset({PAUSH_RF_CATEGORY, PAUSH_MIR_CATEGORY})

PAUSH_ITEM_MARKERS = ("паушал", "паушальн")

# item_id услуги Finolog «Паушальный взнос» → сегмент (majority по связанным транзакциям в DEV).
PAUSH_RF_ITEM_IDS = frozenset(
    {
        "129464",
        "133793",
        "129475",
        "129466",
        "139872",
        "129478",
        "129468",
        "139391",
        "148253",
        "139226",
        "129479",
        "129467",
        "142461",
        "143149",
        "147989",
        "129473",
        "152129",
        "147699",
        "135273",
        "134855",
        "133442",
        "153419",
        "158480",
        "158479",
        "156242",
        "153982",
        "153026",
        "151001",
        "149141",
        "146776",
        "146647",
        "142998",
        "139096",
        "139049",
        "138838",
        "130915",
        "129531",
        "129474",
    }
)


def _first_present(row: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in row and row[key] is not None:
            return row[key]
    return None


def finolog_category_id_from_raw(raw: dict[str, Any]) -> str | None:
    cid = raw.get("category_id")
    if cid is not None:
        return str(cid)
    cat = raw.get("category")
    if isinstance(cat, dict) and cat.get("id") is not None:
        return str(cat["id"])
    return None


def order_category_from_raw(
    raw_json: dict[str, Any] | None,
    category_names_by_id: dict[str, str] | None = None,
) -> str | None:
    """Имя категории заказа из raw_json Finolog."""
    if not raw_json:
        return None

    cat = raw_json.get("category")
    if isinstance(cat, dict):
        name = cat.get("name") or cat.get("title")
        if name:
            return str(name).strip()

    cats = raw_json.get("categories")
    if isinstance(cats, dict):
        name = cats.get("name") or cats.get("title")
        if name:
            return str(name).strip()

    for key in ("category_name",):
        val = raw_json.get(key)
        if val and str(val).strip():
            return str(val).strip()

    cid = raw_json.get("category_id")
    if cid is not None and category_names_by_id:
        return category_names_by_id.get(str(cid))

    return None


def _normalize_item_name(name: str) -> str:
    return name.strip().lower().replace("ё", "е")


def _item_name_is_paush(name: str) -> bool:
    n = _normalize_item_name(name)
    return any(marker in n for marker in PAUSH_ITEM_MARKERS)


def paush_item_names_from_order(order: dict[str, Any]) -> list[str]:
    names: list[str] = []
    top = _first_present(order, "item_name", "name", "title")
    if top and _item_name_is_paush(str(top)):
        names.append(str(top).strip())

    package = order.get("package")
    if isinstance(package, dict):
        items = package.get("items")
        if isinstance(items, list):
            for it in items:
                if not isinstance(it, dict):
                    continue
                item_obj = it.get("item")
                n = it.get("item_name")
                if n is None and isinstance(item_obj, dict):
                    n = item_obj.get("name")
                if n and _item_name_is_paush(str(n)):
                    names.append(str(n).strip())
    return names


def is_paush_order_item(order: dict[str, Any]) -> bool:
    return len(paush_item_names_from_order(order)) > 0


def paush_item_id_from_order(order: dict[str, Any]) -> str | None:
    package = order.get("package")
    if not isinstance(package, dict):
        return None
    items = package.get("items")
    if not isinstance(items, list):
        return None
    for it in items:
        if not isinstance(it, dict):
            continue
        n = it.get("item_name")
        item_obj = it.get("item")
        if n is None and isinstance(item_obj, dict):
            n = item_obj.get("name")
        if n and _item_name_is_paush(str(n)):
            iid = it.get("item_id")
            if iid is not None:
                return str(iid)
    return None


def _segment_from_attribute_values(values: Any) -> str | None:
    if not isinstance(values, list):
        return None
    for row in values:
        if not isinstance(row, dict):
            continue
        for key in ("value", "name", "title", "label"):
            val = row.get(key)
            if val is not None and str(val).strip():
                return str(val).strip()
        attr = row.get("attribute")
        if isinstance(attr, dict):
            for key in ("name", "title"):
                val = attr.get(key)
                if val is not None and str(val).strip():
                    return str(val).strip()
    return None


def order_rf_signal(order: dict[str, Any]) -> bool:
    """Признак паушалки РФ в JSON заказа (без транзакций)."""
    segment = _first_present(order, "segment", "segment_name")
    if segment and is_segment_rf(str(segment)):
        return True
    if segment and is_segment_mir(str(segment)):
        return False

    project = order.get("project")
    if isinstance(project, dict):
        pname = _first_present(project, "name", "title")
        if pname:
            if is_segment_rf(str(pname)):
                return True
            if is_segment_mir(str(pname)):
                return False

    attr_seg = _segment_from_attribute_values(order.get("attribute_values"))
    if attr_seg:
        if is_segment_rf(attr_seg):
            return True
        if is_segment_mir(attr_seg):
            return False

    package = order.get("package")
    if isinstance(package, dict):
        attr_seg = _segment_from_attribute_values(package.get("attribute_values"))
        if attr_seg:
            if is_segment_rf(attr_seg):
                return True
            if is_segment_mir(attr_seg):
                return False
        items = package.get("items")
        if isinstance(items, list):
            for it in items:
                if not isinstance(it, dict):
                    continue
                attr_seg = _segment_from_attribute_values(it.get("attribute_values"))
                if attr_seg:
                    if is_segment_rf(attr_seg):
                        return True
                    if is_segment_mir(attr_seg):
                        return False

    contractor = order.get("contractor")
    if isinstance(contractor, dict):
        cname = normalize_segment(
            str(_first_present(contractor, "name", "title", "short_name") or "")
        )
        if "россия" in cname or cname == "рф":
            return True

    iid = paush_item_id_from_order(order)
    if iid and iid in PAUSH_RF_ITEM_IDS:
        return True

    return False


def resolve_order_category_name(
    order: dict[str, Any],
    category_names_by_id: dict[str, str] | None = None,
) -> tuple[str | None, str | None]:
    """Нормализованная категория ОПИУ и finolog_category_id."""
    finolog_cid = finolog_category_id_from_raw(order)
    raw_name = order_category_from_raw(order, category_names_by_id)

    if raw_name in PAUSH_TARGET_CATEGORIES:
        return raw_name, finolog_cid

    if raw_name and not is_paush_order_item(order):
        return raw_name, finolog_cid

    if is_paush_order_item(order):
        if order_rf_signal(order):
            return PAUSH_RF_CATEGORY, finolog_cid
        return PAUSH_MIR_CATEGORY, finolog_cid

    if raw_name:
        return raw_name, finolog_cid

    return None, finolog_cid


def warn_unclassified_paush(external_id: str, order: dict[str, Any]) -> None:
    if is_paush_order_item(order):
        logger.warning(
            "Finolog order %s: paush item without category_name",
            external_id,
        )
