"""Минимальные константы ПЛАН/ФАКТ для reference Google Sheets connector."""

from __future__ import annotations

NAME_TOTAL_REVENUE = "Общая выручка"
NAME_EXPENSES = "Расходы"

GROUP_PLAN_OVERRIDE_NAMES = frozenset({NAME_EXPENSES, NAME_TOTAL_REVENUE})
