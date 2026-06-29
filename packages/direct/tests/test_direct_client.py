"""Unit tests: direct_client helpers."""

from ssp_direct.client import (
    DirectAuthError,
    DirectConnectionLimit,
    DirectUnitsExceeded,
    classify_api_error,
    parse_units_header,
)


def test_parse_units_header() -> None:
    info = parse_units_header("10/6390/6400")
    assert info is not None
    assert info.spent == 10
    assert info.available == 6390
    assert info.daily_limit == 6400


def test_classify_api_error() -> None:
    assert isinstance(classify_api_error(152, "units"), DirectUnitsExceeded)
    assert isinstance(classify_api_error(506, "connections"), DirectConnectionLimit)
    assert isinstance(classify_api_error(1002, "token"), DirectAuthError)
