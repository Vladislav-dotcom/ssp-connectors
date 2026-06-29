"""Тех. аккаунты РОПов — исключаются из фильтров и агрегатов продаж."""

from __future__ import annotations

from sqlalchemy import ColumnElement, func, not_, or_

SALES_EXCLUDED_MANAGER_NAMES: frozenset[str] = frozenset({"lera", "alex garmiza"})


def normalize_manager_name(name: str) -> str:
    """Имя без суффикса в скобках, lower case."""
    cleaned = name.strip()
    if "(" in cleaned:
        cleaned = cleaned[: cleaned.index("(")].strip()
    return cleaned.casefold()


def is_excluded_manager_name(name: str) -> bool:
    return normalize_manager_name(name) in SALES_EXCLUDED_MANAGER_NAMES


def excluded_manager_sql_condition(name_column) -> ColumnElement[bool]:
    """SQL: имя менеджера не из списка исключённых (включая суффикс в скобках)."""
    base = func.lower(func.trim(name_column))
    conditions = []
    for excluded in SALES_EXCLUDED_MANAGER_NAMES:
        conditions.append(base == excluded)
        conditions.append(base.like(f"{excluded} (%)"))
    return not_(or_(*conditions))
