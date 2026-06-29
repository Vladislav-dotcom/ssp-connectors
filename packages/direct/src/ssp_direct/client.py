"""HTTP-клиент Яндекс.Директ API v5 (Dictionary + Reports)."""

from __future__ import annotations

import asyncio
import logging
import random
import uuid
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)

PROD_JSON_BASE = "https://api.direct.yandex.com/json/v5"
PROD_REPORTS_URL = "https://api.direct.yandex.com/json/v5/reports"
SANDBOX_JSON_BASE = "https://api-sandbox.direct.yandex.com/json/v5"
SANDBOX_REPORTS_URL = "https://api-sandbox.direct.yandex.com/json/v5/reports"

DEFAULT_TIMEOUT = 120.0
MAX_PARALLEL = 3
MAX_REPORT_POLL_ATTEMPTS = 60
DEFAULT_RETRY_IN = 10
# adgroups.get / ads.get: CampaignIds — от 1 до 10 в SelectionCriteria
CAMPAIGN_IDS_BATCH = 10


class DirectApiError(Exception):
    """Ошибка ответа API Директа."""

    def __init__(
        self,
        error_code: int,
        message: str,
        *,
        http_status: int = 0,
    ) -> None:
        self.error_code = error_code
        self.http_status = http_status
        super().__init__(message)


class DirectUnitsExceeded(DirectApiError):  # noqa: N818
    """152 — суточный лимит баллов (Units)."""


class DirectConnectionLimit(DirectApiError):  # noqa: N818
    """506 — превышен лимит одновременных соединений."""


class DirectAuthError(DirectApiError):
    """1002 — невалидный OAuth-токен."""


@dataclass(frozen=True)
class DirectUnitsInfo:
    """Парсинг заголовка Units: spent/available/daily."""

    spent: int
    available: int
    daily_limit: int


@dataclass(frozen=True)
class DirectJsonResponse:
    """Ответ Dictionary API."""

    result: dict[str, Any] | None
    units: DirectUnitsInfo | None
    request_id: str | None


def parse_units_header(value: str | None) -> DirectUnitsInfo | None:
    if not value:
        return None
    parts = value.strip().split("/")
    if len(parts) != 3:
        return None
    try:
        return DirectUnitsInfo(
            spent=int(parts[0]),
            available=int(parts[1]),
            daily_limit=int(parts[2]),
        )
    except ValueError:
        return None


def classify_api_error(error_code: int, message: str, *, http_status: int = 0) -> DirectApiError:
    if error_code == 152:
        return DirectUnitsExceeded(error_code, message, http_status=http_status)
    if error_code == 506:
        return DirectConnectionLimit(error_code, message, http_status=http_status)
    if error_code in (53, 1002):
        return DirectAuthError(error_code, message, http_status=http_status)
    return DirectApiError(error_code, message, http_status=http_status)


