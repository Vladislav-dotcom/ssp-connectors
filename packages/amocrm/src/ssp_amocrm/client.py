"""HTTP-клиент amoCRM / Kommo API v4 (без импорта БД)."""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)
DEFAULT_TIMEOUT = 120.0
PAGE_LIMIT_ENTITIES = 250
PAGE_LIMIT_EVENTS = 100
MAX_PAGES = 10_000
# Массовый GET /api/v4/leads/links — filter[entity_id][] (обязательный массив)
LINKS_BULK_ENTITY_BATCH = 50
_RETRYABLE_HTTP_ERRORS = (
    httpx.RemoteProtocolError,
    httpx.ReadError,
    httpx.ConnectError,
    httpx.WriteError,
    httpx.PoolTimeout,
    httpx.TimeoutException,
)
def embedded_list(payload: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """Извлекает список из ``_embedded[key]``."""
    if not isinstance(payload, dict):
        return []
    embedded = payload.get("_embedded")
    if not isinstance(embedded, dict):
        return []
    raw = embedded.get(key)
    if not isinstance(raw, list):
        return []
    return [x for x in raw if isinstance(x, dict)]
def unwrap_page(payload: Any, embedded_key: str) -> tuple[list[dict[str, Any]], bool]:
    """Возвращает (строки страницы, есть_ли_следующая)."""
    if not isinstance(payload, dict):
        return [], False
    rows = embedded_list(payload, embedded_key)
    links = payload.get("_links")
    has_next = isinstance(links, dict) and bool(links.get("next"))
    return rows, has_next
@dataclass(frozen=True)
class AmoCrmAccountConfig:
    account_key: str
    subdomain: str
    base_domain: str
    access_token: str
    @property
    def base_url(self) -> str:
        sub = self.subdomain.strip().removesuffix(f".{self.base_domain}")
        return f"https://{sub}.{self.base_domain}"
    @property
    def is_configured(self) -> bool:
        return bool(self.subdomain.strip() and self.access_token.strip())
class _RateLimiter:
    """Token bucket: средний ``rate`` req/s, кратковременный burst до ``burst``."""
    def __init__(self, rate: float, *, burst: float | None = None) -> None:
        self._rate = max(0.0, rate)
        self._burst = max(self._rate, burst if burst is not None else max(rate, 10.0))
        self._tokens = self._burst
        self._last_refill = time.monotonic()
        self._lock = asyncio.Lock()
    async def acquire(self, cost: float = 1.0) -> None:
        if self._rate <= 0:
            return
        async with self._lock:
            while True:
                now = time.monotonic()
                elapsed = now - self._last_refill
                if elapsed > 0:
                    self._tokens = min(
                        self._burst, self._tokens + elapsed * self._rate
                    )
                    self._last_refill = now
                if self._tokens >= cost:
                    self._tokens -= cost
                    return
                deficit = cost - self._tokens
                await asyncio.sleep(deficit / self._rate)
@dataclass(frozen=True)
class _PageResult:
    page: int
    chunk: list[dict[str, Any]]
    has_next: bool
class AmoCrmClient:
    """Асинхронный клиент API v4 с Bearer и пагинацией."""
    def __init__(
        self,
        account: AmoCrmAccountConfig,
        *,
        rps: float = 7.0,
        rate_burst: float = 10.0,
        pipeline_inflight: int = 3,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self.account = account
        self._limiter = _RateLimiter(rps, burst=rate_burst)
        self._pipeline_inflight = max(1, int(pipeline_inflight))
        self._timeout = timeout
    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.account.access_token.strip()}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
    def _url(self, path: str) -> str:
        p = path if path.startswith("/") else f"/{path}"
        return f"{self.account.base_url}{p}"
    async def request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | Sequence[tuple[str, Any]] | None = None,
        client: httpx.AsyncClient | None = None,
        max_retries: int = 5,
        rate_limit: bool = True,
    ) -> Any:
        own = client is None
        if client is None:
            client = httpx.AsyncClient(timeout=self._timeout)
        try:
            last_exc: Exception | None = None
            response: httpx.Response | None = None
            for attempt in range(max_retries):
                if rate_limit:
                    await self._limiter.acquire()
                try:
                    response = await client.request(
                        method,
                        self._url(path),
                        headers=self._headers(),
                        params=params,
                    )
                except _RETRYABLE_HTTP_ERRORS as exc:
                    last_exc = exc
                    if attempt < max_retries - 1:
                        wait = 2**attempt
                        logger.warning(
                            "amo API transport error %s %s (retry %d): %s",
                            method,
                            path,
                            attempt + 1,
                            exc,
                        )
                        await asyncio.sleep(wait)
                        continue
                    raise
                if response.status_code == 429 and attempt < max_retries - 1:
                    await asyncio.sleep(2**attempt)
                    continue
                response.raise_for_status()
                if response.status_code == 204 or not response.content:
                    return {}
                try:
                    return response.json()
                except ValueError:
                    logger.warning(
                        "amo API %s %s: не-JSON ответ (status=%s, len=%d)",
                        method,
                        path,
                        response.status_code,
                        len(response.content),
                    )
                    return {}
            if last_exc is not None:
                raise last_exc
            raise httpx.HTTPStatusError(
                "Too many 429 responses",
                request=response.request if response else None,
                response=response,
            )
        finally:
            if own:
                await client.aclose()
    async def _fetch_page(
        self,
        path: str,
        embedded_key: str,
        page: int,
        *,
        params: dict[str, Any] | None,
        limit: int,
        client: httpx.AsyncClient,
    ) -> _PageResult:
        q: dict[str, Any] = {"page": page, "limit": limit}
        if params:
            q.update(params)
        raw = await self.request_json("GET", path, params=q, client=client)
        chunk, has_next = unwrap_page(raw, embedded_key)
        return _PageResult(page=page, chunk=chunk, has_next=has_next)
    async def iter_paginated(
        self,
        path: str,
        embedded_key: str,
        *,
        params: dict[str, Any] | None = None,
        limit: int = PAGE_LIMIT_ENTITIES,
        client: httpx.AsyncClient | None = None,
        max_pages: int | None = None,
    ) -> AsyncIterator[list[dict[str, Any]]]:
        """Страницы по порядку; при ``pipeline_inflight`` > 1 — до N запросов в полёте."""
        if self._pipeline_inflight <= 1:
            async for chunk in self._iter_paginated_sequential(
                path,
                embedded_key,
                params=params,
                limit=limit,
                client=client,
                max_pages=max_pages,
            ):
                yield chunk
            return
        async for chunk in self._iter_paginated_pipelined(
            path,
            embedded_key,
            params=params,
            limit=limit,
            client=client,
            max_pages=max_pages,
        ):
            yield chunk
    async def _iter_paginated_sequential(
        self,
        path: str,
        embedded_key: str,
        *,
        params: dict[str, Any] | None = None,
        limit: int = PAGE_LIMIT_ENTITIES,
        client: httpx.AsyncClient | None = None,
        max_pages: int | None = None,
    ) -> AsyncIterator[list[dict[str, Any]]]:
        own = client is None
        if client is None:
            client = httpx.AsyncClient(timeout=self._timeout)
        page = 1
        total = 0
        page_cap = min(max_pages or MAX_PAGES, MAX_PAGES)
        try:
            while page <= page_cap:
                result = await self._fetch_page(
                    path, embedded_key, page, params=params, limit=limit, client=client
                )
                if not result.chunk:
                    break
                total += len(result.chunk)
                if page == 1 or page % 5 == 0:
                    logger.info(
                        "amo API %s: страница %d, всего %d строк",
                        path,
                        page,
                        total,
                    )
                yield result.chunk
                if not result.has_next:
                    break
                page += 1
        finally:
            if own:
                await client.aclose()
    async def _iter_paginated_pipelined(
        self,
        path: str,
        embedded_key: str,
        *,
        params: dict[str, Any] | None = None,
        limit: int = PAGE_LIMIT_ENTITIES,
        client: httpx.AsyncClient | None = None,
        max_pages: int | None = None,
    ) -> AsyncIterator[list[dict[str, Any]]]:
        """До ``pipeline_inflight`` страниц в полёте; отдаёт чанки строго по номеру страницы."""
        own = client is None
        if client is None:
            client = httpx.AsyncClient(timeout=self._timeout)
        inflight = self._pipeline_inflight
        pending: dict[int, asyncio.Task[_PageResult]] = {}
        next_page = 1
        next_yield = 1
        total = 0
        may_schedule = True
        page_cap = min(max_pages or MAX_PAGES, MAX_PAGES)

        def schedule(page_num: int) -> None:
            pending[page_num] = asyncio.create_task(
                self._fetch_page(
                    path,
                    embedded_key,
                    page_num,
                    params=params,
                    limit=limit,
                    client=client,
                )
            )

        def fill_pipeline() -> None:
            nonlocal next_page
            while may_schedule and len(pending) < inflight and next_page <= page_cap:
                schedule(next_page)
                next_page += 1

        try:
            fill_pipeline()
            while pending:
                fill_pipeline()
                if next_yield not in pending:
                    break
                result = await pending.pop(next_yield)
                if not result.chunk:
                    may_schedule = False
                    break
                total += len(result.chunk)
                if next_yield == 1 or next_yield % 5 == 0:
                    logger.info(
                        "amo API %s: страница %d (pipeline×%d), всего %d строк",
                        path,
                        next_yield,
                        inflight,
                        total,
                    )
                yield result.chunk
                may_schedule = result.has_next
                if not may_schedule:
                    for page_num, task in list(pending.items()):
                        if page_num > next_yield:
                            task.cancel()
                            pending.pop(page_num, None)
                next_yield += 1
        finally:
            for task in pending.values():
                task.cancel()
            if pending:
                await asyncio.gather(*pending.values(), return_exceptions=True)
            if own:
                await client.aclose()

    async def list_paginated(
        self,
        path: str,
        embedded_key: str,
        *,
        params: dict[str, Any] | None = None,
        limit: int = PAGE_LIMIT_ENTITIES,
        client: httpx.AsyncClient | None = None,
        max_pages: int | None = None,
    ) -> list[dict[str, Any]]:
        """Обходит страницы до отсутствия ``next``."""
        accumulated: list[dict[str, Any]] = []
        async for chunk in self.iter_paginated(
            path,
            embedded_key,
            params=params,
            limit=limit,
            client=client,
            max_pages=max_pages,
        ):
            accumulated.extend(chunk)
        return accumulated
    async def fetch_account(self, *, client: httpx.AsyncClient | None = None) -> dict[str, Any]:
        raw = await self.request_json("GET", "/api/v4/account", client=client)
        return raw if isinstance(raw, dict) else {}
    async def fetch_pipelines(
        self, *, client: httpx.AsyncClient | None = None
    ) -> list[dict[str, Any]]:
        return await self.list_paginated(
            "/api/v4/leads/pipelines",
            "pipelines",
            client=client,
        )
    async def fetch_users(self, *, client: httpx.AsyncClient | None = None) -> list[dict[str, Any]]:
        return await self.list_paginated(
            "/api/v4/users",
            "users",
            params={"with": "group"},
            client=client,
        )
    async def fetch_custom_fields(
        self,
        entity_type: str,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> list[dict[str, Any]]:
        return await self.list_paginated(
            f"/api/v4/{entity_type}/custom_fields",
            "custom_fields",
            client=client,
        )
    async def fetch_leads(
        self,
        *,
        updated_from: int | None = None,
        only_deleted: bool = False,
        client: httpx.AsyncClient | None = None,
        max_pages: int | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if updated_from is not None:
            params["filter[updated_at][from]"] = updated_from
        if only_deleted:
            params["with"] = "loss_reason,source"
            params["only_deleted"] = "true"
        else:
            params["with"] = "loss_reason,source"
        return await self.list_paginated(
            "/api/v4/leads",
            "leads",
            params=params,
            client=client,
            max_pages=max_pages,
        )
    async def fetch_contacts(
        self,
        *,
        updated_from: int | None = None,
        only_deleted: bool = False,
        client: httpx.AsyncClient | None = None,
        max_pages: int | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if updated_from is not None:
            params["filter[updated_at][from]"] = updated_from
        if only_deleted:
            params["only_deleted"] = "true"
        return await self.list_paginated(
            "/api/v4/contacts",
            "contacts",
            params=params,
            client=client,
            max_pages=max_pages,
        )
    async def fetch_companies(
        self,
        *,
        updated_from: int | None = None,
        only_deleted: bool = False,
        client: httpx.AsyncClient | None = None,
        max_pages: int | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if updated_from is not None:
            params["filter[updated_at][from]"] = updated_from
        if only_deleted:
            params["only_deleted"] = "true"
        return await self.list_paginated(
            "/api/v4/companies",
            "companies",
            params=params,
            client=client,
            max_pages=max_pages,
        )
    async def fetch_tasks(
        self,
        *,
        updated_from: int | None = None,
        only_deleted: bool = False,
        client: httpx.AsyncClient | None = None,
        max_pages: int | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if updated_from is not None:
            params["filter[updated_at][from]"] = updated_from
        if only_deleted:
            params["only_deleted"] = "true"
        return await self.list_paginated(
            "/api/v4/tasks",
            "tasks",
            params=params,
            client=client,
            max_pages=max_pages,
        )
    async def fetch_entity_links(
        self,
        entity_type: str,
        entity_id: int,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> list[dict[str, Any]]:
        """Связи одной сущности (редко; для ETL leads — ``fetch_leads_links_bulk``)."""
        path = f"/api/v4/{entity_type}/{entity_id}/links"
        raw = await self.request_json("GET", path, client=client)
        if isinstance(raw, dict):
            return embedded_list(raw, "links")
        return []
    async def fetch_leads_links_bulk(
        self,
        entity_ids: list[int],
        *,
        client: httpx.AsyncClient | None = None,
    ) -> list[dict[str, Any]]:
        """Массовый список связей: GET /api/v4/leads/links?filter[entity_id][]=…"""
        if not entity_ids:
            return []
        own = client is None
        if client is None:
            client = httpx.AsyncClient(timeout=self._timeout)
        path = "/api/v4/leads/links"
        accumulated: list[dict[str, Any]] = []
        total_batches = (len(entity_ids) + LINKS_BULK_ENTITY_BATCH - 1) // LINKS_BULK_ENTITY_BATCH
        try:
            for batch_no, start in enumerate(
                range(0, len(entity_ids), LINKS_BULK_ENTITY_BATCH), start=1
            ):
                chunk = entity_ids[start : start + LINKS_BULK_ENTITY_BATCH]
                base_params: list[tuple[str, Any]] = [
                    ("filter[entity_id][]", eid) for eid in chunk
                ]
                page = 1
                while page <= MAX_PAGES:
                    q: list[tuple[str, Any]] = [
                        *base_params,
                        ("page", page),
                        ("limit", PAGE_LIMIT_ENTITIES),
                    ]
                    raw = await self.request_json(
                        "GET", path, params=q, client=client
                    )
                    rows, has_next = unwrap_page(raw, "links")
                    if not rows:
                        break
                    accumulated.extend(rows)
                    if not has_next:
                        break
                    page += 1
                if batch_no == 1 or batch_no % 10 == 0 or batch_no == total_batches:
                    logger.info(
                        "amo API %s: пакет %d/%d (leads %d), всего связей %d",
                        path,
                        batch_no,
                        total_batches,
                        len(chunk),
                        len(accumulated),
                    )
            return accumulated
        finally:
            if own:
                await client.aclose()
    async def fetch_events(
        self,
        *,
        created_from: int | None = None,
        event_types: list[str] | None = None,
        exclude_types: list[str] | None = None,
        entity: str | None = None,
        client: httpx.AsyncClient | None = None,
        page_callback: Callable[[list[dict[str, Any]]], Awaitable[None]] | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if created_from is not None:
            params["filter[created_at][from]"] = created_from
        if entity:
            params["filter[entity]"] = entity
        if event_types:
            for i, t in enumerate(event_types):
                params[f"filter[type][{i}]"] = t
        exclude = set(exclude_types) if exclude_types else None
        path = "/api/v4/events"
        if page_callback is not None:
            async for chunk in self.iter_paginated(
                path,
                "events",
                params=params,
                limit=PAGE_LIMIT_EVENTS,
                client=client,
            ):
                if exclude:
                    chunk = [r for r in chunk if r.get("type") not in exclude]
                if chunk:
                    await page_callback(chunk)
            return []
        rows = await self.list_paginated(
            path,
            "events",
            params=params,
            limit=PAGE_LIMIT_EVENTS,
            client=client,
        )
        if exclude:
            rows = [r for r in rows if r.get("type") not in exclude]
        return rows
    async def fetch_notes(
        self,
        entity_type: str,
        *,
        created_from: int | None = None,
        note_types: tuple[str, ...] = ("call_in", "call_out"),
        client: httpx.AsyncClient | None = None,
        page_callback: Callable[[list[dict[str, Any]]], Awaitable[None]] | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if created_from is not None:
            params["filter[created_at][from]"] = created_from
        for i, nt in enumerate(note_types):
            params[f"filter[note_type][{i}]"] = nt
        path = f"/api/v4/{entity_type}/notes"
        if page_callback is not None:
            async for chunk in self.iter_paginated(
                path, "notes", params=params, client=client
            ):
                if chunk:
                    await page_callback(chunk)
            return []
        return await self.list_paginated(
            path, "notes", params=params, client=client
        )
