"""Unit tests: direct_conversion_goals."""

from ssp_direct.conversion_goals import (
    GOAL_DEFAULT,
    GOAL_FOREIGN_THANKS,
    GOAL_WEBINAR_LEAD_SUBMIT,
    DirectConversionGoals,
    _parse_campaign_goal_map,
)


def _rules() -> DirectConversionGoals:
    return DirectConversionGoals(
        default_goal_id=GOAL_DEFAULT,
        webinar_goal_id=GOAL_WEBINAR_LEAD_SUBMIT,
        foreign_goal_id=GOAL_FOREIGN_THANKS,
        campaign_overrides={999: GOAL_WEBINAR_LEAD_SUBMIT},
        foreign_name_markers=("[foreign]", "снг"),
        webinar_name_markers=("вебинар", "webinar", "ewo web", "бот"),
    )


def test_goal_for_campaign_default() -> None:
    rules = _rules()
    assert rules.goal_for_campaign(707971841, "EWO March2026 [Rus]") == GOAL_DEFAULT


def test_goal_for_campaign_foreign() -> None:
    rules = _rules()
    assert rules.goal_for_campaign(705526443, "EWO || Поиск || Беларусь [foreign]") == GOAL_FOREIGN_THANKS
    assert rules.goal_for_campaign(28717829, "РСЯ - СНГ") == GOAL_FOREIGN_THANKS


def test_goal_for_campaign_webinar() -> None:
    rules = _rules()
    assert rules.goal_for_campaign(1, "РК Вебинар май") == GOAL_WEBINAR_LEAD_SUBMIT
    assert rules.goal_for_campaign(702294360, "EWO WEB [Rus]") == GOAL_WEBINAR_LEAD_SUBMIT
    assert rules.goal_for_campaign(999, "Any") == GOAL_WEBINAR_LEAD_SUBMIT


def test_all_goal_ids_unique() -> None:
    rules = _rules()
    assert rules.all_goal_ids() == sorted(
        {GOAL_DEFAULT, GOAL_WEBINAR_LEAD_SUBMIT, GOAL_FOREIGN_THANKS}
    )


def test_parse_campaign_goal_map() -> None:
    m = _parse_campaign_goal_map("705526443:470270970,701:491691528")
    assert m[705526443] == 470270970
    assert m[701] == 491691528
