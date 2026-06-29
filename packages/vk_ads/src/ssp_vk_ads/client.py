"""HTTP-клиент VK Ads / myTarget API v2."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import urllib.parse
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)

PROD_API_BASE = "https://ads.vk.com"
SANDBOX_API_BASE = "https://target-sandbox.my.com"

DEFAULT_TIMEOUT = 120.0
MAX_PARALLEL = 2
MAX_RETRIES = 4
OAUTH_SCOPE_READ_ADS = "read_ads"


class VkAdsApiError(Exception):
    """Ошибка ответа VK Ads API."""

    def __init__(
        self,
        message: str,
        *,
        http_status: int = 0,
        error_code: str = "",
    ) -> None:
        self.http_status = http_status
        self.error_code = error_code
        super().__init__(message)


class VkAdsAuthError(VkAdsApiError):
    """401 — невалидный или истёкший токен."""


class VkAdsRateLimitError(VkAdsApiError):
    """429 — превышен лимит запросов."""


@dataclass(frozen=True)
class VkAdsTokenResponse:
    """Ответ OAuth token endpoint."""

    access_token: str
    refresh_token: str | None
    expires_in: int
    token_type: str = "bearer"
    scope: str | list[str] | None = None


def classify_http_error(status: int, body: str) -> VkAdsApiError:
    """Классификация HTTP-ошибок."""
    message = body[:500] if body else f"HTTP {status}"
    error_code = ""
    try:
        payload = json.loads(body) if body else {}
        if isinstance(payload, dict):
            err = payload.get("error")
            if isinstance(err, dict):
                error_code = str(err.get("code") or "")
                message = str(err.get("message") or message)
            elif isinstance(err, str):
                error_code = err
                message = str(payload.get("error_description") or message)
            code = payload.get("code")
            if code and not error_code:
                error_code = str(code)
                message = str(payload.get("message") or message)
    except json.JSONDecodeError:
        pass

    if status == 401 or error_code in (
        "invalid_token",
        "expired_token",
        "revoked_token",
        "invalid_client",
        "invalid_user",
    ):
        return VkAdsAuthError(message, http_status=status, error_code=error_code)
    if status == 429:
        return VkAdsRateLimitError(message, http_status=status, error_code=error_code)
    return VkAdsApiError(message, http_status=status, error_code=error_code)


def api_base_url(*, sandbox: bool = False) -> str:
    return SANDBOX_API_BASE if sandbox else PROD_API_BASE


def build_oauth_authorize_url(
    *,
    client_id: str,
    redirect_uri: str,
    state: str = "ssp_vk_ads_oauth",
    scope: str = OAUTH_SCOPE_READ_ADS,
    sandbox: bool = False,
) -> str:
    """URL Authorization Code Grant."""
    params = {
        "response_type": "code",
        "client_id": client_id.strip(),
        "state": state,
        "scope": scope,
    }
    if redirect_uri.strip():
        params["redirect_uri"] = redirect_uri.strip()
    base = api_base_url(sandbox=sandbox)
    return f"{base}/oauth2/authorize?{urllib.parse.urlencode(params)}"


async def exchange_authorization_code(
    *,
    client_id: str,
    client_secret: str,
    code: str,
    api_base: str = PROD_API_BASE,
    permanent: bool = True,
) -> VkAdsTokenResponse:
    """Обмен code → access_token (+ refresh_token)."""
    data: dict[str, str] = {
        "grant_type": "authorization_code",
        "code": code.strip(),
        "client_id": client_id.strip(),
        "client_secret": client_secret.strip(),
    }
    if permanent:
        data["permanent"] = "true"
    return await _post_token(data, api_base=api_base)


async def refresh_access_token(
    *,
    client_id: str,
    client_secret: str,
    refresh_token: str,
    api_base: str = PROD_API_BASE,
    permanent: bool = True,
) -> VkAdsTokenResponse:
    """Обновление access_token по refresh_token."""
    data: dict[str, str] = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token.strip(),
        "client_id": client_id.strip(),
        "client_secret": client_secret.strip(),
    }
    if permanent:
        data["permanent"] = "true"
    return await _post_token(data, api_base=api_base)


async def _post_token(data: dict[str, str], *, api_base: str) -> VkAdsTokenResponse:
    url = f"{api_base.rstrip('/')}/api/v2/oauth2/token.json"
    async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT) as client:
        resp = await client.post(
            url,
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    if resp.status_code >= 400:
        raise classify_http_error(resp.status_code, resp.text)
    payload = resp.json()
    if not isinstance(payload, dict):
        raise VkAdsApiError("Invalid token response", http_status=resp.status_code)
    access = str(payload.get("access_token") or "").strip()
    if not access:
        raise VkAdsApiError("Empty access_token in response", http_status=resp.status_code)
    refresh = payload.get("refresh_token")
    return VkAdsTokenResponse(
        access_token=access,
        refresh_token=str(refresh).strip() if refresh else None,
        expires_in=int(payload.get("expires_in") or 0),
        token_type=str(payload.get("token_type") or "bearer"),
        scope=payload.get("scope"),
    )


class VkAdsClient:
    """Клиент OAuth + REST API v2."""

    def __init__(
        self,
        access_token: str,
        *,
        refresh_token: str = "",
        client_id: str = "",
        client_secret: str = "",
        sandbox: bool = False,
        on_token_updated: Any | None = None,
    ) -> None:
        self._access_token = access_token.strip()
        self._refresh_token = refresh_token.strip()
        self._client_id = client_id.strip()
        self._client_secret = client_secret.strip()
        self._api_base = SANDBOX_API_BASE if sandbox else PROD_API_BASE
        self._on_token_updated = on_token_updated
        self._parallel = asyncio.Semaphore(MAX_PARALLEL)
        self._token_lock = asyncio.Lock()

    @property
    def access_token(self) -> str:
        return self._access_token

    @property
    def refresh_token(self) -> str:
        return self._refresh_token

    def _auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._access_token}",
            "Accept": "application/json",
        }

    async def _update_tokens(self, token_resp: VkAdsTokenResponse) -> None:
        self._access_token = token_resp.access_token
        if token_resp.refresh_token:
            self._refresh_token = token_resp.refresh_token
        if self._on_token_updated:
            await self._on_token_updated(token_resp)

    async def _try_refresh_token(self) -> bool:
        if not self._refresh_token or not self._client_id or not self._client_secret:
            return False
        async with self._token_lock:
            try:
                token_resp = await refresh_access_token(
                    client_id=self._client_id,
                    client_secret=self._client_secret,
                    refresh_token=self._refresh_token,
                    api_base=self._api_base,
                )
            except VkAdsApiError:
                logger.exception("VK Ads token refresh failed")
                return False
            await self._update_tokens(token_resp)
            return True

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        retry_auth: bool = True,
    ) -> dict[str, Any]:
        url = f"{self._api_base.rstrip('/')}{path}"
        last_exc: Exception | None = None

        for attempt in range(MAX_RETRIES):
            async with self._parallel:
                try:
                    async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT) as client:
                        resp = await client.request(
                            method,
                            url,
                            params=params,
                            headers=self._auth_headers(),
                        )
                except httpx.TransportError as exc:
                    last_exc = exc
                    await asyncio.sleep(min(2**attempt + random.random(), 30))
                    continue

            if resp.status_code == 401 and retry_auth:
                err = classify_http_error(resp.status_code, resp.text)
                if isinstance(err, VkAdsAuthError) and err.error_code == "expired_token":
                    if await self._try_refresh_token():
                        retry_auth = False
                        continue
                raise err

            if resp.status_code == 429:
                wait = min(2**attempt + random.random() * 2, 60)
                logger.warning("VK Ads 429, retry in %.1fs", wait)
                await asyncio.sleep(wait)
                continue

            if resp.status_code >= 500:
                await asyncio.sleep(min(2**attempt + random.random(), 30))
                continue

            if resp.status_code >= 400:
                raise classify_http_error(resp.status_code, resp.text)

            try:
                data = resp.json()
            except json.JSONDecodeError as exc:
                raise VkAdsApiError("Invalid JSON response", http_status=resp.status_code) from exc

            if not isinstance(data, dict):
                raise VkAdsApiError("Expected JSON object", http_status=resp.status_code)
            return data

        if last_exc:
            raise VkAdsApiError(str(last_exc)) from last_exc
        raise VkAdsApiError("Max retries exceeded")

    async def ping_ad_plans(self, *, limit: int = 1) -> dict[str, Any]:
        """Проверка соединения."""
        return await self._request(
            "GET",
            "/api/v2/ad_plans.json",
            params={"limit": limit},
        )

    async def list_resource(
        self,
        resource: str,
        *,
        fields: list[str] | None = None,
        extra_params: dict[str, Any] | None = None,
        page_limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Пагинация GET /api/v2/{resource}.json."""
        items: list[dict[str, Any]] = []
        offset = 0
        limit = min(max(1, page_limit), 50)

        while True:
            params: dict[str, Any] = {"limit": limit, "offset": offset}
            if fields:
                params["fields"] = ",".join(fields)
            if extra_params:
                params.update(extra_params)

            data = await self._request("GET", f"/api/v2/{resource}.json", params=params)
            batch = data.get("items")
            if isinstance(batch, list):
                items.extend(x for x in batch if isinstance(x, dict))

            total = data.get("count")
            if not isinstance(batch, list) or len(batch) < limit:
                break
            if isinstance(total, int) and offset + limit >= total:
                break
            offset += limit

        return items

    async def fetch_banner_stats_day(
        self,
        *,
        banner_ids: list[int],
        date_from: str,
        date_to: str,
        metrics: str = "base",
        attribution: str = "impression",
    ) -> dict[str, Any]:
        """GET /api/v2/statistics/banners/day.json."""
        if not banner_ids:
            return {"items": []}
        id_param = ",".join(str(i) for i in banner_ids)
        params = {
            "date_from": date_from,
            "date_to": date_to,
            "id": id_param,
            "metrics": metrics,
            "attribution": attribution,
        }
        return await self._request(
            "GET",
            "/api/v2/statistics/banners/day.json",
            params=params,
        )
