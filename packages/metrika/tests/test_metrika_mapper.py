"""Тесты маппера Яндекс.Метрики."""

from datetime import date

from ssp_metrika.mapper import (
    build_dimension_key,
    normalize_dimensions,
    parse_bytime_daily_rows,
    parse_stat_table_rows,
)
from ssp_metrika.reports import METRIC_NAMES_DAILY


def test_parse_bytime_daily_rows() -> None:
    response = {
        "sampled": False,
        "time_intervals": [["2025-01-01", "2025-01-02"], ["2025-01-02", "2025-01-03"]],
        "data": [
            {"metrics": [100, 80, 0.25, 3.5, 120.0]},
            {"metrics": [90, 70, 0.30, 3.1, 110.0]},
        ],
    }
    rows = parse_bytime_daily_rows(96487002, response, METRIC_NAMES_DAILY)
    assert len(rows) == 2
    assert rows[0]["report_date"] == date(2025, 1, 1)
    assert rows[0]["visits"] == 100
    assert rows[0]["counter_id"] == 96487002


def test_parse_stat_table_rows() -> None:
    response = {
        "sampled": True,
        "sample_share": 0.9,
        "query": {"metrics": ["ym:s:visits"]},
        "data": [
            {
                "dimensions": [
                    {"name": "2025-06-01"},
                    {"name": "Google"},
                ],
                "metrics": [42],
            }
        ],
    }
    rows = parse_stat_table_rows(
        82982152, "traffic_sources", date(2025, 5, 1), response
    )
    assert len(rows) == 1
    assert rows[0]["report_date"] == date(2025, 6, 1)
    assert rows[0]["dimension_values"][0]["name"] == "Google"
    assert rows[0]["metrics"]["values"] == [42]


def test_dimension_key_ignores_date_dimension() -> None:
    with_date = normalize_dimensions([{"name": "2025-06-01"}, {"name": "Google"}])
    without_date = normalize_dimensions([{"name": "Google"}])
    assert build_dimension_key(with_date[1:]) == build_dimension_key(without_date)


def test_dimension_key_stable() -> None:
    dims = normalize_dimensions([{"name": "A", "id": "1"}])
    assert build_dimension_key(dims) == build_dimension_key(dims)
