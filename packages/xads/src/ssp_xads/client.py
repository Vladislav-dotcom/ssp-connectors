"""HTTP-клиент X Ads API (OAuth 1.0a)."""

from __future__ import annotations

import asyncio
import gzip
import json
import logging
import random
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx
from oauthlib.oauth1 import Client as OAuth1Client

from ssp_xads.reports import (
    STATS_ENTITY,
    STATS_GRANULARITY,
    STATS_METRIC_GROUPS,
    STATS_PLACEMENT,
    chunk_to_iso_times,
)

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 120.0
MAX_RETRIES = 5
JOB_POLL_DEFAULT = 5.0


class XadsApiError(Exception):
    """Ошибка ответа X Ads API."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        http_status: int = 0,
    ) -> None:
        self.code = code
        self.http_status = http_status
        super().__init__(message)


class XadsAuthError(XadsApiError):
    """UNAUTHORIZED или невалидные credentials."""


class XadsRateLimitError(XadsApiError):
    """429 / rate limit."""


@dataclass(frozen=True)
class XadsAccountRateLimit:
    limit: int
    remaining: int
    reset: int


class XadsClient:
    """Async client с подписью OAuth 1.0a."""

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        access_token: str,
        access_token_secret: str,
        *,
        api_version: str = "12",
        sandbox: bool = False,
        poll_interval: float = JOB_POLL_DEFAULT,
        max_wait_sec: int = 600,
    ) -> None:
        self._oauth = OAuth1Client(
            client_key=api_key.strip(),
            client_secret=api_secret.strip(),
            resource_owner_key=access_token.strip(),
            resource_owner_secret=access_token_secret.strip(),
            signature_method="HMAC-SHA1",
        )
        host = (
            "https://ads-api-sandbox.x.com"
            if sandbox
            else "https://ads-api.x.com"
        )
        self._base = f"{host}/{api_version.strip('/')}"
        self._poll_interval = poll_interval
        self._max_wait_sec = max_wait_sec
        self.last_account_rate_limit: XadsAccountRateLimit | None = None

    async def get_account(self, account_id: str) -> dict[str, Any]:
        data = await self._request("GET", f"/accounts/{account_id}")
        if isinstance(data, dict):
            return data
        return {}

    async def get_campaigns(self, account_id: str) -> list[dict[str, Any]]:
        return await self._paginate(f"/accounts/{account_id}/campaigns")

    async def get_line_items(
        self,
        account_id: str,
        *,
        campaign_ids: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if campaign_ids:
            params["campaign_ids"] = campaign_ids
        return await self._paginate(f"/accounts/{account_id}/line_items", params=params)

    async def get_promoted_tweets(
        self,
        account_id: str,
        *,
        line_item_ids: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if line_item_ids:
            params["line_item_ids"] = line_item_ids
        return await self._paginate(
            f"/accounts/{account_id}/promoted_tweets",
            params=params,
        )

    async def fetch_stats_async(
        self,
        account_id: str,
        *,
        entity_ids: list[str],
        chunk_from: Any,
        chunk_to: Any,
    ) -> dict[str, Any]:
        """Создать async job, дождаться SUCCESS, скачать и распарсить JSON."""
        from datetime import date

        if isinstance(chunk_from, date) and isinstance(chunk_to, date):
            start_time, end_time = chunk_to_iso_times(chunk_from, chunk_to)
        else:
            start_time, end_time = str(chunk_from), str(chunk_to)

        job = await self._create_stats_job(
            account_id,
            entity_ids=entity_ids,
            start_time=start_time,
            end_time=end_time,
        )
        job_id = str(job.get("id_str") or job.get("id") or "")
        if not job_id:
            raise XadsApiError("NO_JOB_ID", "Async job без id")

        finished = await self._wait_for_job(account_id, job_id)
        url = finished.get("url")
        if not url:
            raise XadsApiError("NO_URL", f"Job {job_id} без download url")
        return await self._download_stats_json(str(url))

    async def _create_stats_job(
        self,
        account_id: str,
        *,
        entity_ids: list[str],
        start_time: str,
        end_time: str,
    ) -> dict[str, Any]:
        params: list[tuple[str, str]] = [
            ("entity", STATS_ENTITY),
            ("granularity", STATS_GRANULARITY),
            ("placement", STATS_PLACEMENT),
            ("start_time", start_time),
            ("end_time", end_time),
        ]
        for group in STATS_METRIC_GROUPS:
            params.append(("metric_groups", group))
        for eid in entity_ids:
            params.append(("entity_ids", eid))

        path = f"/stats/jobs/accounts/{account_id}"
        data = await self._request("POST", path, query_pairs=params)
        if isinstance(data, dict):
            inner = data.get("data")
            if isinstance(inner, dict):
                return inner
            return data
        return {}

    async def _wait_for_job(self, account_id: str, job_id: str) -> dict[str, Any]:
        elapsed = 0.0
        poll = 0
        max_polls = max(1, int(self._max_wait_sec / self._poll_interval))
        while elapsed < self._max_wait_sec:
            poll += 1
            jobs = await self._get_jobs(account_id, [job_id])
            if not jobs:
                logger.info(
                    "X Ads job poll=%d/%d job=%s state=UNKNOWN (empty response)",
                    poll,
                    max_polls,
                    job_id,
                )
                await asyncio.sleep(self._poll_interval)
                elapsed += self._poll_interval
                continue
            job = jobs[0]
            status = str(job.get("status") or "").upper()
            logger.info(
                "X Ads job poll=%d/%d job=%s state=%s",
                poll,
                max_polls,
                job_id,
                status or "UNKNOWN",
            )
            if status == "SUCCESS":
                return job
            if status in ("FAILED", "CANCELLED"):
                raise XadsApiError(
                    status,
                    f"Async job {job_id} завершился со статусом {status}",
                )
            await asyncio.sleep(self._poll_interval)
            elapsed += self._poll_interval
        raise XadsApiError("TIMEOUT", f"Async job {job_id} timeout {self._max_wait_sec}s")

    async def _get_jobs(
        self,
        account_id: str,
        job_ids: list[str],
    ) -> list[dict[str, Any]]:
        params: list[tuple[str, str]] = [("job_ids", jid) for jid in job_ids]
        path = f"/stats/jobs/accounts/{account_id}"
        data = await self._request("GET", path, query_pairs=params)
        if isinstance(data, dict):
            inner = data.get("data")
            if isinstance(inner, list):
                return [x for x in inner if isinstance(x, dict)]
        return []

    async def _download_stats_json(self, url: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            raw = resp.content
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        parsed = json.loads(raw.decode("utf-8"))
        if isinstance(parsed, dict):
            return parsed
        return {}

    async def _paginate(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        cursor: str | None = None
        base_params: dict[str, Any] = {"count": 1000, **(params or {})}
        page = 0
        while True:
            page += 1
            page_params = dict(base_params)
            if cursor:
                page_params["cursor"] = cursor
            data = await self._request("GET", path, query_dict=page_params)
            if isinstance(data, list):
                batch = [x for x in data if isinstance(x, dict)]
                items.extend(batch)
                logger.info("X Ads paginate %s page=%d batch=%d total=%d", path, page, len(batch), len(items))
                break
            if not isinstance(data, dict):
                break
            chunk = data.get("data")
            batch: list[dict[str, Any]] = []
            if isinstance(chunk, list):
                batch = [x for x in chunk if isinstance(x, dict)]
                items.extend(batch)
            logger.info("X Ads paginate %s page=%d batch=%d total=%d", path, page, len(batch), len(items))
            next_cursor = data.get("next_cursor")
            if not next_cursor:
                break
            cursor = str(next_cursor)
        return items

    async def _request(
        self,
        method: str,
        path: str,
        *,
        query_dict: dict[str, Any] | None = None,
        query_pairs: list[tuple[str, str]] | None = None,
    ) -> Any:
        url = f"{self._base}{path}"
        if query_pairs:
            query_string = urlencode(query_pairs)
            full_url = f"{url}?{query_string}" if query_string else url
            sign_params = None
        else:
            full_url = url
            sign_params = _flatten_params(query_dict) if query_dict else None

        last_error: Exception | None = None
        for attempt in range(MAX_RETRIES):
            await self._maybe_sleep_for_rate_limit()
            try:
                signed_uri, headers, body = self._oauth.sign(
                    uri=full_url if query_pairs else url,
                    http_method=method,
                    params=sign_params,
                )
                async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT) as client:
                    resp = await client.request(
                        method,
                        signed_uri,
                        headers=dict(headers or {}),
                        content=body,
                    )
                self._parse_rate_limit_headers(resp.headers)
                return self._parse_response(resp)
            except XadsRateLimitError as exc:
                last_error = exc
                wait = min(60.0, (2**attempt) + random.random())
                logger.warning("X Ads rate limit, retry in %.1fs", wait)
                await asyncio.sleep(wait)
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_error = exc
                await asyncio.sleep(1.0 + attempt)
        if last_error:
            raise last_error
        raise XadsApiError("RETRY_EXHAUSTED", "Исчерпаны попытки запроса")

    def _parse_response(self, resp: httpx.Response) -> Any:
        if resp.status_code == 429:
            raise XadsRateLimitError("429", "Rate limit", http_status=429)
        try:
            payload = resp.json()
        except json.JSONDecodeError:
            payload = None

        if resp.status_code >= 400:
            code, msg = _extract_error(payload)
            if code == "UNAUTHORIZED_CLIENT_APPLICATION" or resp.status_code in (
                401,
                403,
            ):
                raise XadsAuthError(code, msg, http_status=resp.status_code)
            raise XadsApiError(code, msg, http_status=resp.status_code)

        if isinstance(payload, dict):
            errors = payload.get("errors")
            if isinstance(errors, list) and errors:
                first = errors[0] if isinstance(errors[0], dict) else {}
                code = str(first.get("code") or "API_ERROR")
                msg = str(first.get("message") or "X Ads API error")
                if code == "UNAUTHORIZED_CLIENT_APPLICATION":
                    raise XadsAuthError(code, msg, http_status=resp.status_code)
                raise XadsApiError(code, msg, http_status=resp.status_code)
            return payload.get("data", payload)
        return payload

    def _parse_rate_limit_headers(self, headers: httpx.Headers) -> None:
        try:
            limit = headers.get("x-account-rate-limit-limit")
            remaining = headers.get("x-account-rate-limit-remaining")
            reset = headers.get("x-account-rate-limit-reset")
            if limit is not None and remaining is not None:
                limit_i = int(limit)
                remaining_i = int(remaining)
                reset_i = int(reset or 0)
                self.last_account_rate_limit = XadsAccountRateLimit(
                    limit=limit_i,
                    remaining=remaining_i,
                    reset=reset_i,
                )
                if limit_i > 0 and remaining_i <= max(1, limit_i // 10):
                    logger.info(
                        "X Ads rate limit low remaining=%d/%d reset=%d",
                        remaining_i,
                        limit_i,
                        reset_i,
                    )
        except (TypeError, ValueError):
            pass

    async def _maybe_sleep_for_rate_limit(self) -> None:
        rl = self.last_account_rate_limit
        if rl is None or rl.limit <= 0:
            return
        if rl.remaining <= max(1, rl.limit // 10):
            wait = max(0, rl.reset - int(time.time())) + random.uniform(0, 2)
            if wait <= 0:
                wait = 5.0 + random.uniform(0, 2)
            logger.warning("X Ads preventive sleep %.1fs (remaining=%d)", wait, rl.remaining)
            await asyncio.sleep(wait)


def _flatten_params(params: dict[str, Any] | None) -> list[tuple[str, str]] | None:
    if not params:
        return None
    pairs: list[tuple[str, str]] = []
    for key, value in params.items():
        if value is None:
            continue
        if isinstance(value, list):
            for item in value:
                pairs.append((key, str(item)))
        else:
            pairs.append((key, str(value)))
    return pairs or None


def _extract_error(payload: Any) -> tuple[str, str]:
    if isinstance(payload, dict):
        errors = payload.get("errors")
        if isinstance(errors, list) and errors:
            first = errors[0]
            if isinstance(first, dict):
                return (
                    str(first.get("code") or "HTTP_ERROR"),
                    str(first.get("message") or "HTTP error"),
                )
    return "HTTP_ERROR", f"HTTP error: {payload!r}"
