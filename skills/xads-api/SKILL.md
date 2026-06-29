---
name: xads-api
description: >-
  X Ads API ETL for SSP Dashboard. Use when implementing, debugging,
  or planning xads_client, xads_mapper, xads_reports, XadsConnector,
  xads_* DB models, Alembic migrations, test-xads / sync-xads CLI,
  XADS_* OAuth 1.0a, or marketing sync.
---

# X Ads API Skill — SSP Dashboard

Документация: [Ads API](https://docs.x.com/x-ads-api/introduction) · [Analytics](https://docs.x.com/x-ads-api/analytics) · [Auth](docs/x-ads-oauth.md)

## Env

| Env | Назначение |
|-----|------------|
| `XADS_API_KEY` / `XADS_API_SECRET` | Consumer key/secret (OAuth 1.0a) |
| `XADS_ACCESS_TOKEN` / `XADS_ACCESS_TOKEN_SECRET` | User tokens от владельца кабинета |
| `XADS_ACCOUNT_ID` | base36 ad account id |
| `XADS_API_VERSION` | default `12` |
| `XADS_SANDBOX` | `true` → `ads-api-sandbox.x.com` |
| `XADS_SYNC_START_DATE` | default `2026-01-01` (PROD floor) |
| `XADS_DEV_LOOKBACK_DAYS` | default `2` (DEV rolling window) |
| `XADS_SYNC_LOOKBACK_DAYS` | default `3` (инкремент overlap) |
| `XADS_SYNC_CHUNK_DAYS` | default `7` (≤90 для async jobs) |

`sync_logs.source` = `xads:{account_id}`

## ETL v1

**Справочники:** campaigns, line_items, promoted_tweets → `xads_*`  
**Статистика:** async jobs `entity=PROMOTED_TWEET`, `granularity=DAY`, `metric_groups=ENGAGEMENT,BILLING` → `xads_ad_stats_daily`  
**Cursors:** `xads_sync_cursors` (`catalog:*`, `stats:promoted_tweet_day`)

## Квоты

| Лимит | Действие |
|-------|----------|
| `x-account-rate-limit-*` | backoff при remaining низкий |
| HTTP 429 | retry с exponential backoff |
| Async jobs | max 20 `entity_ids` / job; 100 concurrent jobs / account |
| `UNAUTHORIZED_CLIENT_APPLICATION` | fail fast — нужен Ads API approval |

## CLI

```bash
uv run python -m app.cli xads-oauth-link
uv run python -m app.cli test-xads connection
uv run python -m app.cli test-xads catalog campaigns
uv run python -m app.cli test-xads stats 2026-05-24 2026-05-25
uv run python -m app.cli sync-xads
uv run python -m app.cli reset-xads-cursors
```

## Sync registration

- `SOURCE_XADS` в `sync/catalog.py`
- `sync_runner` + `scheduler.sync_marketing_sources()` (после Gads)
- UI / sync_page seed — **не в v1**

## PROD: EU Ads worker

PROD: `XADS_*` на EU VPS; RU — `CONNECTORS_WORKER_URL`. См. `docs/ads-eu-worker-deploy.md`, `backend/app/worker_main.py`.
