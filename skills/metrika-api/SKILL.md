---
name: metrika-api
description: >-
  Yandex Metrika Reports/Management API ETL for SSP Dashboard. Use when implementing,
  debugging, or planning metrika_client, metrika_mapper, metrika_reports, MetrikaConnector,
  metrika_* DB models, Alembic migrations, test-metrika CLI, scheduler sync_marketing,
  METRIKA_OAUTH_TOKEN, counter IDs, quota 429 handling, chunk sync, or /departments/marketing data layer.
---

# Yandex Metrika API Skill — SSP Dashboard

**При правках `metrika_client.py`, `metrika_mapper.py`, `metrika_reports.py`, `metrika.py`, моделей `metrika_*`, CLI `test-metrika` / `reset-metrika-cursors`, cron marketing — сначала прочитай этот skill.**

Документация: [Reports API](https://yandex.ru/dev/metrika/doc/api2/api_v1/intro.html) · [Management API](https://yandex.ru/dev/metrika/doc/management/intro.html)

## Счётчики и env

| Env | Назначение |
|-----|------------|
| `METRIKA_OAUTH_TOKEN` | OAuth-токен (только через `settings`) |
| `METRIKA_COUNTER_RU_ID` / `METRIKA_COUNTER_INTL_ID` | ID счётчиков |
| `METRIKA_SYNC_START_DATE` | default `2026-01-01` — первый прогон |
| `METRIKA_SYNC_LOOKBACK_DAYS` | default `3` — перекрытие при инкременте |
| `METRIKA_SYNC_CHUNK_DAYS` | default `31` — размер чанка Reports API |
| `METRIKA_TIMEZONE` | `Europe/Moscow` |
| `METRIKA_CRON_HOUR` / `METRIKA_CRON_MINUTE` | ночной cron (03:00 МСК) |

`sync_logs.source` = `metrika:{counter_id}`.

## Каталог отчётов (8 CORE)

Все dimension-отчёты: **`ym:s:date` первым dimension**, `include_undefined=yes`.

| report_key | dimensions (после date) |
|------------|-------------------------|
| `utm_source_medium` | UTMSource, UTMMedium |
| `utm_campaign` | UTMCampaign |
| `traffic_sources` | lastTrafficSource |
| `geo_country` | regionCountry |
| `tech_devices` | deviceCategory |
| `tech_platforms` | operatingSystemRoot |
| `audience_age` | ageInterval |
| `audience_gender` | gender |

Плюс `daily_totals` через `/stat/v1/data/bytime` (без dimensions).

Метрики daily: `visits, users, bounceRate, pageDepth, avgVisitDurationSeconds`.

## Квоты и ошибки

| Лимит | Значение |
|-------|----------|
| Запросов / сутки на UID | 5000 |
| Запросов / 5 мин | 200 (клиент держит ~180) |
| Параллельных | 3 (клиент: 2) |

Классификация в `metrika_client.classify_http_error`:

- **429 + `quota_requests_by_uid`** → `MetrikaDailyQuotaExceeded` — **без retry**, stop ETL
- **429 прочие / 420** → `MetrikaRateLimitError` — backoff + jitter, до 4 попыток
- **5xx** → `MetrikaServerError` — retry
- **401/403/404** → `MetrikaClientError` — fail fast

## ETL-поток (`metrika.py`)

1. `begin_sync_log` + event `started`
2. По каждому counter → `daily_totals` + 8 report_key
3. `iter_date_chunks(start, end, METRIKA_SYNC_CHUNK_DAYS)` — один HTTP на чанк (не per-day)
4. После каждого чанка: upsert → commit → cursor `metrika_sync_cursors`
5. Event `progress` per report_key; `warning` на skipped chunk
6. `finish_sync_log`: `success` | `partial_success` | `error`

Mapper: `report_date` из `ym:s:date`, `dimension_key` без даты.

## CLI

```bash
uv run python -m app.cli test-metrika counters
uv run python -m app.cli test-metrika goals [counter_id]
uv run python -m app.cli test-metrika report <counter> <report_key> <date1> <date2>
uv run python -m app.cli reset-metrika-cursors   # полный перезапуск ETL
```

## Sync events / админка

- `sync_events` — timeline внутри запуска
- `sync_logs.trigger` = `scheduled` | `manual` | `cli`
- Ручной sync: `POST /sync?scope=marketing&triggered_from=/departments/marketing`
- Admin: `GET /admin/sync` (`latest` + `last_success`), `GET /admin/sync/logs/{id}/events`

## Оценка запросов

~84 базовых запроса на 2 счётчика (2026-01-01 … вчера, chunk 31 день) vs ~4300 в старом per-day × 15 отчётов.

## Безопасность

- Токен только из `settings.METRIKA_OAUTH_TOKEN`
- Не логировать OAuth в ERROR/WARNING
- SQL только через ORM
