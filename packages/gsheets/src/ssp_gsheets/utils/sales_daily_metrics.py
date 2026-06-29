"""Справочник canonical-метрик ежедневных отчётов продаж (Google Sheets)."""

from __future__ import annotations

import re
from typing import Literal

MetricRowKind = Literal["count", "conversion"]

# Отображаемые подписи (для UI позже)
METRIC_LABELS: dict[str, str] = {
    "new_leads": "Новые заявки",
    "calls": "Звонки",
    "connected_calls": "Дозвоны",
    "qualified_leads": "Квалифицированные лиды",
    "productive_calls": "Продуктивные звонки",
    "meetings_scheduled": "Назначенные встречи",
    "first_meetings_scheduled": "Запланированные первые встречи",
    "first_meetings_done": "Проведённые первые встречи",
    "repeat_meetings_scheduled": "Запланированные повторные встречи",
    "repeat_meetings_done": "Проведённые повторные встречи",
    "tours_scheduled": "Назначенные экскурсии",
    "tours_done": "Проведённые экскурсии",
    "contracts_signed": "Оплаты/предоплаты с договором",
    "payments_rub": "Оплаты в рублях",
}

# Нормализованный ключ (lower, без лишних суффиксов) → canonical code
_METRIC_ALIASES: dict[str, str] = {
    "количество новых заявок": "new_leads",
    "количество новых заявок, взятых в работу": "new_leads",
    "количество звонков": "calls",
    "количество звонков. общее": "calls",
    "количество дозвонов": "connected_calls",
    "количество дозвонов. общее": "connected_calls",
    "количество квалифицированных лидов": "qualified_leads",
    "количество квалифицированных лидов. теплая база": "qualified_leads",
    "количество продуктивных звонков": "productive_calls",
    "количество назначенных встреч": "meetings_scheduled",
    "количество назначенных встреч. теплая база": "meetings_scheduled",
    # Листы МП исторически называли строку «запланированных»; для статистик это назначенные.
    "количество запланированных первых встреч": "meetings_scheduled",
    "количество проведенных первых встреч": "first_meetings_done",
    "количество запланированных повторных встреч": "repeat_meetings_scheduled",
    "количество проведенных повторных встреч": "repeat_meetings_done",
    "количество назначенных экскурсий": "tours_scheduled",
    "количество проведенных экскурсий": "tours_done",
    "количество оплат/предоплат с подписанным договором": "contracts_signed",
    "оплаты в рублях": "payments_rub",
}

_SUFFIX_RE = re.compile(r"\s*\.\s*(общее|теплая база)$", re.I)


def normalize_metric_label(raw: str) -> str:
    """Приводит подпись метрики из листа к ключу для lookup."""
    s = raw.strip().lower().replace("ё", "е")
    s = _SUFFIX_RE.sub("", s)
    s = re.sub(r"\s+", " ", s)
    return s


def is_conversion_metric(raw: str) -> bool:
    """Строки конверсий в % не грузим в v1."""
    return "конверсия" in raw.strip().lower()


def resolve_metric_code(raw_label: str) -> str | None:
    """Возвращает canonical code или None для неизвестной метрики."""
    if not raw_label or not raw_label.strip():
        return None
    if is_conversion_metric(raw_label):
        return None
    key = normalize_metric_label(raw_label)
    return _METRIC_ALIASES.get(key)


# Порядок строк отчёта «Статистики» (id, подпись, тип)
SALES_STATS_ROW_ORDER: list[tuple[str, str, MetricRowKind]] = [
    ("new_leads", "Количество новых заявок", "count"),
    ("calls", "Количество звонков", "count"),
    ("connected_calls", "Количество дозвонов", "count"),
    ("productive_calls", "Количество продуктивных звонков", "count"),
    ("conv_lead_to_qual", "Конверсия из лида в квал лид", "conversion"),
    ("qualified_leads", "Количество квалифицированных лидов", "count"),
    ("conv_qual_to_meeting", "Конверсия из квал лида в назначенную встречу", "conversion"),
    ("meetings_scheduled", "Количество назначенных встреч", "count"),
    ("conv_qual_to_first_done", "Конверсия из квала в первую проведенную встречу", "conversion"),
    (
        "conv_scheduled_to_first_done",
        "Конверсия из назначенной встречи в первую проведенную встречу",
        "conversion",
    ),
    ("first_meetings_done", "Количество проведенных первых встреч", "count"),
    (
        "conv_first_done_to_payment",
        "Конверсия из первой проведенной встречи в оплату",
        "conversion",
    ),
    ("repeat_meetings_scheduled", "Количество запланированных повторных встреч", "count"),
    ("repeat_meetings_done", "Количество проведенных повторных встреч", "count"),
    ("contracts_signed", "Количество оплат/предоплат с подписанным договором", "count"),
    ("payments_rub", "Оплаты в рублях", "count"),
]

