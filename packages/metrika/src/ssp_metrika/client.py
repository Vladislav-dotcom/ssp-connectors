"""HTTP-клиент API Яндекс.Метрики (Reports + Management)."""

from __future__ import annotations

import asyncio
import logging
import random
from collections import deque
from datetime import UTC, datetime
from typing import Any

import httpx

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://api-metrika.yandex.net"
DEFAULT_TIMEOUT = 60.0
MAX_REQUESTS_PER_5MIN = 180
MAX_PARALLEL = 2
RETRY_STATUS = frozenset({420, 429, 500, 502, 503, 504})
MAX_PAGES_PER_CHUNK = 10


class MetrikaApiError(Exception):
    """Ошибка ответа API Метрики."""

    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        super().__init__(message)


class MetrikaDailyQuotaExceeded(MetrikaApiError):
    """429 quota_requests_by_uid — суточный лимит, retry бесполезен."""


class MetrikaRateLimitError(MetrikaApiError):
    """429 прочие — 5-min / parallel limit, можно retry."""


class MetrikaServerError(MetrikaApiError):
    """5xx — временная ошибка сервера."""


class MetrikaClientError(MetrikaApiError):
    """4xx (кроме rate limit) — fail fast."""


def classify_http_error(status_code: int, body: str) -> MetrikaApiError:
    """Классификация HTTP-ошибки Метрики."""
    snippet = body[:500]
    if status_code == 429:
        if "quota_requests_by_uid" in body:
            return MetrikaDailyQuotaExceeded(status_code, snippet)
        return MetrikaRateLimitError(status_code, snippet)
    if status_code == 420:
        return MetrikaRateLimitError(status_code, snippet)
    if status_code >= 500:
        return MetrikaServerError(status_code, snippet)
    if status_code in (400, 401, 403, 404):
        return MetrikaClientError(status_code, snippet)
    return MetrikaApiError(status_code, snippet)


class MetrikaRateLimiter:
    """Ограничение параллелизма и ~180 запросов / 5 мин на user."""

    def __init__(self) -> None:
        self._parallel = asyncio.Semaphore(MAX_PARALLEL)
        self._timestamps: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._parallel:
            while True:
                async with self._lock:
                    now = datetime.now(UTC).timestamp()
                    while self._timestamps and now - self._timestamps[0] > 300:
                        self._timestamps.popleft()
                    if len(self._timestamps) < MAX_REQUESTS_PER_5MIN:
                        self._timestamps.append(now)
                        return
                    wait_until = self._timestamps[0] + 300 - now
                await asyncio.sleep(max(wait_until, 0.5))


class MetrikaClient:
    """Клиент OAuth + stat/management API."""

    def __init__(
        self,
        oauth_token: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timezone: str = "Europe/Moscow",
    ) -> None:
        self._token = oauth_token.strip()
        self._base_url = base_url.rstrip("/")
        self._timezone = timezone
        self._limiter = MetrikaRateLimiter()

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"OAuth {self._token}",
            "Content-Type": "application/x-yametrika+json",
        }

    @staticmethod
    def _backoff_delay(attempt: int) -> float:
        return min(60.0, 2.0**attempt) + random.uniform(0, 1)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        max_retries: int = 4,
    ) -> dict[str, Any]:
        url = f"{self._base_url}{path}"
        last_error: Exception | None = None
        for attempt in range(max_retries):
            await self._limiter.acquire()
            try:
                async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT) as client:
                    response = await client.request(
                        method,
                        url,
                        headers=self._headers(),
                        params=params,
                    )
                body = response.text[:500]
                if response.status_code in RETRY_STATUS:
                    err = classify_http_error(response.status_code, body)
                    if isinstance(err, MetrikaDailyQuotaExceeded):
                        raise err
                    if isinstance(err, MetrikaClientError):
                        raise err
                    if attempt < max_retries - 1:
                        delay = self._backoff_delay(attempt)
                        logger.warning(
                            "Metrika HTTP %s, retry %s/%s через %.1fs",
                            response.status_code,
                            attempt + 1,
                            max_retries,
                            delay,
                        )
                        await asyncio.sleep(delay)
                        continue
                    raise err
                if response.status_code >= 400:
                    raise classify_http_error(response.status_code, body)
                return response.json()
            except MetrikaDailyQuotaExceeded:
                raise
            except MetrikaClientError:
                raise
            except (httpx.HTTPError, MetrikaApiError) as exc:
                last_error = exc
                if isinstance(exc, MetrikaApiError) and not isinstance(
                    exc, (MetrikaRateLimitError, MetrikaServerError)
                ):
                    raise
                if attempt < max_retries - 1:
                    delay = self._backoff_delay(attempt)
                    await asyncio.sleep(delay)
                    continue
                raise
        if last_error:
            raise last_error
        raise MetrikaApiError(0, "неизвестная ошибка запроса")

    async def get_counter(self, counter_id: int) -> dict[str, Any]:
        data = await self._request("GET", f"/management/v1/counter/{counter_id}")
        counter = data.get("counter")
        if not isinstance(counter, dict):
            raise MetrikaApiError(0, "counter не найден в ответе")
        return counter

    async def get_goals(self, counter_id: int) -> list[dict[str, Any]]:
        data = await self._request("GET", f"/management/v1/counter/{counter_id}/goals")
        goals = data.get("goals")
        if not isinstance(goals, list):
            return []
        return [g for g in goals if isinstance(g, dict)]

    async def get_stat_bytime(
        self,
        counter_id: int,
        *,
        date1: str,
        date2: str,
        metrics: str,
        dimensions: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "ids": counter_id,
            "date1": date1,
            "date2": date2,
            "metrics": metrics,
            "timezone": self._timezone,
        }
        if dimensions:
            params["dimensions"] = dimensions
        return await self._request("GET", "/stat/v1/data/bytime", params=params)

    async def get_stat_data(
        self,
        counter_id: int,
        *,
        date1: str,
        date2: str,
        metrics: str,
        dimensions: str,
        limit: int = 10_000,
        offset: int = 1,
        include_undefined: bool = True,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "ids": counter_id,
            "date1": date1,
            "date2": date2,
            "metrics": metrics,
            "dimensions": dimensions,
            "limit": limit,
            "offset": offset,
            "timezone": self._timezone,
        }
        if include_undefined:
            params["include_undefined"] = "yes"
        return await self._request("GET", "/stat/v1/data", params=params)
