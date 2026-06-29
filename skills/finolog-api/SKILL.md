# Finolog API Skill — SSP Dashboard

**При любых правках `backend/app/connectors/finolog.py`, `finolog_client.py`, тестов Finolog или CLI `test-finolog` — сначала прочитать этот skill.**

**Автоматически при задачах ФРОНТ/БЭК:** категории Finolog → `Article.name`; бэк-выручка — income-транзакции без заказа, сумма `finolog_pnl_net_amount` (`base_value − base_vat`); фронт — `orders` по отгрузке.

Документация в браузере: [api.finolog.ru/docs](https://api.finolog.ru/docs/).

## Аутентификация

- Заголовок **`Api-Token`**: значение токена из кабинета Finolog (профиль).
- Альтернатива: query-параметр `api_token` (в коде не используем).
- Не использовать `Authorization: Bearer`.

## Базовый URL

- Рабочий хост: **`https://api.finolog.ru/v1`** (путь `/currency`, `/biz/{id}/...` относительно этой базы).
- URL вида `https://finolog.ru/api/v1` отдаёт **404** на `/currency` — в проекте [`backend/app/finolog_urls.py`](backend/app/finolog_urls.py) выполняется подмена на `api.finolog.ru`.

## Переменные окружения

```env
FINOLOG_API_URL=https://api.finolog.ru/v1
FINOLOG_API_TOKEN=<токен>
FINOLOG_BIZ_ID=<id бизнеса>
```

## Эндпоинты снимка (используются в `FinologClient.fetch_snapshot`)

| Данные | Метод и путь |
|--------|----------------|
| Валюты | `GET /v1/currency` (без `biz_id`) |
| Счета | `GET /v1/biz/{biz_id}/account` |
| Статьи (категории) | `GET /v1/biz/{biz_id}/category` |
| Операции | `GET /v1/biz/{biz_id}/transaction` |
| Контрагенты | `GET /v1/biz/{biz_id}/contractor` |
| Заказы | `GET /v1/biz/{biz_id}/orders/order` (пагинация `list_all_pages`; сумма в `package.base_total_price`) |

## Заказы — дата и сумма отгрузки (ОПИУ «по отгрузкам»)

Вкладка Finolog **«ПО ОТГРУЗКАМ»** ≠ дата создания заказа (`date`).

| Поле API | Назначение |
|----------|------------|
| `shipped_at` | Дата отгрузки (приоритет для `orders.order_date`) |
| `documents[]` где `kind=shipment` | `date` — дата отгрузки; `package.base_total_price` — сумма в USD |
| `shipment` | Сумма отгрузки на верхнем уровне (fallback) |

**Не использовать** для `order_date`: `date`, `created_at` (это момент создания заказа в системе).

Маппер: [`finolog_mapper.py`](backend/app/connectors/finolog_mapper.py) — `_order_shipment_date`, `_order_shipment_usd`.

## Заказы — поля категории (исследование API, 2026-05)

В ответе `GET /biz/{biz_id}/orders/order` для типичного пауш-заказа:

| Приоритет | Поле | Наблюдение |
|-----------|------|------------|
| 1 | `category` / `category_id` | В DEV **отсутствуют** у всех 443 заказов |
| 2 | `package.items[].item_name`, `item.name` | Услуга «Паушальный взнос»; различие РФ/МИР по **`item_id`** |
| 3 | `attribute_values` | Часто пустой массив `[]` |
| 4 | `segment`, `project`, `contractor` | На верхнем уровне заказа обычно нет |

**Маппинг в ETL** ([`app/utils/order_category.py`](backend/app/utils/order_category.py)):

- Пауш-item + `item_id` из справочника `PAUSH_RF_ITEM_IDS` → `Паушальный платеж РФ`
- Пауш-item иначе → `Паушальный платеж зарубеж`
- Дополнительно: `segment` / `attribute_values` / `contractor` (если появятся)
- Колонки БД: `orders.category_name`, `orders.finolog_category_id`; `raw_json` целиком

CLI: `test-finolog [N]` — в конце блок **orders mapped preview** (5 строк с `category_name`).
| Обязательства | `GET /v1/biz/{biz_id}/contractor/{contractor_id}/debt` (для каждого контрагента; в снимке — до 50 по умолчанию) |

## Формат ответа

- Часто тело обёрнуто в **`{ "result": ... }`**.
- Списки приводим функцией `as_list()` в [`finolog_client.py`](backend/app/connectors/finolog_client.py) (также ключи `data`, `items`, `rows`, `records`).
- Транзакции и заказы: `list_all_pages` (`page`/`limit`, до 500 стр.). Остальные списки — один GET (`fetch_list`), если API отдаёт всё сразу.

## Код в репозитории

| Файл | Назначение |
|------|------------|
| [`backend/app/connectors/finolog_client.py`](backend/app/connectors/finolog_client.py) | HTTP, без импорта БД (CLI, тесты) |
| [`backend/app/connectors/finolog.py`](backend/app/connectors/finolog.py) | `FinologConnector` → scheduler (parse/load в БД) |
| [`backend/app/connectors/finolog_mapper.py`](backend/app/connectors/finolog_mapper.py) | Маппинг category/transaction → ORM |
| [`backend/app/finolog_settings.py`](backend/app/finolog_settings.py) | `FinologCliSettings` для CLI без `DATABASE_URL` |
| [`backend/app/finolog_urls.py`](backend/app/finolog_urls.py) | Нормализация устаревшего URL |

## История изменений skill

| Дата | Изменение |
|------|-----------|
| 2026-05-15 | Заготовка |
| 2026-05-16 | Заполнено: Api-Token, api.finolog.ru, таблица эндпоинтов, долги по контрагентам |
| 2026-05-19 | Заказы: нет `category` в API; пауш по `package.items` + `item_id` → `category_name` в БД |
| 2026-05-19 | ОПИУ по отгрузкам: `order_date` ← `shipped_at` / document shipment `date`; сумма ← document `base_total_price` |
