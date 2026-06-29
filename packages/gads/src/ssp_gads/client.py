"""HTTP-клиент Google Ads API (REST SearchStream + OAuth refresh)."""

from __future__ import annotations

import asyncio
import json
import logging
import random
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)

API_BASE_TEMPLATE = "https://googleads.googleapis.com/{version}"
TOKEN_URL = "https://oauth2.googleapis.com/token"
DEFAULT_TIMEOUT = 120.0
MAX_PARALLEL = 3
MAX_QUOTA_RETRIES = 5


class GadsApiError(Exception):
    """Ошибка ответа Google Ads API."""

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


class GadsAuthError(GadsApiError):
    """OAuth / permission errors."""


class GadsQuotaError(GadsApiError):
    """RESOURCE_EXHAUSTED — дневной лимит operations."""


@dataclass(frozen=True)
class GadsSearchStreamResult:
    """Результат SearchStream."""

    rows: list[dict[str, Any]]
    request_id: str | None


def classify_http_error(status: int, body: str) -> GadsApiError:
    """Классификация HTTP-ошибок API."""
    message = body[:500] if body else f"HTTP {status}"
    error_code = ""
    try:
        payload = json.loads(body) if body else {}
        err = payload.get("error") if isinstance(payload, dict) else {}
        if isinstance(err, dict):
            message = str(err.get("message") or message)
            error_code = str(err.get("status") or "")
            details = err.get("details") or []
            for detail in details:
                if not isinstance(detail, dict):
                    continue
                reason = str(detail.get("reason") or "")
                if "RESOURCE_EXHAUSTED" in reason or "QUOTA" in reason.upper():
                    return GadsQuotaError(message, http_status=status, error_code=reason)
                if reason in (
                    "ACCESS_TOKEN_SCOPE_INSUFFICIENT",
                    "OAUTH_TOKEN_INVALID",
                    "USER_PERMISSION_DENIED",
                ):
                    return GadsAuthError(message, http_status=status, error_code=reason)
    except json.JSONDecodeError:
        pass

    if status in (401, 403):
        return GadsAuthError(message, http_status=status, error_code=error_code)
    if status == 429:
        return GadsQuotaError(message, http_status=status, error_code=error_code)
    return GadsApiError(message, http_status=status, error_code=error_code)


def parse_search_stream_body(body: str) -> list[dict[str, Any]]:
    """Парсит JSON-ответ searchStream (массив batch или NDJSON)."""
    text = body.strip()
    if not text:
        return []
    rows: list[dict[str, Any]] = []
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            batch = json.loads(line)
            rows.extend(_extract_rows_from_batch(batch))
        return rows

    if isinstance(payload, list):
        for batch in payload:
            rows.extend(_extract_rows_from_batch(batch))
    elif isinstance(payload, dict):
        rows.extend(_extract_rows_from_batch(payload))
    return rows


def _extract_rows_from_batch(batch: Any) -> list[dict[str, Any]]:
    if not isinstance(batch, dict):
        return []
    results = batch.get("results")
    if not isinstance(results, list):
        return []
    out: list[dict[str, Any]] = []
    for item in results:
        if isinstance(item, dict):
            out.append(item)
    return out


