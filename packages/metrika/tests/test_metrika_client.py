"""Тесты HTTP-клиента Яндекс.Метрики."""

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from ssp_metrika.client import (
    MetrikaClient,
    MetrikaClientError,
    MetrikaDailyQuotaExceeded,
    MetrikaRateLimitError,
    classify_http_error,
)


def test_classify_daily_quota() -> None:
    err = classify_http_error(429, '{"errors":[{"error_type":"quota_requests_by_uid"}]}')
    assert isinstance(err, MetrikaDailyQuotaExceeded)


def test_classify_rate_limit() -> None:
    err = classify_http_error(429, '{"errors":[{"error_type":"quota_parallel"}]}')
    assert isinstance(err, MetrikaRateLimitError)


def test_classify_401_client_error() -> None:
    err = classify_http_error(401, "Unauthorized")
    assert isinstance(err, MetrikaClientError)


@pytest.mark.asyncio
async def test_daily_quota_no_retry() -> None:
    client = MetrikaClient("token")
    response = MagicMock()
    response.status_code = 429
    response.text = '{"errors":[{"error_type":"quota_requests_by_uid"}]}'

    mock_http = AsyncMock()
    mock_http.request = AsyncMock(return_value=response)
    mock_cm = MagicMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_http)
    mock_cm.__aexit__ = AsyncMock(return_value=None)

    with patch("ssp_metrika.client.httpx.AsyncClient", return_value=mock_cm):
        with pytest.raises(MetrikaDailyQuotaExceeded):
            await client._request("GET", "/stat/v1/data")


@pytest.mark.asyncio
async def test_rate_limit_retries_then_raises() -> None:
    client = MetrikaClient("token")
    response = MagicMock()
    response.status_code = 429
    response.text = '{"errors":[{"error_type":"quota_parallel"}]}'

    mock_http = AsyncMock()
    mock_http.request = AsyncMock(return_value=response)
    mock_cm = MagicMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_http)
    mock_cm.__aexit__ = AsyncMock(return_value=None)

    with patch("ssp_metrika.client.httpx.AsyncClient", return_value=mock_cm):
        with patch("ssp_metrika.client.asyncio.sleep", new_callable=AsyncMock):
            with pytest.raises(MetrikaRateLimitError):
                await client._request("GET", "/stat/v1/data", max_retries=4)

    assert mock_http.request.await_count == 4


@pytest.mark.asyncio
async def test_server_error_retries_success() -> None:
    client = MetrikaClient("token")
    fail = MagicMock(status_code=500, text="error")
    ok = MagicMock(status_code=200, text='{"data":[]}')
    ok.json = MagicMock(return_value={"data": []})

    mock_http = AsyncMock()
    mock_http.request = AsyncMock(side_effect=[fail, ok])
    mock_cm = MagicMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_http)
    mock_cm.__aexit__ = AsyncMock(return_value=None)

    with patch("ssp_metrika.client.httpx.AsyncClient", return_value=mock_cm):
        with patch("ssp_metrika.client.asyncio.sleep", new_callable=AsyncMock):
            data = await client._request("GET", "/stat/v1/data")

    assert data == {"data": []}
    assert mock_http.request.await_count == 2


@pytest.mark.asyncio
async def test_401_fail_fast() -> None:
    client = MetrikaClient("token")
    response = MagicMock(status_code=401, text="Unauthorized")

    mock_http = AsyncMock()
    mock_http.request = AsyncMock(return_value=response)
    mock_cm = MagicMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_http)
    mock_cm.__aexit__ = AsyncMock(return_value=None)

    with patch("ssp_metrika.client.httpx.AsyncClient", return_value=mock_cm):
        with pytest.raises(MetrikaClientError):
            await client._request("GET", "/stat/v1/data")

    assert mock_http.request.await_count == 1
