"""Конвертация сумм Google Sheets в USD по таблице exchange_rates (ЦБ РФ)."""

from __future__ import annotations

import logging
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ssp_cbr.client import LABEL_EUR_USD, LABEL_USD_RUB
from ssp_cbr.reference.models import ExchangeRate

logger = logging.getLogger(__name__)

FALLBACK_USD_RUB = Decimal("100")
FALLBACK_EUR_USD = Decimal("1.1")

SheetCurrency = str  # "RUB" | "USD" | "EUR"


def normalize_sheet_currency(raw: str | None) -> SheetCurrency:
    """Нормализует колонку «Валюта»: РУБЛЬ, ДОЛЛАР, ЕВРО."""
    if not raw or not str(raw).strip():
        return "USD"
    key = str(raw).strip().upper().replace("Ё", "Е")
    if key in ("ДОЛЛАР", "USD", "$", "DOLLAR"):
        return "USD"
    if key in ("РУБЛЬ", "RUB", "РУБ", "₽"):
        return "RUB"
    if key in ("ЕВРО", "EUR", "€"):
        return "EUR"
    logger.warning("Неизвестная валюта в Sheets: %r — трактуем как USD", raw)
    return "USD"


@dataclass
class FxRateCache:
    """Курсы на диапазон дат: fill-forward при чтении без N+1 к БД."""

    _series: dict[str, list[tuple[date, Decimal]]] = field(default_factory=dict)

    def rate_on(self, currency_label: str, on_date: date) -> Decimal | None:
        points = self._series.get(currency_label)
        if not points:
            return None
        dates = [p[0] for p in points]
        idx = bisect_right(dates, on_date) - 1
        if idx < 0:
            return None
        return points[idx][1]


async def preload_fx_rates(
    db: AsyncSession,
    start: date,
    end: date,
) -> FxRateCache:
    """Загружает курсы USD/RUB и EUR/USD за период (+ запас для fill-forward)."""
    lookback_start = start - timedelta(days=31)
    result = await db.execute(
        select(ExchangeRate.currency_label, ExchangeRate.date, ExchangeRate.value).where(
            ExchangeRate.currency_label.in_([LABEL_USD_RUB, LABEL_EUR_USD]),
            ExchangeRate.date <= end,
            ExchangeRate.date >= lookback_start,
        )
    )
    cache = FxRateCache()
    buckets: dict[str, list[tuple[date, Decimal]]] = {}
    for label, rate_date, value in result.all():
        if rate_date is None or value is None:
            continue
        buckets.setdefault(label, []).append((rate_date, Decimal(str(value))))
    for label, points in buckets.items():
        points.sort(key=lambda p: p[0])
        cache._series[label] = points
    return cache


async def get_rate(
    db: AsyncSession,
    currency_label: str,
    on_date: date,
    *,
    fx_cache: FxRateCache | None = None,
) -> Decimal | None:
    """Курс на дату или ближайший предыдущий (fill-forward на чтении)."""
    if fx_cache is not None:
        return fx_cache.rate_on(currency_label, on_date)

    result = await db.execute(
        select(ExchangeRate.value)
        .where(
            ExchangeRate.currency_label == currency_label,
            ExchangeRate.date <= on_date,
        )
        .order_by(ExchangeRate.date.desc())
        .limit(1)
    )
    row = result.scalar_one_or_none()
    if row is not None:
        return Decimal(str(row))
    return None


