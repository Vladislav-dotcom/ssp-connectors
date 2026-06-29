"""Unit tests for facebook_ads_client helpers."""

from __future__ import annotations

import hashlib
import hmac
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from ssp_facebook_ads.client import (
    FacebookAdsApiError,
    FacebookAdsAuthError,
    FacebookAdsClient,
    FacebookAdsDataLimitError,
    FacebookAdsRateLimitError,
    FacebookUsage,
    RateLimitPolicy,
    build_appsecret_proof,
    classify_graph_error,
    parse_facebook_usage,
    parse_insights_throttle,
)


def test_build_appsecret_proof() -> None:
    token = "test_token"
    secret = "test_secret"
    expected = hmac.new(
        secret.encode("utf-8"),
        token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    assert build_appsecret_proof(token, secret) == expected
    assert build_appsecret_proof(token, "") is None


def test_parse_insights_throttle() -> None:
    header = '{"app_id_util_pct": 42, "acc_id_util_pct": 10, "ads_api_access_tier": "standard_access"}'
    parsed = parse_insights_throttle(header)
    assert parsed is not None
    assert parsed.app_id_util_pct == 42
    assert parsed.acc_id_util_pct == 10
    assert parsed.ads_api_access_tier == "standard_access"
    assert parse_insights_throttle(None) is None
    assert parse_insights_throttle("not-json") is None


def test_parse_facebook_usage_buc_single_type() -> None:
    buc = (
        '{"123456789": [{"type": "ads_management", "call_count": 71, '
        '"total_cputime": 30, "total_time": 20, '
        '"estimated_time_to_regain_access": 5, "ads_api_access_tier": "standard_access"}]}'
    )
    headers = httpx.Headers({"x-business-use-case-usage": buc})
    usage = parse_facebook_usage(headers)
    assert usage is not None
    assert usage.call_pct == 71
    assert usage.cpu_pct == 30
    assert usage.time_pct == 20
    assert usage.ettra_minutes == 5
    assert usage.tier == "standard_access"
    assert "ads_management" in usage.types


def test_parse_facebook_usage_multiple_sources() -> None:
    headers = httpx.Headers(
        {
            "x-business-use-case-usage": (
                '{"1": [{"type": "ads_insights", "call_count": 50, "total_cputime": 10, '
                '"total_time": 15}]}'
            ),
            "x-app-usage": '{"call_count": 80, "total_cputime": 40, "total_time": 25}',
            "x-ad-account-usage": (
                '{"acc_id_util_pct": 95, "reset_time_duration": 120, '
                '"ads_api_access_tier": "development_access"}'
            ),
        }
    )
    usage = parse_facebook_usage(headers)
    assert usage is not None
    assert usage.call_pct == 95
    assert usage.cpu_pct == 40
    assert usage.time_pct == 25
    assert usage.reset_seconds == 120
    assert usage.tier == "development_access"


def test_parse_facebook_usage_empty() -> None:
    assert parse_facebook_usage(httpx.Headers({})) is None
    assert parse_facebook_usage(httpx.Headers({"x-app-usage": "broken"})) is None


def test_classify_graph_error_auth() -> None:
    err = classify_graph_error({"code": 190, "message": "Invalid token"})
    assert isinstance(err, FacebookAdsAuthError)
    assert err.error_code == 190


@pytest.mark.parametrize(
    "code,subcode",
    [
        (4, None),
        (17, 2446079),
        (32, None),
        (613, None),
        (80000, None),
        (80004, None),
    ],
)
def test_classify_graph_error_rate_limit(code: int, subcode: int | None) -> None:
    payload: dict[str, object] = {"code": code, "message": "Too many calls"}
    if subcode is not None:
        payload["error_subcode"] = subcode
    err = classify_graph_error(payload)
    assert isinstance(err, FacebookAdsRateLimitError)
    assert err.error_code == code


def test_classify_graph_error_data_limit() -> None:
    err = classify_graph_error(
        {"code": 100, "error_subcode": 1487534, "message": "Too much data"}
    )
    assert isinstance(err, FacebookAdsDataLimitError)


@pytest.mark.asyncio
async def test_rate_limit_policy_soft() -> None:
    policy = RateLimitPolicy(soft_pct=75, hard_pct=95)
    usage = FacebookUsage(call_pct=80, cpu_pct=0, time_pct=0)
    with patch("ssp_facebook_ads.client.asyncio.sleep", new_callable=AsyncMock) as sleep:
        await policy.wait_before(usage)
        sleep.assert_awaited_once()
        assert sleep.await_args.args[0] == pytest.approx(7.5)


@pytest.mark.asyncio
async def test_rate_limit_policy_hard() -> None:
    policy = RateLimitPolicy(soft_pct=75, hard_pct=95)
    usage = FacebookUsage(call_pct=96, ettra_minutes=2, reset_seconds=30)
    with patch("ssp_facebook_ads.client.asyncio.sleep", new_callable=AsyncMock) as sleep:
        await policy.wait_before(usage)
        sleep.assert_awaited_once()
        assert sleep.await_args.args[0] >= 120


@pytest.mark.asyncio
async def test_rate_limit_policy_idle() -> None:
    policy = RateLimitPolicy()
    with patch("ssp_facebook_ads.client.asyncio.sleep", new_callable=AsyncMock) as sleep:
        await policy.wait_before(FacebookUsage(call_pct=10))
        sleep.assert_not_awaited()
        await policy.wait_before(None)
        sleep.assert_not_awaited()


@pytest.mark.asyncio
async def test_request_retries_rate_limit_code_17() -> None:
    client = FacebookAdsClient("token", max_retries_rate=2, max_retries_http=1)
    rate_response = MagicMock()
    rate_response.status_code = 400
    rate_response.content = b'{"error":{"code":17,"error_subcode":2446079,"message":"limit"}}'
    rate_response.headers = httpx.Headers(
        {
            "x-business-use-case-usage": (
                '{"1": [{"type": "ads_management", "call_count": 99, '
                '"estimated_time_to_regain_access": 1}]}'
            )
        }
    )
    rate_response.json.return_value = {
        "error": {"code": 17, "error_subcode": 2446079, "message": "limit"}
    }

    ok_response = MagicMock()
    ok_response.status_code = 200
    ok_response.content = b'{"data":[]}'
    ok_response.headers = httpx.Headers({})
    ok_response.json.return_value = {"data": []}

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(side_effect=[rate_response, ok_response])
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)

    with (
        patch("ssp_facebook_ads.client.httpx.AsyncClient", return_value=mock_client),
        patch("ssp_facebook_ads.client.asyncio.sleep", new_callable=AsyncMock),
    ):
        payload = await client._request("GET", "me/adaccounts", params={"limit": 1})
    assert payload == {"data": []}
    assert mock_client.get.await_count == 2


