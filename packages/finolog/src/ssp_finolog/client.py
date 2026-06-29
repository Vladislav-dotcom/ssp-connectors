"""HTTP-клиент Finolog API (без импорта БД — для CLI и лёгких тестов)."""

from __future__ import annotations

from typing import Any

import httpx

DEFAULT_TIMEOUT = 60.0
PAGE_LIMIT = 500


def as_list(payload: Any) -> list[dict[str, Any]]:
    """Приводит тело ответа Finolog к списку объектов (dict)."""
    if payload is None:
        return []
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for key in ("result", "data", "items", "rows", "records"):
            inner = payload.get(key)
            if isinstance(inner, list):
                return [x for x in inner if isinstance(x, dict)]
        if "id" in payload:
            return [payload]
    return []


def unwrap_json_body(data: Any) -> Any:
    """Снимает обёртку JSON с полем ``result`` (типичный ответ Finolog)."""
    if isinstance(data, dict) and "result" in data:
        return data.get("result")
    return data


class FinologClient:
    """Асинхронный клиент Finolog API (заголовок Api-Token)."""

    def __init__(
        self,
        *,
        api_url: str,
        api_token: str,
        biz_id: str,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._base = api_url.rstrip("/")
        self._token = api_token.strip()
        self._biz_id = biz_id.strip()
        self._timeout = timeout

    @property
    def biz_id(self) -> str:
        return self._biz_id

    def _headers(self) -> dict[str, str]:
        return {
            "Api-Token": self._token,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def _url(self, path: str) -> str:
        p = path if path.startswith("/") else f"/{path}"
        return f"{self._base}{p}"

    async def request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> Any:
        """Выполняет запрос и возвращает распарсенный JSON."""
        own_client = client is None
        if client is None:
            client = httpx.AsyncClient(timeout=self._timeout)
        try:
            response = await client.request(
                method,
                self._url(path),
                headers=self._headers(),
                params=params,
            )
            response.raise_for_status()
            return response.json()
        finally:
            if own_client:
                await client.aclose()

    async def fetch_list(
        self,
        path: str,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> list[dict[str, Any]]:
        """Один GET списка без query (часто полный список за один запрос)."""
        raw = await self.request_json("GET", path, client=client)
        return as_list(unwrap_json_body(raw))

    async def list_all_pages(
        self,
        path: str,
        *,
        client: httpx.AsyncClient | None = None,
        extra_params: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Пагинация page/limit до пустой страницы (макс. 50 стр.)."""
        own_client = client is None
        if client is None:
            client = httpx.AsyncClient(timeout=self._timeout)
        accumulated: list[dict[str, Any]] = []
        page = 1
        max_pages = 500
        try:
            while page <= max_pages:
                params: dict[str, Any] = {"page": page, "limit": PAGE_LIMIT}
                if extra_params:
                    params.update(extra_params)
                raw = await self.request_json(
                    "GET",
                    path,
                    params=params,
                    client=client,
                )
                body = unwrap_json_body(raw)
                chunk = as_list(body)
                if not chunk:
                    break
                accumulated.extend(chunk)
                page += 1
            return accumulated
        finally:
            if own_client:
                await client.aclose()

    async def fetch_snapshot(
        self,
        *,
        max_contractors_for_debts: int = 50,
        client: httpx.AsyncClient | None = None,
    ) -> dict[str, Any]:
        """Один проход по основным сущностям Finolog для бизнеса."""
        own_client = client is None
        if client is None:
            client = httpx.AsyncClient(timeout=self._timeout)
        try:
            biz = self._biz_id
            currencies_raw = await self.request_json(
                "GET", "/currency", client=client
            )
            currencies = as_list(unwrap_json_body(currencies_raw))

            accounts = await self.fetch_list(f"/biz/{biz}/account", client=client)
            categories = await self.list_all_pages(
                f"/biz/{biz}/category", client=client
            )
            transactions = await self.list_all_pages(
                f"/biz/{biz}/transaction", client=client
            )
            contractors = await self.fetch_list(f"/biz/{biz}/contractor", client=client)
            orders = await self.list_all_pages(
                f"/biz/{biz}/orders/order", client=client
            )

            debts_flat: list[dict[str, Any]] = []
            for c in contractors[: max(0, max_contractors_for_debts)]:
                cid = c.get("id")
                if cid is None:
                    continue
                try:
                    d_raw = await self.request_json(
                        "GET",
                        f"/biz/{biz}/contractor/{cid}/debt",
                        client=client,
                    )
                    d_body = unwrap_json_body(d_raw)
                    for row in as_list(d_body):
                        row = {**row, "contractor_id": cid}
                        debts_flat.append(row)
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code == 404:
                        continue
                    raise

            return {
                "currencies": currencies,
                "accounts": accounts,
                "categories": categories,
                "transactions": transactions,
                "contractors": contractors,
                "orders": orders,
                "debts": debts_flat,
            }
        finally:
            if own_client:
                await client.aclose()