def sheet_amount_to_usd_cached(
    fx_cache: FxRateCache,
    amount: Decimal | None,
    sheet_currency: str | None,
    on_date: date,
) -> Decimal:
    """Конвертирует сумму из Sheets в USD по предзагруженным курсам."""
    if amount is None:
        return Decimal("0")
    value = Decimal(str(amount))
    if value == 0:
        return Decimal("0")

    kind = normalize_sheet_currency(sheet_currency)
    if kind == "USD":
        return value

    if kind == "RUB":
        rate = fx_cache.rate_on(LABEL_USD_RUB, on_date)
        if rate is None or rate == 0:
            logger.warning(
                "Нет курса %s на %s — fallback %s",
                LABEL_USD_RUB,
                on_date,
                FALLBACK_USD_RUB,
            )
            rate = FALLBACK_USD_RUB
        return value / rate

    rate = fx_cache.rate_on(LABEL_EUR_USD, on_date)
    if rate is None or rate == 0:
        logger.warning(
            "Нет курса %s на %s — fallback %s",
            LABEL_EUR_USD,
            on_date,
            FALLBACK_EUR_USD,
        )
        rate = FALLBACK_EUR_USD
    return value * rate


async def sheet_amount_to_usd(
    db: AsyncSession,
    amount: Decimal | None,
    sheet_currency: str | None,
    on_date: date,
    *,
    fx_cache: FxRateCache | None = None,
) -> Decimal:
    """Конвертирует сумму из Sheets в USD."""
    if fx_cache is not None:
        return sheet_amount_to_usd_cached(fx_cache, amount, sheet_currency, on_date)

    if amount is None:
        return Decimal("0")
    value = Decimal(str(amount))
    if value == 0:
        return Decimal("0")

    kind = normalize_sheet_currency(sheet_currency)
    if kind == "USD":
        return value

    if kind == "RUB":
        rate = await get_rate(db, LABEL_USD_RUB, on_date)
        if rate is None or rate == 0:
            logger.warning(
                "Нет курса %s на %s — fallback %s",
                LABEL_USD_RUB,
                on_date,
                FALLBACK_USD_RUB,
            )
            rate = FALLBACK_USD_RUB
        return value / rate

    rate = await get_rate(db, LABEL_EUR_USD, on_date)
    if rate is None or rate == 0:
        logger.warning(
            "Нет курса %s на %s — fallback %s",
            LABEL_EUR_USD,
            on_date,
            FALLBACK_EUR_USD,
        )
        rate = FALLBACK_EUR_USD
    return value * rate


def crm_amount_to_rub_cached(
    fx_cache: FxRateCache,
    amount: Decimal | None,
    currency: str | None,
    on_date: date,
) -> Decimal:
    """Сумма сделки в ₽: RUB без изменений, USD × курс USD/RUB (ЦБ)."""
    if amount is None:
        return Decimal("0")
    value = Decimal(str(amount))
    if value == 0:
        return Decimal("0")

    kind = normalize_sheet_currency(currency)
    if kind == "RUB":
        return value

    if kind == "USD":
        rate = fx_cache.rate_on(LABEL_USD_RUB, on_date)
        if rate is None or rate == 0:
            logger.warning(
                "Нет курса %s на %s — fallback %s",
                LABEL_USD_RUB,
                on_date,
                FALLBACK_USD_RUB,
            )
            rate = FALLBACK_USD_RUB
        return value * rate

    eur_usd = fx_cache.rate_on(LABEL_EUR_USD, on_date)
    if eur_usd is None or eur_usd == 0:
        eur_usd = FALLBACK_EUR_USD
    usd_rub = fx_cache.rate_on(LABEL_USD_RUB, on_date)
    if usd_rub is None or usd_rub == 0:
        usd_rub = FALLBACK_USD_RUB
    return value * eur_usd * usd_rub


async def crm_amount_to_rub(
    db: AsyncSession,
    amount: Decimal | None,
    currency: str | None,
    on_date: date,
    *,
    fx_cache: FxRateCache | None = None,
) -> Decimal:
    """Сумма сделки в ₽ с учётом валюты (CRM Currency / бюджет)."""
    if fx_cache is not None:
        return crm_amount_to_rub_cached(fx_cache, amount, currency, on_date)

    cache = await preload_fx_rates(db, on_date, on_date)
    return crm_amount_to_rub_cached(cache, amount, currency, on_date)
