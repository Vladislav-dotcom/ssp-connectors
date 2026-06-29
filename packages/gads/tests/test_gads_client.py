"""Unit tests: gads_client error classification and stream parsing."""

import json

from ssp_gads.client import (
    GadsAuthError,
    GadsQuotaError,
    classify_http_error,
    parse_search_stream_body,
)


def test_classify_auth_error() -> None:
    body = json.dumps(
        {
            "error": {
                "code": 403,
                "message": "denied",
                "status": "PERMISSION_DENIED",
            }
        }
    )
    err = classify_http_error(403, body)
    assert isinstance(err, GadsAuthError)


def test_classify_quota_error() -> None:
    body = json.dumps(
        {
            "error": {
                "code": 429,
                "message": "quota",
                "status": "RESOURCE_EXHAUSTED",
                "details": [{"reason": "RESOURCE_EXHAUSTED"}],
            }
        }
    )
    err = classify_http_error(429, body)
    assert isinstance(err, GadsQuotaError)


def test_parse_search_stream_array() -> None:
    body = json.dumps(
        [
            {
                "results": [
                    {"campaign": {"id": "1", "name": "Test"}},
                ]
            }
        ]
    )
    rows = parse_search_stream_body(body)
    assert len(rows) == 1
    assert rows[0]["campaign"]["id"] == "1"


def test_parse_search_stream_empty() -> None:
    assert parse_search_stream_body("") == []
