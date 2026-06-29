"""HTTP-клиент Meta Marketing API (Graph API)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import random
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx

logger = logging.getLogger(__name__)

GRAPH_BASE = "https://graph.facebook.com"
DEFAULT_TIMEOUT = 120.0
MAX_ASYNC_POLL_ATTEMPTS = 120
DEFAULT_POLL_INTERVAL = 5.0
DATA_PER_CALL_SUBCODE = 1487534

# Meta rate-limit error codes (Platform + BUC)
RATE_LIMIT_CODES = frozenset({4, 17, 32, 613, 80000, 80004, 80003, 80001, 80008})
RATE_LIMIT_SUBCODES = frozenset({2446079, 1996})


class FacebookAdsApiError(Exception):
    """Ошибка ответа Graph API."""

    def __init__(
        self,
        error_code: int,
        message: str,
        *,
        http_status: int = 0,
        error_subcode: int | None = None,
    ) -> None:
        self.error_code = error_code
        self.error_subcode = error_subcode
        self.http_status = http_status
        super().__init__(message)


class FacebookAdsAuthError(FacebookAdsApiError):
    """OAuthException code 190 — невалидный token."""


class FacebookAdsRateLimitError(FacebookAdsApiError):
    """Rate limit (Platform or BUC)."""


class FacebookAdsDataLimitError(FacebookAdsApiError):
    """error 100 subcode 1487534 — слишком большой запрос."""


@dataclass(frozen=True)
class FacebookInsightsThrottle:
    """Парсинг x-fb-ads-insights-throttle."""

    app_id_util_pct: int
    acc_id_util_pct: int
    ads_api_access_tier: str = ""


@dataclass(frozen=True)
class FacebookUsage:
    """Агрегированная квота из заголовков Graph API."""

    call_pct: int = 0
    cpu_pct: int = 0
    time_pct: int = 0
    ettra_minutes: int = 0
    reset_seconds: int = 0
    tier: str = ""
    types: tuple[str, ...] = ()
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "call_pct": self.call_pct,
            "cpu_pct": self.cpu_pct,
            "time_pct": self.time_pct,
            "ettra_minutes": self.ettra_minutes,
            "reset_seconds": self.reset_seconds,
            "tier": self.tier,
            "types": list(self.types),
        }

    @property
    def max_pct(self) -> int:
        return max(self.call_pct, self.cpu_pct, self.time_pct)


@dataclass
class RateLimitPolicy:
    """Preventive throttle по usage headers."""

    soft_pct: int = 75
    hard_pct: int = 95

    async def wait_before(self, usage: FacebookUsage | None) -> None:
        if usage is None:
            return
        max_pct = usage.max_pct
        if max_pct >= self.hard_pct:
            sleep_sec = max(
                60,
                usage.ettra_minutes * 60,
                usage.reset_seconds,
            )
            sleep_sec = min(sleep_sec, 3600)
            logger.warning(
                "Facebook usage %d%% >= hard %d%%, sleep %.0fs (tier=%s types=%s)",
                max_pct,
                self.hard_pct,
                sleep_sec,
                usage.tier or "?",
                ",".join(usage.types) or "?",
            )
            await asyncio.sleep(sleep_sec + random.uniform(0, 5))
        elif max_pct >= self.soft_pct:
            delay = (max_pct - self.soft_pct) * 1.5
            logger.info(
                "Facebook usage %d%% soft throttle, sleep %.1fs",
                max_pct,
                delay,
            )
            await asyncio.sleep(delay)


def build_appsecret_proof(access_token: str, app_secret: str) -> str | None:
    secret = (app_secret or "").strip()
    token = (access_token or "").strip()
    if not secret or not token:
        return None
    return hmac.new(
        secret.encode("utf-8"),
        token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def parse_insights_throttle(header_value: str | None) -> FacebookInsightsThrottle | None:
    if not header_value:
        return None
    try:
        payload = json.loads(header_value)
        if not isinstance(payload, dict):
            return None
        return FacebookInsightsThrottle(
            app_id_util_pct=int(payload.get("app_id_util_pct", 0)),
            acc_id_util_pct=int(payload.get("acc_id_util_pct", 0)),
            ads_api_access_tier=str(payload.get("ads_api_access_tier") or ""),
        )
    except (json.JSONDecodeError, TypeError, ValueError):
        return None


def _parse_pct(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def parse_facebook_usage(headers: httpx.Headers) -> FacebookUsage | None:
    """Парсит x-business-use-case-usage, x-app-usage, x-ad-account-usage."""
    call_pct = 0
    cpu_pct = 0
    time_pct = 0
    ettra_minutes = 0
    reset_seconds = 0
    tier = ""
    types: list[str] = []
    raw: dict[str, Any] = {}

    buc_raw = headers.get("x-business-use-case-usage")
    if buc_raw:
        try:
            buc = json.loads(buc_raw)
            if isinstance(buc, dict):
                raw["buc"] = buc
                for _biz_id, entries in buc.items():
                    if not isinstance(entries, list):
                        continue
                    for entry in entries:
                        if not isinstance(entry, dict):
                            continue
                        buc_type = str(entry.get("type") or "")
                        if buc_type:
                            types.append(buc_type)
                        call_pct = max(call_pct, _parse_pct(entry.get("call_count")))
                        cpu_pct = max(cpu_pct, _parse_pct(entry.get("total_cputime")))
                        time_pct = max(time_pct, _parse_pct(entry.get("total_time")))
                        ettra = entry.get("estimated_time_to_regain_access")
                        if ettra is not None:
                            ettra_minutes = max(ettra_minutes, _parse_pct(ettra))
                        entry_tier = str(entry.get("ads_api_access_tier") or "")
                        if entry_tier:
                            tier = entry_tier
        except (json.JSONDecodeError, TypeError, ValueError):
            logger.debug("Failed to parse x-business-use-case-usage")

    app_raw = headers.get("x-app-usage")
    if app_raw:
        try:
            app = json.loads(app_raw)
            if isinstance(app, dict):
                raw["app"] = app
                call_pct = max(call_pct, _parse_pct(app.get("call_count")))
                cpu_pct = max(cpu_pct, _parse_pct(app.get("total_cputime")))
                time_pct = max(time_pct, _parse_pct(app.get("total_time")))
        except (json.JSONDecodeError, TypeError, ValueError):
            logger.debug("Failed to parse x-app-usage")

    acc_raw = headers.get("x-ad-account-usage")
    if acc_raw:
        try:
            acc = json.loads(acc_raw)
            if isinstance(acc, dict):
                raw["ad_account"] = acc
                call_pct = max(call_pct, _parse_pct(acc.get("acc_id_util_pct")))
                reset_seconds = max(reset_seconds, _parse_pct(acc.get("reset_time_duration")))
                acc_tier = str(acc.get("ads_api_access_tier") or "")
                if acc_tier:
                    tier = acc_tier
        except (json.JSONDecodeError, TypeError, ValueError):
            logger.debug("Failed to parse x-ad-account-usage")

    insights = parse_insights_throttle(headers.get("x-fb-ads-insights-throttle"))
    if insights:
        raw["insights_throttle"] = {
            "app_id_util_pct": insights.app_id_util_pct,
            "acc_id_util_pct": insights.acc_id_util_pct,
        }
        call_pct = max(call_pct, insights.app_id_util_pct, insights.acc_id_util_pct)
        if insights.ads_api_access_tier:
            tier = insights.ads_api_access_tier

    if not raw and call_pct == 0 and cpu_pct == 0 and time_pct == 0:
        return None

    return FacebookUsage(
        call_pct=call_pct,
        cpu_pct=cpu_pct,
        time_pct=time_pct,
        ettra_minutes=ettra_minutes,
        reset_seconds=reset_seconds,
        tier=tier,
        types=tuple(sorted(set(types))),
        raw=raw,
    )


def classify_graph_error(
    error: dict[str, Any],
    *,
    http_status: int = 0,
) -> FacebookAdsApiError:
    code = int(error.get("code", 0))
    subcode_raw = error.get("error_subcode")
    subcode = int(subcode_raw) if subcode_raw is not None else None
    msg = str(error.get("message") or error.get("error_user_msg") or error)
    if code == 190:
        return FacebookAdsAuthError(code, msg, http_status=http_status, error_subcode=subcode)
    if code in RATE_LIMIT_CODES or (subcode is not None and subcode in RATE_LIMIT_SUBCODES):
        return FacebookAdsRateLimitError(code, msg, http_status=http_status, error_subcode=subcode)
    if code == 100 and subcode == DATA_PER_CALL_SUBCODE:
        return FacebookAdsDataLimitError(code, msg, http_status=http_status, error_subcode=subcode)
    return FacebookAdsApiError(code, msg, http_status=http_status, error_subcode=subcode)


def _parse_json_payload(response: httpx.Response) -> dict[str, Any]:
    content = response.content
    if not content or not content.strip():
        raise FacebookAdsApiError(
            0,
            "пустой ответ Graph API",
            http_status=response.status_code,
        )
    try:
        payload = response.json()
    except (json.JSONDecodeError, ValueError) as exc:
        body_head = content[:500].decode("utf-8", errors="replace")
        content_type = response.headers.get("content-type", "")
        raise FacebookAdsApiError(
            0,
            f"некорректный JSON ({content_type}): {exc}; body={body_head!r}",
            http_status=response.status_code,
        ) from exc
    if not isinstance(payload, dict):
        raise FacebookAdsApiError(0, "некорректный JSON-ответ", http_status=response.status_code)
    return payload


class FacebookAdsClient:
    """Graph API client для Marketing API."""

    def __init__(
        self,
        access_token: str,
        *,
        app_secret: str = "",
        api_version: str = "v21.0",
        max_parallel: int = 1,
        max_retries_rate: int = 20,
        max_retries_http: int = 4,
        throttle_soft_pct: int = 75,
        throttle_hard_pct: int = 95,
    ) -> None:
        self._token = access_token.strip()
        self._app_secret = app_secret.strip()
        self._api_version = api_version.strip() or "v21.0"
        self._max_retries_rate = max(1, max_retries_rate)
        self._max_retries_http = max(1, max_retries_http)
        self._parallel = asyncio.Semaphore(max(1, max_parallel))
        self._policy = RateLimitPolicy(soft_pct=throttle_soft_pct, hard_pct=throttle_hard_pct)
        self.last_throttle: FacebookInsightsThrottle | None = None
        self.last_usage: FacebookUsage | None = None

    @property
    def _base_url(self) -> str:
        return f"{GRAPH_BASE}/{self._api_version}"

    def _auth_params(self, *, include_token: bool = True) -> dict[str, str]:
        params: dict[str, str] = {}
        if include_token:
            params["access_token"] = self._token
        proof = build_appsecret_proof(self._token, self._app_secret)
        if proof:
            params["appsecret_proof"] = proof
        return params

    @staticmethod
    def _backoff_delay(attempt: int) -> float:
        return min(60.0, 2.0**attempt) + random.uniform(0, 1)

    def _store_usage(self, response: httpx.Response) -> None:
        usage = parse_facebook_usage(response.headers)
        if usage:
            self.last_usage = usage
        throttle = parse_insights_throttle(response.headers.get("x-fb-ads-insights-throttle"))
        if throttle:
            self.last_throttle = throttle

    def _rate_limit_sleep_seconds(self, usage: FacebookUsage | None) -> float:
        if usage is None:
            return self._backoff_delay(0)
        sleep_sec = max(
            60.0,
            float(usage.ettra_minutes * 60),
            float(usage.reset_seconds),
        )
        return min(sleep_sec, 3600.0) + random.uniform(0, 5)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        is_absolute = path.startswith("http")
        url = path if is_absolute else f"{self._base_url}/{path.lstrip('/')}"
        merged_params: dict[str, Any] = dict(self._auth_params(include_token=not is_absolute))
        if params:
            merged_params.update(params)

        rate_attempts = 0
        http_attempts = 0
        json_attempts = 0

        while True:
            await self._policy.wait_before(self.last_usage)
            async with self._parallel:
                try:
                    async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT) as client:
                        if method.upper() == "GET":
                            response = await client.get(url, params=merged_params)
                        else:
                            response = await client.post(
                                url,
                                params=merged_params,
                                json=json_body,
                            )
                    self._store_usage(response)
                    payload = _parse_json_payload(response)
                    self._raise_if_error(payload, http_status=response.status_code)
                    return payload
                except FacebookAdsRateLimitError as exc:
                    rate_attempts += 1
                    sleep_sec = self._rate_limit_sleep_seconds(self.last_usage)
                    logger.warning(
                        "Facebook rate limit code=%s attempt=%d/%d sleep=%.0fs usage=%s",
                        exc.error_code,
                        rate_attempts,
                        self._max_retries_rate,
                        sleep_sec,
                        self.last_usage.to_dict() if self.last_usage else {},
                    )
                    if rate_attempts >= self._max_retries_rate:
                        raise
                    await asyncio.sleep(sleep_sec)
                except FacebookAdsApiError as exc:
                    if exc.error_code == 0 and "JSON" in str(exc):
                        json_attempts += 1
                        logger.warning(
                            "Facebook bad JSON http=%s attempt=%d path=%s: %s",
                            exc.http_status,
                            json_attempts,
                            path[:120],
                            exc,
                        )
                        if json_attempts >= 3:
                            raise
                        await asyncio.sleep(self._backoff_delay(json_attempts - 1))
                        continue
                    raise
                except httpx.HTTPError as exc:
                    http_attempts += 1
                    logger.warning(
                        "Facebook HTTP error attempt=%d/%d path=%s: %s",
                        http_attempts,
                        self._max_retries_http,
                        path[:120],
                        exc,
                    )
                    if http_attempts >= self._max_retries_http:
                        raise FacebookAdsApiError(0, str(exc)) from exc
                    await asyncio.sleep(self._backoff_delay(http_attempts - 1))

    def _raise_if_error(self, payload: Any, *, http_status: int) -> None:
        if not isinstance(payload, dict):
            return
        err = payload.get("error")
        if isinstance(err, dict):
            raise classify_graph_error(err, http_status=http_status)

    async def _paginate_iter(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        label: str = "",
    ) -> AsyncIterator[dict[str, Any]]:
        items_total = 0
        page = 0
        after: str | None = None
        base_params = dict(params or {})
        log_label = label or path

        while True:
            page += 1
            page_params = dict(base_params)
            if after:
                page_params["after"] = after
            payload = await self._request("GET", path, params=page_params)
            batch = payload.get("data")
            batch_items: list[dict[str, Any]] = []
            if isinstance(batch, list):
                batch_items = [x for x in batch if isinstance(x, dict)]
                items_total += len(batch_items)

            usage_dict = self.last_usage.to_dict() if self.last_usage else {}
            logger.info(
                "Facebook paginate %s page=%d batch=%d total=%d usage=%s",
                log_label,
                page,
                len(batch_items),
                items_total,
                usage_dict,
            )
            yield {
                "page": page,
                "items": batch_items,
                "total": items_total,
                "usage": usage_dict,
            }

            after = None
            paging = payload.get("paging")
            if isinstance(paging, dict):
                cursors = paging.get("cursors")
                if isinstance(cursors, dict):
                    cursor_after = cursors.get("after")
                    if isinstance(cursor_after, str) and cursor_after.strip():
                        after = cursor_after
            if not after:
                return

    async def _paginate(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        label: str = "",
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        async for page in self._paginate_iter(path, params=params, label=label):
            items.extend(page["items"])
        return items

    async def debug_token(self) -> dict[str, Any]:
        """GET /debug_token — проверка scopes и срока."""
        params = {
            "input_token": self._token,
            "access_token": self._token,
        }
        return await self._request("GET", "debug_token", params=params)

    async def probe_usage(self) -> FacebookUsage | None:
        """Один лёгкий запрос для проверки квоты (me/adaccounts limit=1)."""
        await self._request("GET", "me/adaccounts", params={"fields": "id", "limit": 1})
        return self.last_usage

    async def get_ad_accounts(self, *, fields: list[str]) -> list[dict[str, Any]]:
        params = {"fields": ",".join(fields), "limit": 100}
        return await self._paginate("me/adaccounts", params=params, label="adaccounts")

    async def iter_campaigns(
        self,
        ad_account_id: str,
        *,
        fields: list[str],
    ) -> AsyncIterator[dict[str, Any]]:
        from ssp_facebook_ads.reports import ad_account_act_id

        act = ad_account_act_id(ad_account_id)
        params = {"fields": ",".join(fields), "limit": 500}
        async for page in self._paginate_iter(
            f"{act}/campaigns",
            params=params,
            label=f"{act}/campaigns",
        ):
            yield page

    async def iter_adsets(
        self,
        ad_account_id: str,
        *,
        fields: list[str],
    ) -> AsyncIterator[dict[str, Any]]:
        from ssp_facebook_ads.reports import ad_account_act_id

        act = ad_account_act_id(ad_account_id)
        params = {"fields": ",".join(fields), "limit": 500}
        async for page in self._paginate_iter(
            f"{act}/adsets",
            params=params,
            label=f"{act}/adsets",
        ):
            yield page

    async def iter_ads(
        self,
        ad_account_id: str,
        *,
        fields: list[str],
    ) -> AsyncIterator[dict[str, Any]]:
        from ssp_facebook_ads.reports import ad_account_act_id

        act = ad_account_act_id(ad_account_id)
        params = {"fields": ",".join(fields), "limit": 500}
        async for page in self._paginate_iter(
            f"{act}/ads",
            params=params,
            label=f"{act}/ads",
        ):
            yield page

    async def get_campaigns(
        self,
        ad_account_id: str,
        *,
        fields: list[str],
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        async for page in self.iter_campaigns(ad_account_id, fields=fields):
            items.extend(page["items"])
        return items

    async def get_adsets(
        self,
        ad_account_id: str,
        *,
        fields: list[str],
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        async for page in self.iter_adsets(ad_account_id, fields=fields):
            items.extend(page["items"])
        return items

    async def get_ads(
        self,
        ad_account_id: str,
        *,
        fields: list[str],
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        async for page in self.iter_ads(ad_account_id, fields=fields):
            items.extend(page["items"])
        return items

    def _insights_params(
        self,
        *,
        date_from: str,
        date_to: str,
        fields: list[str],
    ) -> dict[str, Any]:
        time_range = json.dumps({"since": date_from, "until": date_to})
        filtering = json.dumps(
            [{"field": "impressions", "operator": "GREATER_THAN", "value": "0"}]
        )
        return {
            "level": "ad",
            "time_increment": 1,
            "time_range": time_range,
            "fields": ",".join(fields),
            "filtering": filtering,
            "limit": 500,
        }

    async def get_insights_sync(
        self,
        ad_account_id: str,
        *,
        date_from: str,
        date_to: str,
        fields: list[str],
    ) -> list[dict[str, Any]]:
        from ssp_facebook_ads.reports import ad_account_act_id

        act = ad_account_act_id(ad_account_id)
        params = self._insights_params(
            date_from=date_from,
            date_to=date_to,
            fields=fields,
        )
        return await self._paginate(
            f"{act}/insights",
            params=params,
            label=f"{act}/insights",
        )

    async def get_insights_async(
        self,
        ad_account_id: str,
        *,
        date_from: str,
        date_to: str,
        fields: list[str],
    ) -> list[dict[str, Any]]:
        """POST insights → poll report run → paginate results."""
        from ssp_facebook_ads.reports import ad_account_act_id

        act = ad_account_act_id(ad_account_id)
        params = self._insights_params(
            date_from=date_from,
            date_to=date_to,
            fields=fields,
        )
        start = await self._request("POST", f"{act}/insights", params=params)
        report_id = start.get("report_run_id") or start.get("id")
        if not report_id:
            raise FacebookAdsApiError(0, "async insights: нет report_run_id")

        for poll in range(MAX_ASYNC_POLL_ATTEMPTS):
            status_payload = await self._request(
                "GET",
                str(report_id),
                params={"fields": "async_status,async_percent_completion"},
            )
            async_status = str(status_payload.get("async_status") or "")
            pct = int(status_payload.get("async_percent_completion") or 0)
            logger.info(
                "Facebook async insights poll=%d status=%s pct=%d report=%s",
                poll + 1,
                async_status,
                pct,
                report_id,
            )
            if async_status == "Job Completed" and pct >= 100:
                break
            if async_status == "Job Failed":
                raise FacebookAdsApiError(0, f"async insights failed: {status_payload}")
            await asyncio.sleep(DEFAULT_POLL_INTERVAL)
        else:
            raise FacebookAdsApiError(0, "async insights: timeout poll")

        return await self._paginate(
            f"{report_id}/insights",
            params={"limit": 500},
            label=f"report/{report_id}/insights",
        )

    async def fetch_insights(
        self,
        ad_account_id: str,
        *,
        date_from: str,
        date_to: str,
        fields: list[str],
        force_async: bool = False,
    ) -> list[dict[str, Any]]:
        """Sync GET или async job (backfill / force_async)."""
        if force_async:
            logger.info(
                "Facebook insights async act=%s %s..%s",
                ad_account_id,
                date_from,
                date_to,
            )
            return await self.get_insights_async(
                ad_account_id,
                date_from=date_from,
                date_to=date_to,
                fields=fields,
            )
        try:
            return await self.get_insights_sync(
                ad_account_id,
                date_from=date_from,
                date_to=date_to,
                fields=fields,
            )
        except FacebookAdsDataLimitError:
            logger.warning(
                "Facebook insights sync limit act=%s %s..%s → async",
                ad_account_id,
                date_from,
                date_to,
            )
            return await self.get_insights_async(
                ad_account_id,
                date_from=date_from,
                date_to=date_to,
                fields=fields,
            )
