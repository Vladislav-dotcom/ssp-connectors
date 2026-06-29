"""HTTP-клиент API ЦБ РФ (XML) — без импорта БД."""

from __future__ import annotations

import logging
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from xml.etree import ElementTree

import httpx

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 30.0
USER_AGENT = "SSP-Dashboard/1.0 (+https://github.com/Vladislav-dotcom/SSP_dashboard)"

# Коды валют в XML_dynamic (справочник ЦБ)
CBR_VAL_USD = "R01235"
CBR_VAL_EUR = "R01239"

LABEL_USD_RUB = "USD/RUB"
LABEL_EUR_USD = "EUR/USD"


def format_cbr_date(d: date) -> str:
    """Формат даты для query ЦБ: dd/mm/yyyy."""
    return d.strftime("%d/%m/%Y")


def parse_cbr_date(raw: str) -> date:
    """Парсит дату из атрибута Record Date (dd.mm.yyyy)."""
    return datetime.strptime(raw.strip(), "%d.%m.%Y").date()


def parse_cbr_decimal(raw: str) -> Decimal:
    """Парсит число ЦБ (запятая как десятичный разделитель)."""
    cleaned = raw.strip().replace(" ", "").replace(",", ".")
    return Decimal(cleaned)


def rate_from_record(nominal: int, value: Decimal) -> Decimal:
    """Рублей за 1 единицу валюты (Value / Nominal)."""
    if nominal <= 0:
        raise ValueError(f"номинал должен быть > 0, получено {nominal}")
    return value / Decimal(nominal)


def parse_dynamic_xml(content: bytes) -> list[dict[str, Any]]:
    """Парсит ответ XML_dynamic.asp в список {date, rub_per_unit}."""
    try:
        text = content.decode("windows-1251")
    except UnicodeDecodeError:
        text = content.decode("utf-8", errors="replace")

    root = ElementTree.fromstring(text)
    records: list[dict[str, Any]] = []

    for record in root.findall(".//Record"):
        date_attr = record.attrib.get("Date")
        if not date_attr:
            continue
        nominal_el = record.find("Nominal")
        value_el = record.find("Value")
        if nominal_el is None or value_el is None or not value_el.text:
            continue
        try:
            nominal = int((nominal_el.text or "1").strip())
            value_raw = parse_cbr_decimal(value_el.text)
            rub_per_unit = rate_from_record(nominal, value_raw)
            records.append(
                {
                    "date": parse_cbr_date(date_attr),
                    "rub_per_unit": rub_per_unit,
                }
            )
        except (ValueError, InvalidOperation) as exc:
            logger.warning("Пропуск записи ЦБ: %s", exc)
            continue

    records.sort(key=lambda r: r["date"])
    return records


class CbrClient:
    """Асинхронный клиент XML API ЦБ РФ."""

    def __init__(
        self,
        *,
        base_url: str,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._timeout = timeout

    def _dynamic_url(self) -> str:
        return f"{self._base}/scripts/XML_dynamic.asp"

    async def fetch_dynamic(
        self,
        val_nm_rq: str,
        date_from: date,
        date_to: date,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> list[dict[str, Any]]:
        """Котировки валюты за диапазон дат (XML_dynamic)."""
        params = {
            "date_req1": format_cbr_date(date_from),
            "date_req2": format_cbr_date(date_to),
            "VAL_NM_RQ": val_nm_rq,
        }
        headers = {"User-Agent": USER_AGENT}

        if client is not None:
            response = await client.get(
                self._dynamic_url(), params=params, headers=headers
            )
            response.raise_for_status()
            return parse_dynamic_xml(response.content)

        async with httpx.AsyncClient(timeout=self._timeout) as owned:
            response = await owned.get(
                self._dynamic_url(), params=params, headers=headers
            )
            response.raise_for_status()
            return parse_dynamic_xml(response.content)