@pytest.mark.asyncio
async def test_request_bad_json_retries() -> None:
    client = FacebookAdsClient("token", max_retries_http=1)
    bad_response = MagicMock()
    bad_response.status_code = 502
    bad_response.content = b"<html>error</html>"
    bad_response.headers = httpx.Headers({"content-type": "text/html"})
    bad_response.json.side_effect = ValueError("Expecting value")

    ok_response = MagicMock()
    ok_response.status_code = 200
    ok_response.content = b'{"data":[]}'
    ok_response.headers = httpx.Headers({})
    ok_response.json.return_value = {"data": []}

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(side_effect=[bad_response, ok_response])
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)

    with (
        patch("ssp_facebook_ads.client.httpx.AsyncClient", return_value=mock_client),
        patch("ssp_facebook_ads.client.asyncio.sleep", new_callable=AsyncMock),
    ):
        payload = await client._request("GET", "me/adaccounts")
    assert payload == {"data": []}


@pytest.mark.asyncio
async def test_paginate_iter_yields_pages() -> None:
    client = FacebookAdsClient("token")

    page1 = MagicMock()
    page1.status_code = 200
    page1.content = (
        b'{"data":[{"id":"1"}],"paging":{"cursors":{"after":"cursor2","before":"cursor1"}}}'
    )
    page1.headers = httpx.Headers({})
    page1.json.return_value = {
        "data": [{"id": "1"}],
        "paging": {"cursors": {"after": "cursor2", "before": "cursor1"}},
    }

    page2 = MagicMock()
    page2.status_code = 200
    page2.content = b'{"data":[{"id":"2"}]}'
    page2.headers = httpx.Headers({})
    page2.json.return_value = {"data": [{"id": "2"}]}

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(side_effect=[page1, page2])
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)

    pages = []
    with patch("ssp_facebook_ads.client.httpx.AsyncClient", return_value=mock_client):
        async for page in client._paginate_iter("me/adaccounts", params={"limit": 1}, label="test"):
            pages.append(page)

    assert len(pages) == 2
    assert pages[0]["page"] == 1
    assert pages[0]["items"] == [{"id": "1"}]
    assert pages[1]["page"] == 2
    assert pages[1]["items"] == [{"id": "2"}]
    assert pages[1]["total"] == 2
    second_call_params = mock_client.get.await_args_list[1].kwargs.get("params") or {}
    assert second_call_params.get("after") == "cursor2"