class GadsClient:
    """REST Google Ads API: refresh token + SearchStream."""

    def __init__(
        self,
        *,
        developer_token: str,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        customer_id: str,
        login_customer_id: str = "",
        api_version: str = "v18",
    ) -> None:
        self._developer_token = developer_token.strip()
        self._client_id = client_id.strip()
        self._client_secret = client_secret.strip()
        self._refresh_token = refresh_token.strip()
        self._customer_id = customer_id.replace("-", "").strip()
        self._login_customer_id = login_customer_id.replace("-", "").strip()
        self._api_version = api_version.strip() or "v18"
        self._base_url = API_BASE_TEMPLATE.format(version=self._api_version)
        self._access_token: str | None = None
        self._parallel = asyncio.Semaphore(MAX_PARALLEL)
        self.last_request_id: str | None = None
        self.last_retry_after_sec: float = 0.0

    @staticmethod
    def _parse_retry_after(headers: httpx.Headers) -> float:
        raw = headers.get("retry-after") or headers.get("Retry-After")
        if raw is None:
            return 0.0
        try:
            return max(0.0, float(raw))
        except (TypeError, ValueError):
            return 0.0

    async def _refresh_access_token(self) -> str:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": self._refresh_token,
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                },
            )
        if resp.status_code >= 400:
            raise GadsAuthError(
                f"OAuth refresh failed: {resp.text[:300]}",
                http_status=resp.status_code,
            )
        data = resp.json()
        token = str(data.get("access_token") or "")
        if not token:
            raise GadsAuthError("OAuth refresh: empty access_token")
        self._access_token = token
        return token

    async def _get_access_token(self) -> str:
        if self._access_token:
            return self._access_token
        return await self._refresh_access_token()

    def _api_headers(self, access_token: str) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {access_token}",
            "developer-token": self._developer_token,
            "Content-Type": "application/json",
        }
        if self._login_customer_id:
            headers["login-customer-id"] = self._login_customer_id
        return headers

    async def search_stream(self, query: str) -> GadsSearchStreamResult:
        """POST googleAds:searchStream для customer_id с retry на RESOURCE_EXHAUSTED."""
        last_exc: GadsQuotaError | None = None
        for attempt in range(1, MAX_QUOTA_RETRIES + 1):
            try:
                return await self._search_stream_once(query, attempt=attempt)
            except GadsQuotaError as exc:
                last_exc = exc
                sleep_sec = self.last_retry_after_sec or min(60.0, 2.0**attempt)
                sleep_sec += random.uniform(0, 1)
                logger.warning(
                    "Google Ads quota exhausted attempt=%d/%d sleep=%.1fs customer=%s",
                    attempt,
                    MAX_QUOTA_RETRIES,
                    sleep_sec,
                    self._customer_id,
                )
                if attempt >= MAX_QUOTA_RETRIES:
                    raise
                await asyncio.sleep(sleep_sec)
        if last_exc:
            raise last_exc
        raise GadsApiError("searchStream failed without result")

    async def _search_stream_once(self, query: str, *, attempt: int = 1) -> GadsSearchStreamResult:
        """Один вызов searchStream."""
        access_token = await self._get_access_token()
        url = f"{self._base_url}/customers/{self._customer_id}/googleAds:searchStream"
        async with self._parallel:
            async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT) as client:
                resp = await client.post(
                    url,
                    headers=self._api_headers(access_token),
                    json={"query": query},
                )

        if resp.status_code == 401:
            self._access_token = None
            access_token = await self._refresh_access_token()
            async with self._parallel:
                async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT) as client:
                    resp = await client.post(
                        url,
                        headers=self._api_headers(access_token),
                        json={"query": query},
                    )

        self.last_retry_after_sec = self._parse_retry_after(resp.headers)

        if resp.status_code >= 400:
            raise classify_http_error(resp.status_code, resp.text)

        rows = parse_search_stream_body(resp.text)
        request_id = resp.headers.get("request-id")
        self.last_request_id = request_id
        logger.info(
            "Google Ads searchStream customer=%s attempt=%d rows=%d request_id=%s",
            self._customer_id,
            attempt,
            len(rows),
            request_id,
        )
        return GadsSearchStreamResult(rows=rows, request_id=request_id)

    async def list_accessible_customers(self) -> list[str]:
        """GET customers:listAccessibleCustomers — проверка OAuth."""
        access_token = await self._get_access_token()
        url = f"{self._base_url}/customers:listAccessibleCustomers"
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(url, headers=self._api_headers(access_token))
        if resp.status_code >= 400:
            raise classify_http_error(resp.status_code, resp.text)
        data = resp.json()
        names = data.get("resourceNames") or data.get("resource_names") or []
        ids: list[str] = []
        for name in names:
            if isinstance(name, str) and "/customers/" in name:
                ids.append(name.rsplit("/", 1)[-1])
        return ids

    async def ping_campaigns(self, *, limit: int = 3) -> GadsSearchStreamResult:
        """Минимальный GAQL для test-gads connection."""
        query = f"""
SELECT campaign.id, campaign.name, campaign.status
FROM campaign
WHERE campaign.status != 'REMOVED'
LIMIT {max(1, limit)}
""".strip()
        return await self.search_stream(query)