# KPI-карточки (счётчики без конверсий)
SALES_STATS_KPI_CODES: list[tuple[str, str]] = [
    ("new_leads", "Новые заявки"),
    ("calls", "Звонки"),
    ("connected_calls", "Дозвоны"),
    ("productive_calls", "Продуктивные звонки"),
    ("qualified_leads", "Квалиф. лиды"),
    ("meetings_scheduled", "Назн. встречи"),
    ("contracts_signed", "Оплаты/договор"),
    ("payments_rub", "Оплаты, ₽"),
]

# Вычисляемые конверсии: row_id → (числитель, знаменатель)
CONVERSION_METRIC_SOURCES: dict[str, tuple[str, str]] = {
    "conv_lead_to_qual": ("qualified_leads", "new_leads"),
    "conv_qual_to_meeting": ("meetings_scheduled", "qualified_leads"),
    "conv_qual_to_first_done": ("first_meetings_done", "qualified_leads"),
    "conv_scheduled_to_first_done": ("first_meetings_done", "meetings_scheduled"),
    "conv_first_done_to_payment": ("contracts_signed", "first_meetings_done"),
}

COUNT_METRIC_CODES: frozenset[str] = frozenset(
    code for code, _, kind in SALES_STATS_ROW_ORDER if kind == "count"
)

# Старые строки БД до переименования alias в ETL.
LEGACY_MEETINGS_SCHEDULED_CODE = "first_meetings_scheduled"
STATS_FETCH_METRIC_CODES: frozenset[str] = COUNT_METRIC_CODES | frozenset(
    {LEGACY_MEETINGS_SCHEDULED_CODE}
)

# При одновременном охвате ЛР и МП воронка делится по ролям:
# назначенные — лист ЛР; проведённые/повторные — лист МП.
FIRST_MEETINGS_DONE_CODE = "first_meetings_done"
MEETINGS_SCHEDULED_CODE = "meetings_scheduled"
REPEAT_MEETINGS_SCHEDULED_CODE = "repeat_meetings_scheduled"
REPEAT_MEETINGS_DONE_CODE = "repeat_meetings_done"
SALES_SUBGROUP_LR = "lr"
SALES_SUBGROUP_MP = "mp"

LR_ONLY_WHEN_BOTH_METRIC_CODES: frozenset[str] = frozenset(
    {
        MEETINGS_SCHEDULED_CODE,
        LEGACY_MEETINGS_SCHEDULED_CODE,
    }
)

MP_ONLY_WHEN_BOTH_METRIC_CODES: frozenset[str] = frozenset(
    {
        FIRST_MEETINGS_DONE_CODE,
        REPEAT_MEETINGS_SCHEDULED_CODE,
        REPEAT_MEETINGS_DONE_CODE,
    }
)

# Объединение для SQL fetch (legacy + canonical scheduled).
STATS_LR_MP_SPLIT_FETCH_METRIC_CODES: frozenset[str] = (
    LR_ONLY_WHEN_BOTH_METRIC_CODES | MP_ONLY_WHEN_BOTH_METRIC_CODES
)


def normalize_stats_metric_code(metric_code: str) -> str:
    """Приводит legacy-коды к canonical для отчёта «Статистики»."""
    if metric_code == LEGACY_MEETINGS_SCHEDULED_CODE:
        return "meetings_scheduled"
    return metric_code


def exclude_lr_for_mp_duplicated_metrics(
    subgroup_codes: list[str],
    *,
    manager_names: list[str] | None = None,
) -> bool:
    """True — при агрегате ЛР+МП разделяем метрики по ролям (см. LR/MP_ONLY_*)."""
    if manager_names:
        return False
    effective = set(subgroup_codes) if subgroup_codes else {SALES_SUBGROUP_LR, SALES_SUBGROUP_MP}
    return SALES_SUBGROUP_LR in effective and SALES_SUBGROUP_MP in effective


def exclude_lr_for_first_meetings_done(
    subgroup_codes: list[str],
    *,
    manager_names: list[str] | None = None,
) -> bool:
    """Обратная совместимость — см. exclude_lr_for_mp_duplicated_metrics."""
    return exclude_lr_for_mp_duplicated_metrics(
        subgroup_codes,
        manager_names=manager_names,
    )