class DirectClient:
    """Клиент OAuth + JSON v5 + Reports TSV."""

    def __init__(
        self,
        oauth_token: str,
        *,
        client_login: str = "",
        sandbox: bool = False,
        language: str = "ru",
    ) -> None:
        self._token = oauth_token.strip()
        self._client_login = client_login.strip()
        self._json_base = SANDBOX_JSON_BASE if sandbox else PROD_JSON_BASE
        self._reports_url = SANDBOX_REPORTS_URL if sandbox else PROD_REPORTS_URL
        self._language = language
        self._parallel = asyncio.Semaphore(MAX_PARALLEL)
        self.last_units: DirectUnitsInfo | None = None

    def _auth_headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept-Language": self._language,
            "Content-Type": "application/json; charset=utf-8",
        }
        if self._client_login:
            headers["Client-Login"] = self._client_login
        return headers

    def _report_headers(self) -> dict[str, str]:
        headers = self._auth_headers()
        headers.update(
            {
                "processingMode": "auto",
                "returnMoneyInMicros": "false",
                "skipReportHeader": "true",
                "skipColumnHeader": "false",
                "skipReportSummary": "true",
                "Accept-Encoding": "gzip",
            }
        )
        return headers

    @staticmethod
    def _backoff_delay(attempt: int) -> float:
        return min(60.0, 2.0**attempt) + random.uniform(0, 1)

    def _store_units(self, response: httpx.Response) -> None:
        units = parse_units_header(response.headers.get("Units"))
        if units:
            self.last_units = units

    async def _post_json(
        self,
        service: str,
        body: dict[str, Any],
        *,
        max_retries: int = 4,
    ) -> DirectJsonResponse:
        url = f"{self._json_base}/{service}"
        last_error: Exception | None = None
        for attempt in range(max_retries):
            async with self._parallel:
                try:
                    async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT) as client:
                        response = await client.post(
                            url,
                            headers=self._auth_headers(),
                            json=body,
                        )
                    self._store_units(response)
                    payload = response.json() if response.content else {}
                    if not isinstance(payload, dict):
                        raise DirectApiError(0, "некорректный JSON-ответ")

                    if "error" in payload:
                        err = payload["error"]
                        if not isinstance(err, dict):
                            raise DirectApiError(0, str(err))
                        code = int(err.get("error_code", 0))
                        msg = str(err.get("error_string") or err.get("error_detail") or err)
                        classified = classify_api_error(code, msg, http_status=response.status_code)
                        if isinstance(classified, DirectConnectionLimit) and attempt < max_retries - 1:
                            delay = self._backoff_delay(attempt)
                            logger.warning(
                                "Direct connection limit, retry %s/%s через %.1fs",
                                attempt + 1,
                                max_retries,
                                delay,
                            )
                            await asyncio.sleep(delay)
                            continue
                        raise classified

                    result = payload.get("result")
                    if result is not None and not isinstance(result, dict):
                        result = None
                    return DirectJsonResponse(
                        result=result,
                        units=self.last_units,
                        request_id=response.headers.get("RequestId"),
                    )
                except DirectConnectionLimit as exc:
                    last_error = exc
                    if attempt < max_retries - 1:
                        await asyncio.sleep(self._backoff_delay(attempt))
                        continue
                    raise
                except httpx.HTTPError as exc:
                    last_error = exc
                    if attempt < max_retries - 1:
                        await asyncio.sleep(self._backoff_delay(attempt))
                        continue
                    raise DirectApiError(0, str(exc)) from exc
        if last_error:
            raise last_error
        raise DirectApiError(0, "неизвестная ошибка запроса")

    async def dictionary_get(
        self,
        service: str,
        *,
        field_names: list[str],
        selection_criteria: dict[str, Any] | None = None,
        page_limit: int = 10_000,
        page_offset: int = 0,
    ) -> DirectJsonResponse:
        params: dict[str, Any] = {
            "SelectionCriteria": selection_criteria or {},
            "FieldNames": field_names,
            "Page": {"Limit": page_limit, "Offset": page_offset},
        }
        return await self._post_json(service, {"method": "get", "params": params})

    async def dictionary_get_all(
        self,
        service: str,
        *,
        field_names: list[str],
        selection_criteria: dict[str, Any] | None = None,
        page_limit: int = 10_000,
    ) -> list[dict[str, Any]]:
        """Пагинация по LimitedBy."""
        items: list[dict[str, Any]] = []
        offset = 0
        while True:
            resp = await self.dictionary_get(
                service,
                field_names=field_names,
                selection_criteria=selection_criteria,
                page_limit=page_limit,
                page_offset=offset,
            )
            result = resp.result or {}
            batch = result.get(service) or result.get("Campaigns") or result.get("AdGroups") or result.get("Ads")
            if batch is None:
                # API возвращает ключ по сервису: campaigns → Campaigns
                key_map = {"campaigns": "Campaigns", "adgroups": "AdGroups", "ads": "Ads"}
                batch = result.get(key_map.get(service, ""), [])
            if not isinstance(batch, list):
                break
            items.extend(x for x in batch if isinstance(x, dict))
            limited_by = result.get("LimitedBy")
            if limited_by is None or len(batch) < page_limit:
                break
            offset = int(limited_by) + 1
        return items

    async def dictionary_get_all_by_campaigns(
        self,
        service: str,
        *,
        field_names: list[str],
        campaign_ids: list[int],
        page_limit: int = 10_000,
    ) -> list[dict[str, Any]]:
        """Справочник по батчам CampaignIds (обязателен для adgroups/ads)."""
        if not campaign_ids:
            return []
        items: list[dict[str, Any]] = []
        seen: set[int] = set()
        for i in range(0, len(campaign_ids), CAMPAIGN_IDS_BATCH):
            chunk = campaign_ids[i : i + CAMPAIGN_IDS_BATCH]
            batch = await self.dictionary_get_all(
                service,
                field_names=field_names,
                selection_criteria={"CampaignIds": chunk},
                page_limit=page_limit,
            )
            for row in batch:
                oid = row.get("Id")
                if oid is not None:
                    key = int(oid)
                    if key in seen:
                        continue
                    seen.add(key)
                items.append(row)
        return items

    async def fetch_report_tsv(
        self,
        report_body: dict[str, Any],
    ) -> str:
        """Запрос отчёта с poll при 201/202."""
        headers = self._report_headers()
        last_pending = DEFAULT_RETRY_IN
        for attempt in range(MAX_REPORT_POLL_ATTEMPTS):
            async with self._parallel:
                async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT) as client:
                    response = await client.post(
                        self._reports_url,
                        headers=headers,
                        json=report_body,
                    )
                self._store_units(response)

                if response.status_code in (201, 202):
                    retry_in = int(response.headers.get("retryIn", last_pending))
                    last_pending = max(1, retry_in)
                    logger.info(
                        "Direct report pending HTTP %s, retry in %ss (attempt %s)",
                        response.status_code,
                        last_pending,
                        attempt + 1,
                    )
                    await asyncio.sleep(last_pending)
                    continue

                if response.status_code == 200:
                    text = response.text
                    if text.lstrip().startswith("{"):
                        try:
                            payload = response.json()
                            if isinstance(payload, dict) and "error" in payload:
                                err = payload["error"]
                                if isinstance(err, dict):
                                    code = int(err.get("error_code", 0))
                                    msg = str(
                                        err.get("error_string")
                                        or err.get("error_detail")
                                        or err,
                                    )
                                    raise classify_api_error(
                                        code,
                                        msg,
                                        http_status=response.status_code,
                                    )
                        except DirectApiError:
                            raise
                        except Exception:
                            pass
                    return text

                if response.status_code >= 400:
                    body = response.text[:500]
                    raise DirectApiError(
                        0,
                        f"HTTP {response.status_code}: {body}",
                        http_status=response.status_code,
                    )

        raise DirectApiError(0, "превышено число попыток получения отчёта")

    def build_ad_performance_report(
        self,
        *,
        date_from: str,
        date_to: str,
        field_names: list[str],
        goal_ids: list[int] | None = None,
        attribution_model: str | None = None,
    ) -> dict[str, Any]:
        """Тело запроса AD_PERFORMANCE_REPORT."""
        report_name = f"ssp-ad-perf-{uuid.uuid4().hex[:12]}"
        params: dict[str, Any] = {
            "SelectionCriteria": {
                "DateFrom": date_from,
                "DateTo": date_to,
            },
            "FieldNames": field_names,
            "ReportName": report_name,
            "ReportType": "AD_PERFORMANCE_REPORT",
            "DateRangeType": "CUSTOM_DATE",
            "Format": "TSV",
            "IncludeVAT": "YES",
            "IncludeDiscount": "NO",
        }
        if goal_ids:
            params["Goals"] = [str(g) for g in goal_ids]
            params["AttributionModels"] = [
                (attribution_model or "LYDC").strip().upper() or "LYDC"
            ]
        return {"params": params}

    async def ping_campaigns(self, *, limit: int = 1) -> DirectJsonResponse:
        """Проверка токена — campaigns.get с минимальным limit."""
        return await self.dictionary_get(
            "campaigns",
            field_names=["Id", "Name"],
            page_limit=max(1, limit),
        )
