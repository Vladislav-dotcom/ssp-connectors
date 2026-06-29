"""Unit tests for xads_client error parsing."""

import httpx
import pytest

from ssp_xads.client import XadsAuthError, XadsClient, XadsRateLimitError


def test_classify_unauthorized() -> None:
    client = XadsClient("k", "s", "t", "ts", sandbox=True)
    resp = httpx.Response(
        403,
        json={
            "errors": [
                {
                    "code": "UNAUTHORIZED_CLIENT_APPLICATION",
                    "message": "no access",
                }
            ]
        },
    )
    with pytest.raises(XadsAuthError):
        client._parse_response(resp)


def test_classify_rate_limit() -> None:
    client = XadsClient("k", "s", "t", "ts", sandbox=True)
    resp = httpx.Response(429, json={})
    with pytest.raises(XadsRateLimitError):
        client._parse_response(resp)
