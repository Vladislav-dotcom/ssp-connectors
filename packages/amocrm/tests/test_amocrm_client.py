"""Тесты HTTP-клиента amoCRM: rate limiter и порядок pipeline-пагинации."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from ssp_amocrm.client import (
    AmoCrmAccountConfig,
    AmoCrmClient,
    _RateLimiter,
    _PageResult,
)


@pytest.mark.asyncio
async def test_rate_limiter_burst_allows_quick_burst() -> None:
    limiter = _RateLimiter(10.0, burst=10.0)
    start = asyncio.get_event_loop().time()
    for _ in range(5):
        await limiter.acquire()
    elapsed = asyncio.get_event_loop().time() - start
    assert elapsed < 0.5


@pytest.mark.asyncio
async def test_pipelined_pages_yield_in_order() -> None:
    account = AmoCrmAccountConfig(
        account_key="amo",
        subdomain="test",
        base_domain="amocrm.ru",
        access_token="token",
    )
    client = AmoCrmClient(account, rps=100.0, rate_burst=100.0, pipeline_inflight=3)

    async def fake_fetch(
        path: str,
        embedded_key: str,
        page: int,
        **kwargs: object,
    ) -> _PageResult:
        await asyncio.sleep(0.02 * (4 - page))
        chunk = [{"id": page}]
        return _PageResult(page=page, chunk=chunk, has_next=page < 3)

    client._fetch_page = AsyncMock(side_effect=fake_fetch)  # type: ignore[method-assign]

    pages: list[list[dict]] = []
    async for chunk in client._iter_paginated_pipelined(
        "/api/v4/events",
        "events",
        params=None,
        limit=100,
        client=MagicMock(),
    ):
        pages.append(chunk)

    assert [c[0]["id"] for c in pages] == [1, 2, 3]
    assert client._fetch_page.await_count == 3


@pytest.mark.asyncio
async def test_request_json_empty_body_returns_empty_dict() -> None:
    account = AmoCrmAccountConfig(
        account_key="amo",
        subdomain="test",
        base_domain="amocrm.ru",
        access_token="token",
    )
    client = AmoCrmClient(account, rps=100.0, rate_burst=100.0)
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.content = b""
    mock_response.raise_for_status = MagicMock()
    http = MagicMock()
    http.request = AsyncMock(return_value=mock_response)

    result = await client.request_json("GET", "/api/v4/companies", client=http)
    assert result == {}
