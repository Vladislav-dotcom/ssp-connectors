"""Утилиты иерархии ПЛАН/ФАКТ (источники факта как в ОПИУ)."""

from __future__ import annotations

FACT_SOURCE_STRUCTURE = "structure"
FACT_SOURCE_ORDERS = "orders"
FACT_SOURCE_ROYALTY_RF = "royalty_rf"
FACT_SOURCE_ROYALTY_MIR = "royalty_mir"
FACT_SOURCE_ARTICLE = "article"

VALID_FACT_SOURCES = frozenset(
    {
        FACT_SOURCE_STRUCTURE,
        FACT_SOURCE_ORDERS,
        FACT_SOURCE_ROYALTY_RF,
        FACT_SOURCE_ROYALTY_MIR,
        FACT_SOURCE_ARTICLE,
    }
)

# Имена строк листа → источник факта (синхрон с opiu_metrics)
SPECIAL_LINE_SOURCES: dict[str, str] = {
    "Выручка по заказам": FACT_SOURCE_ORDERS,
    "Роялти РФ": FACT_SOURCE_ROYALTY_RF,
    "Роялти зарубеж": FACT_SOURCE_ROYALTY_MIR,
    "Роялти Зарубеж": FACT_SOURCE_ROYALTY_MIR,
}

_COL_GROUP = "Группа"
_COL_GROUP_SORT = "Группа.Сорт"
_COL_SUBGROUP = "Подгруппа"
_COL_SUBGROUP_SORT = "Подгруппа.Сорт"
_COL_ARTICLE = "Статья"
_COL_ARTICLE_SORT = "Статья.Сорт"


def _strip_name(value: object) -> str:
    return str(value or "").strip()


def _parse_sort(value: object) -> int | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    try:
        return int(float(s.replace(",", ".")))
    except ValueError:
        return None


def resolve_fact_source(
    group_name: str,
    subgroup_name: str,
    article_name: str,
) -> str:
    """Определяет источник факта для строки структуры ПЛАН/ФАКТ."""
    if (
        group_name == subgroup_name == article_name
        and group_name
    ):
        return FACT_SOURCE_STRUCTURE
    special = SPECIAL_LINE_SOURCES.get(article_name)
    if special is not None:
        return special
    return FACT_SOURCE_ARTICLE


def parse_plan_fact_structure_row(row: dict[str, object]) -> dict[str, object] | None:
    """Парсит одну строку листа «Структура план/факт».

    Returns:
        Словарь полей для load или None, если строка пустая/невалидная.
    """
    group_name = _strip_name(row.get(_COL_GROUP))
    subgroup_name = _strip_name(row.get(_COL_SUBGROUP))
    article_name = _strip_name(row.get(_COL_ARTICLE))

    if not group_name and not subgroup_name and not article_name:
        return None

    group_sort = _parse_sort(row.get(_COL_GROUP_SORT))
    subgroup_sort = _parse_sort(row.get(_COL_SUBGROUP_SORT))
    article_sort = _parse_sort(row.get(_COL_ARTICLE_SORT))

    if article_sort is None or not article_name:
        return None
    if group_sort is None or subgroup_sort is None:
        return None

    fact_source = resolve_fact_source(group_name, subgroup_name, article_name)

    return {
        "group_name": group_name,
        "group_sort": group_sort,
        "subgroup_name": subgroup_name,
        "subgroup_sort": subgroup_sort,
        "article_name": article_name,
        "article_sort": article_sort,
        "fact_source": fact_source,
        "is_calculated": fact_source == FACT_SOURCE_STRUCTURE,
    }
