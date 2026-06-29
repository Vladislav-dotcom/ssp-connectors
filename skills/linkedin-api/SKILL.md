---
name: linkedin-api
description: >-
  LinkedIn Marketing API ETL for SSP Dashboard. Use when implementing, debugging,
  or planning linkedin_client, linkedin_mapper, linkedin_reports, LinkedInConnector,
  linkedin_* DB models, Alembic migrations, test-linkedin / sync-linkedin CLI,
  LINKEDIN_OAUTH_TOKEN, OAuth link flow, adAnalytics CREATIVE DAILY, or marketing sync.
---

# LinkedIn Ads API Skill — SSP Dashboard

Документация: [Marketing API](https://learn.microsoft.com/en-us/linkedin/marketing/) · [Reporting](https://learn.microsoft.com/en-us/linkedin/marketing/integrations/ads-reporting/ads-reporting) · [OAuth](docs/linkedin-ads-oauth.md)

## Env

| Env | Назначение |
|-----|------------|
| `LINKEDIN_OAUTH_TOKEN` | Access token (member OAuth) |
| `LINKEDIN_OAUTH_REFRESH_TOKEN` | Refresh token |
| `LINKEDIN_OAUTH_CLIENT_ID` / `SECRET` | OAuth app |
| `LINKEDIN_OAUTH_REDIRECT_URI` | default Postman callback |
| `LINKEDIN_AD_ACCOUNT_IDS` | optional CSV whitelist |
| `LINKEDIN_API_VERSION` | default `202605` |
| `LINKEDIN_SYNC_START_DATE` | default `2026-01-01` (PROD floor) |
| `LINKEDIN_DEV_LOOKBACK_DAYS` | default `2` (DEV rolling window) |
| `LINKEDIN_SYNC_LOOKBACK_DAYS` | default `3` (инкремент overlap) |
| `LINKEDIN_SYNC_CHUNK_DAYS` | default `7` |

`sync_logs.source` = `linkedin:{account_id}`

## ETL v1

**Discovery:** `GET /rest/adAccounts?q=search&search.test=false` (+ optional `LINKEDIN_AD_ACCOUNT_IDS`)  
**Справочники:** campaign_groups, campaigns, creatives  
**Статистика:** `adAnalytics` `q=analytics` `pivot=CREATIVE` `timeGranularity=DAILY` → `linkedin_creative_stats_daily`  
**Cursors:** `linkedin_sync_cursors` (`catalog:*`, `stats:creative_daily`)

## Квоты

| Лимит | Значение |
|-------|----------|
| Dev tier | 500 calls/app/24h |
| adAnalytics | max 15k elements/response |
| Throttle | 45M metric values / 5 min → 429 |

## CLI

```bash
uv run python -m app.cli linkedin-oauth-link
uv run python -m app.cli linkedin-oauth-exchange --code <code>
uv run python -m app.cli linkedin-oauth-refresh
uv run python -m app.cli test-linkedin connection
uv run python -m app.cli test-linkedin catalog campaigns 123456789
uv run python -m app.cli test-linkedin report 123456789 2026-05-24 2026-05-25
uv run python -m app.cli sync-linkedin
uv run python -m app.cli reset-linkedin-cursors
```

## Sync registration

- `SOURCE_LINKEDIN` в `sync/catalog.py`
- `sync_runner` + `scheduler.sync_marketing_sources()` (после X Ads)
- UI / sync_page seed — **не в v1**

## PROD: EU Ads worker

PROD: `LINKEDIN_*` на EU VPS; RU — `CONNECTORS_WORKER_URL`. См. `docs/ads-eu-worker-deploy.md`, `backend/app/worker_main.py`.
