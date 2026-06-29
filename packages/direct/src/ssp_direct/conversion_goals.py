"""Разрешение целей Метрики для конверсий в отчётах Директа (по кампаниям)."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from ssp_direct.settings import settings

logger = logging.getLogger(__name__)

MAX_GOALS_PER_REPORT = 10

# Цели Метрики (согласовано с директологом)
GOAL_DEFAULT = 491691528  # «Заявка или Квиз»
GOAL_WEBINAR_LEAD_SUBMIT = 483868034  # lead_submit (вебинар / бот)
GOAL_FOREIGN_THANKS = 470270970  # Спасибо (ENG, DE, ES, PT, FR, BY)


@dataclass(frozen=True)
class DirectConversionGoals:
    """Правила выбора цели конверсии для строки отчёта."""

    default_goal_id: int
    webinar_goal_id: int
    foreign_goal_id: int
    campaign_overrides: dict[int, int]
    foreign_name_markers: tuple[str, ...]
    webinar_name_markers: tuple[str, ...]

    def all_goal_ids(self) -> list[int]:
        ids = {
            self.default_goal_id,
            self.webinar_goal_id,
            self.foreign_goal_id,
            *self.campaign_overrides.values(),
        }
        return sorted(ids)

    def goal_for_campaign(
        self,
        campaign_id: int | None,
        campaign_name: str = "",
    ) -> int:
        if campaign_id is not None and campaign_id in self.campaign_overrides:
            return self.campaign_overrides[campaign_id]
        name = (campaign_name or "").strip().lower()
        for marker in self.webinar_name_markers:
            if marker and marker in name:
                return self.webinar_goal_id
        for marker in self.foreign_name_markers:
            if marker and marker in name:
                return self.foreign_goal_id
        return self.default_goal_id


def _parse_int(value: str, *, field: str) -> int:
    try:
        return int(value.strip())
    except ValueError as exc:
        raise ValueError(f"Direct: невалидный {field}: {value!r}") from exc


def _parse_markers_csv(raw: str) -> tuple[str, ...]:
    return tuple(p.strip().lower() for p in (raw or "").split(",") if p.strip())


def _parse_campaign_goal_map(raw: str) -> dict[int, int]:
    """Формат: campaign_id:goal_id,campaign_id:goal_id"""
    mapping: dict[int, int] = {}
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        if ":" not in part:
            logger.warning("Direct: пропуск DIRECT_CAMPAIGN_GOAL_MAP (нет ':'): %r", part)
            continue
        cid_s, gid_s = part.split(":", 1)
        mapping[_parse_int(cid_s, field="campaign_id")] = _parse_int(gid_s, field="goal_id")
    return mapping


def build_conversion_goals() -> DirectConversionGoals:
    """Конфиг целей из settings (.env)."""
    default_raw = (settings.DIRECT_METRIKA_GOAL_DEFAULT or settings.DIRECT_METRIKA_GOAL_IDS or "").strip()
    default_id = _parse_int(default_raw, field="DIRECT_METRIKA_GOAL_DEFAULT") if default_raw else GOAL_DEFAULT

    webinar_raw = (settings.DIRECT_METRIKA_GOAL_WEBINAR or "").strip()
    webinar_id = (
        _parse_int(webinar_raw, field="DIRECT_METRIKA_GOAL_WEBINAR")
        if webinar_raw
        else GOAL_WEBINAR_LEAD_SUBMIT
    )

    foreign_raw = (settings.DIRECT_METRIKA_GOAL_FOREIGN or "").strip()
    foreign_id = (
        _parse_int(foreign_raw, field="DIRECT_METRIKA_GOAL_FOREIGN")
        if foreign_raw
        else GOAL_FOREIGN_THANKS
    )

    rules = DirectConversionGoals(
        default_goal_id=default_id,
        webinar_goal_id=webinar_id,
        foreign_goal_id=foreign_id,
        campaign_overrides=_parse_campaign_goal_map(settings.DIRECT_CAMPAIGN_GOAL_MAP),
        foreign_name_markers=_parse_markers_csv(settings.DIRECT_FOREIGN_CAMPAIGN_MARKERS),
        webinar_name_markers=_parse_markers_csv(settings.DIRECT_WEBINAR_CAMPAIGN_MARKERS),
    )
    goal_ids = rules.all_goal_ids()
    if len(goal_ids) > MAX_GOALS_PER_REPORT:
        raise ValueError(
            f"Direct: слишком много целей Метрики ({len(goal_ids)}), лимит API {MAX_GOALS_PER_REPORT}"
        )
    logger.info(
        "Direct: цели конверсий default=%s webinar=%s foreign=%s overrides=%s",
        rules.default_goal_id,
        rules.webinar_goal_id,
        rules.foreign_goal_id,
        len(rules.campaign_overrides),
    )
    return rules
