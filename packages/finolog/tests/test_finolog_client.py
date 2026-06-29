"""Юнит-тесты FinologClient и разбора ответов (без сети)."""

from __future__ import annotations

import httpx
import pytest

from ssp_finolog.client import (
    FinologClient,
    as_list,
    unwrap_json_body,
)


def test_as_list_plain_list():
    assert as_list([{"id": 1}, {"id": 2}]) == [{"id": 1}, {"id": 2}]


def test_as_list_result_wrapper():
    assert as_list({"result": [{"a": 1}]}) == [{"a": 1}]


def test_as_list_single_object_with_id():
    assert as_list({"id": 5, "name": "x"}) == [{"id": 5, "name": "x"}]


def test_unwrap_json_body():
    assert unwrap_json_body({"result": [1, 2]}) == [1, 2]
    assert unwrap_json_body({"x": 1}) == {"x": 1}


@pytest.mark.asyncio
async def test_request_json_sends_api_token_header() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["authorization"] = request.headers.get("api-token", "")
        return httpx.Response(200, json={"result": [{"id": 1}]})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as ac:
        client = FinologClient(
            api_url="https://example.com/api/v1",
            api_token="my-secret",
            biz_id="99",
        )
        raw = await client.request_json("GET", "/currency", client=ac)
    assert captured["authorization"] == "my-secret"
    assert as_list(unwrap_json_body(raw)) == [{"id": 1}]


@pytest.mark.asyncio
async def test_fetch_list_uses_get_without_params() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(str(request.url))
        assert request.url.query == b""
        return httpx.Response(200, json=[{"id": 1}])

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as ac:
        client = FinologClient(
            api_url="https://example.com/api/v1",
            api_token="t",
            biz_id="7",
        )
        rows = await client.fetch_list("/biz/7/account", client=ac)
    assert rows == [{"id": 1}]
    assert paths[0].endswith("/api/v1/biz/7/account")


@pytest.mark.asyncio
async def test_list_all_pages_two_pages() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        q = httpx.QueryParams(request.url.query)
        page = int(q.get("page", "1"))
        calls.append(page)
        limit = int(q.get("limit", "500"))
        if page == 1:
            return httpx.Response(
                200, json={"result": [{"id": i} for i in range(limit)]}
            )
        return httpx.Response(200, json={"result": []})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as ac:
        client = FinologClient(
            api_url="https://example.com/api/v1",
            api_token="t",
            biz_id="1",
        )
        rows = await client.list_all_pages("/biz/1/category", client=ac)
    assert len(rows) == 500
    assert calls == [1, 2]


@pytest.mark.asyncio
async def test_fetch_snapshot_flatten_debts() -> None:
    """Счета, контрагенты и долги: долги дополняются contractor_id."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/currency"):
            return httpx.Response(200, json={"result": [{"id": 1, "code": "RUB"}]})
        if path.endswith("/account"):
            return httpx.Response(200, json=[])
        if path.endswith("/category"):
            return httpx.Response(200, json=[])
        if path.endswith("/transaction"):
            return httpx.Response(200, json=[])
        if path.endswith("/contractor"):
            return httpx.Response(
                200,
                json={"result": [{"id": 100}, {"id": 200}]},
            )
        if path.endswith("/orders/order"):
            return httpx.Response(200, json=[])
        if path.endswith("/contractor/100/debt"):
            return httpx.Response(
                200,
                json={"result": [{"id": 1, "amount": 10}]},
            )
        if path.endswith("/contractor/200/debt"):
            return httpx.Response(404)
        return httpx.Response(404, json={"error": "unexpected path"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as ac:
        client = FinologClient(
            api_url="https://example.com/api/v1",
            api_token="tok",
            biz_id="5",
        )
        snap = await client.fetch_snapshot(max_contractors_for_debts=10, client=ac)

    assert snap["currencies"] == [{"id": 1, "code": "RUB"}]
    assert snap["debts"] == [{"id": 1, "amount": 10, "contractor_id": 100}]
