---
name: direct-api
description: >-
  Yandex Direct API v5 ETL for SSP Dashboard. Use when implementing, debugging,
  or planning direct_client, direct_mapper, direct_reports, DirectConnector,
  direct_* DB models, Alembic migrations, test-direct / sync-direct CLI,
  DIRECT_OAUTH_TOKEN, OAuth link flow, Reports AD_PERFORMANCE, or marketing sync.
---

# Yandex Direct API Skill — SSP Dashboard

Документация: [API v5](https://yandex.ru/dev/direct/doc/en/) · [Reports](https://yandex.ru/dev/direct/doc/en/reports.html) · [OAuth](docs/yandex-direct-oauth.md)

## Env

| Env | Назначение |
|-----|------------|
| `DIRECT_OAUTH_TOKEN` | OAuth access_token владельца кабинета |
| `DIRECT_OAUTH_CLIENT_ID` | Client ID для `direct-oauth-link` |
| `DIRECT_CLIENT_LOGIN` | Логин клиента (агентство) → заголовок `Client-Login` |
| `DIRECT_SANDBOX` | `true` → `api-sandbox.direct.yandex.com` |
| `DIRECT_SYNC_START_DATE` | default `2026-01-01` (PROD floor) |
| `DIRECT_DEV_LOOKBACK_DAYS` | default `2` (DEV rolling window) |
| `DIRECT_SYNC_LOOKBACK_DAYS` | default `3` (инкремент overlap) |
| `DIRECT_SYNC_CHUNK_DAYS` | default `7` |
| `DIRECT_CRON_HOUR` / `MINUTE` | cron marketing (вместе с Metrika) |
| `DIRECT_METRIKA_GOAL_DEFAULT` | `491691528` — «Заявка или Квиз» (основные РК) |
| `DIRECT_METRIKA_GOAL_WEBINAR` | `483868034` — lead_submit (вебинар/бот) |
| `DIRECT_METRIKA_GOAL_FOREIGN` | `470270970` — Спасибо INT (СНГ / `[foreign]`) |
| `DIRECT_CAMPAIGN_GOAL_MAP` | `campaign_id:goal_id,...` — точечные override |
| `DIRECT_*_CAMPAIGN_MARKERS` | подстроки в названии кампании |
| `DIRECT_METRIKA_ATTRIBUTION_MODEL` | default `LYDC` |

`sync_logs.source` = `direct:{client_login|main}`

## ETL v1

**Справочники:** `campaigns.get`, `adgroups.get`, `ads.get` → `direct_campaigns`, `direct_ad_groups`, `direct_ads`  
**Статистика:** `AD_PERFORMANCE_REPORT` → `direct_ad_stats_daily` (Date + AdId, все метрики)  
**Cursors:** `direct_sync_cursors` (`catalog:*`, `ad_performance`)

## Квоты

| Лимит | Значение |
|-------|----------|
| Параллельных запросов / рекламодатель | 5 (клиент: 3) |
| Reports req / 10s / user | 20 |
| Offline queue | max 5 отчётов |
| Units (152) | суточный лимит баллов — stop ETL |

Заголовок `Units: spent/available/daily_limit` — логировать.

Reports: HTTP **200** = TSV, **201/202** = poll `retryIn`, **152** = units exhausted.

## CLI

```bash
uv run python -m app.cli direct-oauth-link
uv run python -m app.cli test-direct connection
uv run python -m app.cli test-direct catalog campaigns
uv run python -m app.cli test-direct report 2026-05-22 2026-05-23
uv run python -m app.cli sync-direct
uv run python -m app.cli reset-direct-cursors
```

## Sync registration

- `SOURCE_DIRECT` в `sync/catalog.py`
- `sync_runner` + `scheduler.sync_marketing_sources()` (Metrika + Direct)
- UI / sync_page seed — **не в v1**
