"""HTTP-клиент LinkedIn Marketing API (REST + OAuth)."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import urllib.parse
from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx

from ssp_linkedin.reports import (
    ANALYTICS_METRIC_FIELDS,
    ANALYTICS_PIVOT_CREATIVE,
    ANALYTICS_TIME_GRANULARITY_DAILY,
    format_date_range,
    sponsored_account_urn,
)

logger = logging.getLogger(__name__)

API_BASE = "https://api.linkedin.com/rest"
OAUTH_TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
OAUTH_AUTH_URL = "https://www.linkedin.com/oauth/v2/authorization"
DEFAULT_TIMEOUT = 120.0
MAX_PARALLEL = 2
OAUTH_SCOPES = ("r_ads", "r_ads_reporting")


class LinkedInApiError(Exception):
    """Ошибка ответа LinkedIn API."""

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


class LinkedInAuthError(LinkedInApiError):
    """401/403 — невалидный token или нет доступа."""


class LinkedInRateLimitError(LinkedInApiError):
    """429 — throttling."""


@dataclass(frozen=True)
class LinkedInTokenResponse:
    """Ответ OAuth token endpoint."""

    access_token: str
    expires_in: int
    refresh_token: str | None = None
    refresh_token_expires_in: int | None = None
    scope: str = ""


@dataclass(frozen=True)
class LinkedInRateLimit:
    """X-RateLimit-* headers."""

    limit: int
    remaining: int
    reset: int = 0


@dataclass(frozen=True)
class LinkedInSearchPage:
    """Страница search API."""

    elements: list[dict[str, Any]]
    next_page_token: str | None


def classify_http_error(status: int, body: str) -> LinkedInApiError:
    """Классификация HTTP-ошибок API."""
    message = body[:500] if body else f"HTTP {status}"
    error_code = ""
    try:
        payload = json.loads(body) if body else {}
        if isinstance(payload, dict):
            err = payload.get("message") or payload.get("error_description")
            if err:
                message = str(err)
            code = payload.get("code") or payload.get("serviceErrorCode")
            if code is not None:
                error_code = str(code)
            status_field = payload.get("status")
            if status_field is not None:
                error_code = str(status_field)
    except json.JSONDecodeError:
        pass

    if status in (401, 403):
        return LinkedInAuthError(message, http_status=status, error_code=error_code)
    if status == 429:
        return LinkedInRateLimitError(message, http_status=status, error_code=error_code)
    return LinkedInApiError(message, http_status=status, error_code=error_code)


def build_oauth_authorize_url(
    *,
    client_id: str,
    redirect_uri: str,
    state: str = "ssp_linkedin_oauth",
) -> str:
    """URL для 3-legged OAuth."""
    params = {
        "response_type": "code",
        "client_id": client_id.strip(),
        "redirect_uri": redirect_uri.strip(),
        "state": state,
        "scope": " ".join(OAUTH_SCOPES),
    }
    return f"{OAUTH_AUTH_URL}?{urllib.parse.urlencode(params)}"


async def exchange_authorization_code(
    *,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    code: str,
) -> LinkedInTokenResponse:
    """Обмен authorization code на access + refresh token."""
    data = {
        "grant_type": "authorization_code",
        "code": code.strip(),
        "client_id": client_id.strip(),
        "client_secret": client_secret.strip(),
        "redirect_uri": redirect_uri.strip(),
    }
    return await _post_token(data)


async def refresh_access_token(
    *,
    client_id: str,
    client_secret: str,
    refresh_token: str,
) -> LinkedInTokenResponse:
    """Refresh programmatic access token."""
    data = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token.strip(),
        "client_id": client_id.strip(),
        "client_secret": client_secret.strip(),
    }
    return await _post_token(data)


async def _post_token(data: dict[str, str]) -> LinkedInTokenResponse:
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            OAUTH_TOKEN_URL,
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    if resp.status_code >= 400:
        raise classify_http_error(resp.status_code, resp.text)
    payload = resp.json()
    if not isinstance(payload, dict):
        raise LinkedInApiError("Invalid token response")
    access = str(payload.get("access_token") or "").strip()
    if not access:
        raise LinkedInApiError("Empty access_token in response")
    refresh = payload.get("refresh_token")
    return LinkedInTokenResponse(
        access_token=access,
        expires_in=int(payload.get("expires_in") or 0),
        refresh_token=str(refresh).strip() if refresh else None,
        refresh_token_expires_in=int(payload["refresh_token_expires_in"])
        if payload.get("refresh_token_expires_in") is not None
        else None,
        scope=str(payload.get("scope") or ""),
    )


class LinkedInClient:
    """REST Marketing API client."""

    def __init__(
        self,
        access_token: str,
        *,
        api_version: str = "202605",
        client_id: str = "",
        client_secret: str = "",
        refresh_token: str = "",
        on_token_refreshed: Any | None = None,
    ) -> None:
        self._access_token = access_token.strip()
        self._api_version = (api_version or "202605").strip()
        self._client_id = client_id.strip()
        self._client_secret = client_secret.strip()
        self._refresh_token = refresh_token.strip()
        self._on_token_refreshed = on_token_refreshed
        self._parallel = asyncio.Semaphore(MAX_PARALLEL)
        self.last_rate_limit: LinkedInRateLimit | None = None

    @staticmethod
    def _parse_rate_limit_headers(headers: httpx.Headers) -> LinkedInRateLimit | None:
        limit_raw = headers.get("X-RateLimit-Limit") or headers.get("x-ratelimit-limit")
        remaining_raw = headers.get("X-RateLimit-Remaining") or headers.get("x-ratelimit-remaining")
        if limit_raw is None or remaining_raw is None:
            return None
        try:
            return LinkedInRateLimit(
                limit=int(limit_raw),
                remaining=int(remaining_raw),
                reset=int(headers.get("X-RateLimit-Reset") or headers.get("x-ratelimit-reset") or 0),
            )
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _parse_retry_after(headers: httpx.Headers) -> float:
        raw = headers.get("Retry-After") or headers.get("retry-after")
        if raw is None:
            return 0.0
        try:
            return max(0.0, float(raw))
        except (TypeError, ValueError):
            return 0.0

    @property
    def access_token(self) -> str:
        return self._access_token

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._access_token}",
            "LinkedIn-Version": self._api_version,
            "X-Restli-Protocol-Version": "2.0.0",
        }

    async def refresh_token_if_configured(self) -> bool:
        """Обновляет access token через refresh_token. True если обновлён."""
        if not self._refresh_token or not self._client_id or not self._client_secret:
            return False
        result = await refresh_access_token(
            client_id=self._client_id,
            client_secret=self._client_secret,
            refresh_token=self._refresh_token,
        )
        self._access_token = result.access_token
        if result.refresh_token:
            self._refresh_token = result.refresh_token
        if self._on_token_refreshed:
            self._on_token_refreshed(result)
        logger.info("LinkedIn: access token refreshed (expires_in=%s)", result.expires_in)
        return True

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        retry_auth: bool = True,
    ) -> dict[str, Any]:
        url = f"{API_BASE}/{path.lstrip('/')}"
        rate_attempts = 0
        while True:
            await self._maybe_sleep_for_rate_limit()
            async with self._parallel:
                async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT) as client:
                    resp = await client.request(
                        method,
                        url,
                        params=params,
                        headers=self._headers(),
                    )
            rl = self._parse_rate_limit_headers(resp.headers)
            if rl:
                self.last_rate_limit = rl

            if resp.status_code == 401 and retry_auth:
                if await self.refresh_token_if_configured():
                    return await self._request(
                        method,
                        path,
                        params=params,
                        retry_auth=False,
                    )
            if resp.status_code == 429:
                rate_attempts += 1
                retry_after = self._parse_retry_after(resp.headers)
                sleep_sec = retry_after or min(60.0, 2.0**rate_attempts) + random.uniform(0, 1)
                logger.warning(
                    "LinkedIn rate limit 429 attempt=%d sleep=%.1fs path=%s",
                    rate_attempts,
                    sleep_sec,
                    path,
                )
                if rate_attempts >= 5:
                    raise classify_http_error(resp.status_code, resp.text)
                await asyncio.sleep(sleep_sec)
                continue
            if resp.status_code >= 400:
                raise classify_http_error(resp.status_code, resp.text)
            if not resp.content:
                return {}
            payload = resp.json()
            return payload if isinstance(payload, dict) else {"elements": payload}

    async def _maybe_sleep_for_rate_limit(self) -> None:
        rl = self.last_rate_limit
        if rl is None or rl.limit <= 0:
            return
        if rl.remaining <= max(1, rl.limit // 10):
            wait = 5.0 + random.uniform(0, 2)
            logger.info(
                "LinkedIn preventive sleep %.1fs remaining=%d/%d",
                wait,
                rl.remaining,
                rl.limit,
            )
            await asyncio.sleep(wait)

    async def _search_all(
        self,
        path: str,
        *,
        extra_params: dict[str, str] | None = None,
        page_size: int = 100,
    ) -> list[dict[str, Any]]:
        """Cursor pagination для q=search endpoints."""
        elements: list[dict[str, Any]] = []
        page_token: str | None = None
        page = 0
        while True:
            page += 1
            params: dict[str, str] = {
                "q": "search",
                "search.test": "false",
                "pageSize": str(min(page_size, 1000)),
            }
            if extra_params:
                params.update(extra_params)
            if page_token:
                params["pageToken"] = page_token
            payload = await self._request("GET", path, params=params)
            batch = payload.get("elements")
            batch_count = 0
            if isinstance(batch, list):
                for item in batch:
                    if isinstance(item, dict):
                        elements.append(item)
                        batch_count += 1
            logger.info(
                "LinkedIn paginate %s page=%d batch=%d total=%d",
                path,
                page,
                batch_count,
                len(elements),
            )
            meta = payload.get("metadata")
            next_token = None
            if isinstance(meta, dict):
                next_token = meta.get("nextPageToken")
            if not next_token:
                paging = payload.get("paging")
                if isinstance(paging, dict):
                    links = paging.get("links") or []
                    for link in links:
                        if (
                            isinstance(link, dict)
                            and link.get("rel") == "next"
                            and link.get("href")
                        ):
                            href = str(link["href"])
                            parsed = urllib.parse.urlparse(href)
                            qs = urllib.parse.parse_qs(parsed.query)
                            tokens = qs.get("pageToken") or qs.get("start")
                            if tokens:
                                next_token = tokens[0]
                            break
            if not next_token:
                break
            page_token = str(next_token)
        return elements

    async def search_ad_accounts(self) -> list[dict[str, Any]]:
        """Все non-test ad accounts доступные токену."""
        return await self._search_all("adAccounts")

    async def search_campaign_groups(self, account_id: int) -> list[dict[str, Any]]:
        return await self._search_all(
            f"adAccounts/{account_id}/adCampaignGroups",
        )

    async def search_campaigns(self, account_id: int) -> list[dict[str, Any]]:
        return await self._search_all(
            f"adAccounts/{account_id}/adCampaigns",
        )

    async def search_creatives(self, account_id: int) -> list[dict[str, Any]]:
        return await self._search_all(
            f"adAccounts/{account_id}/creatives",
        )

    async def fetch_creative_analytics(
        self,
        account_id: int,
        date_from: date,
        date_to: date,
    ) -> list[dict[str, Any]]:
        """adAnalytics q=analytics pivot=CREATIVE DAILY."""
        fields = ",".join(ANALYTICS_METRIC_FIELDS)
        account_urn = sponsored_account_urn(account_id)
        params = {
            "q": "analytics",
            "pivot": ANALYTICS_PIVOT_CREATIVE,
            "timeGranularity": ANALYTICS_TIME_GRANULARITY_DAILY,
            "dateRange": format_date_range(date_from, date_to),
            "accounts": f"List({urllib.parse.quote(account_urn, safe='')})",
            "fields": fields,
        }
        payload = await self._request("GET", "adAnalytics", params=params)
        elements = payload.get("elements")
        if not isinstance(elements, list):
            return []
        return [el for el in elements if isinstance(el, dict)]
