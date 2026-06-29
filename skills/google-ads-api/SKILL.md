---
name: google-ads-api
description: >-
  Google Ads API v22 GAQL ETL for SSP Dashboard. Use when implementing, debugging,
  or planning gads_client, gads_mapper, gads_reports, GadsConnector, gads_* DB
  models, migration 0026, test-gads / sync-gads CLI, GADS_OAUTH_REFRESH_TOKEN,
  developer token, or marketing sync.
---

# Google Ads API Skill — SSP Dashboard

Документация: [Google Ads API](https://developers.google.com/google-ads/api/docs/start) · [GAQL](https://developers.google.com/google-ads/api/docs/query/overview) · [OAuth — инструкция для маркетолога](docs/google-ads-oauth.md)

## Env

| Env | Назначение |
|-----|------------|
| `GADS_DEVELOPER_TOKEN` | Developer token (22 chars) |
| `GADS_OAUTH_CLIENT_ID` / `SECRET` | OAuth Desktop app |
| `GADS_OAUTH_REFRESH_TOKEN` | Refresh token владельца кабинета |
| `GADS_CUSTOMER_ID` | Client customer ID (10 цифр, без `-`) |
| `GADS_LOGIN_CUSTOMER_ID` | MCC (manager) ID; обязателен если client под MCC (напр. `5798285098`) |
| `GADS_SYNC_START_DATE` | default `2026-01-01` (PROD floor) |
| `GADS_DEV_LOOKBACK_DAYS` | default `2` (DEV rolling window) |
| `GADS_SYNC_LOOKBACK_DAYS` | default `3` (инкремент overlap) |
| `GADS_SYNC_CHUNK_DAYS` | default `7` |
| `GADS_API_VERSION` | default `v22` (v18/v19 sunset) |

`sync_logs.source` = `google_ads:{customer_id}`

## ETL v1

**Справочники (GAQL):** `campaign`, `ad_group`, `ad_group_ad` → `gads_campaigns`, `gads_ad_groups`, `gads_ads`  
**Статистика:** `ad_group_ad` + `segments.date` → `gads_ad_stats_daily`  
**Cursors:** `gads_sync_cursors` (`catalog:*`, `ad_performance`)

## Квоты

| Лимит | Значение |
|-------|----------|
| Basic Access | 15 000 operations/day |
| 1 SearchStream | 1 operation |
| RESOURCE_EXHAUSTED | stop ETL, partial_success |

## CLI

```bash
uv run python -m app.cli gads-oauth-link
uv run python -m app.cli test-gads connection
uv run python -m app.cli test-gads catalog campaigns
uv run python -m app.cli test-gads report 2026-05-23 2026-05-24
uv run python -m app.cli sync-gads
uv run python -m app.cli reset-gads-cursors
```

## Sync registration

- `SOURCE_GOOGLE_ADS` в `sync/catalog.py`
- `sync_runner` + `scheduler.sync_marketing_sources()` (Metrika + Direct + Facebook + Google Ads)
- UI / sync_page seed — **не в v1**

## PROD: EU Ads worker

PROD: `GADS_*` на EU VPS; RU — `CONNECTORS_WORKER_URL`. См. `docs/ads-eu-worker-deploy.md`, `backend/app/worker_main.py`.
