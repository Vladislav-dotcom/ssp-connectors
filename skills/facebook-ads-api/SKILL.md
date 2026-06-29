---
name: facebook-ads-api
description: >-
  Meta Marketing API (Facebook Ads) ETL for SSP Dashboard. Use when implementing,
  debugging, or planning facebook_ads_client, facebook_ads_mapper, facebook_ads_reports,
  FacebookAdsConnector, facebook_* DB models, Alembic migrations, test-facebook-ads /
  sync-facebook-ads CLI, FACEBOOK_ADS_ACCESS_TOKEN, System User auth, Insights API,
  or marketing sync.
---

# Facebook Ads API Skill — SSP Dashboard

Документация: [Marketing API](https://developers.facebook.com/docs/marketing-api/) · [Insights](https://developers.facebook.com/docs/marketing-api/insights) · [Auth](docs/facebook-ads-oauth.md)

## Env

| Env | Назначение |
|-----|------------|
| `FACEBOOK_ADS_ACCESS_TOKEN` | System User или long-lived user token |
| `FACEBOOK_ADS_APP_ID` / `SECRET` | appsecret_proof, OAuth exchange |
| `FACEBOOK_ADS_API_VERSION` | default `v21.0` |
| `FACEBOOK_SYNC_START_DATE` | default `2026-01-01` (PROD floor) |
| `FACEBOOK_DEV_LOOKBACK_DAYS` | default `2` (DEV rolling window) |
| `FACEBOOK_SYNC_LOOKBACK_DAYS` | default `3` (инкремент overlap) |
| `FACEBOOK_SYNC_CHUNK_DAYS` | default `7` |
| `FACEBOOK_ACCOUNT_NAME_FILTER` | CSV: `AW,Another World` |
| `FACEBOOK_TIMEZONE` | default `Europe/Moscow` |

`sync_logs.source` = `facebook_ads:{ad_account_id}`

## ETL v1

**Discovery:** `GET /me/adaccounts` → filter by name  
**Справочники:** campaigns, adsets, ads → `facebook_campaigns`, `facebook_ad_sets`, `facebook_ads`  
**Статистика:** Insights `level=ad`, `time_increment=1` → `facebook_ad_stats_daily`  
**Cursors:** `facebook_sync_cursors` per ad account (`catalog:*`, `ad_insights_daily`)

## Квоты

| Лимит | Действие |
|-------|----------|
| `x-fb-ads-insights-throttle` app_id_util_pct ≥ 90 | sleep/backoff |
| error_code 4 | retry с backoff |
| error 100 subcode 1487534 | меньший chunk / async POST insights |
| OAuthException 190 | fail fast, regen token |

Sync first (GET), fallback async job (POST → poll → paginate results).

## CLI

```bash
uv run python -m app.cli test-facebook-ads connection
uv run python -m app.cli test-facebook-ads accounts
uv run python -m app.cli test-facebook-ads catalog <act_id> campaigns|adsets|ads
uv run python -m app.cli test-facebook-ads insights <act_id> 2026-05-24 2026-05-25
uv run python -m app.cli sync-facebook-ads
uv run python -m app.cli reset-facebook-ads-cursors
uv run python -m app.cli facebook-ads-oauth-link
```

## Sync registration

- `SOURCE_FACEBOOK_ADS` в `sync/catalog.py`
- `sync_runner` + `scheduler.sync_marketing_sources()` (Metrika + Direct + Facebook)
- UI / sync_page seed — **не в v1**

## PROD: EU Ads worker

С RU VPS Meta недоступна. PROD: ETL на EU (`connectors.another-world.com`), RU делегирует через `CONNECTORS_WORKER_URL`.

- Worker: `backend/app/worker_main.py`, деплой `workers/connectors/`
- Док: `docs/ads-eu-worker-deploy.md`
- RU `.env`: `CONNECTORS_WORKER_*`; токены `FACEBOOK_*` только на EU
- CLI `test-facebook-ads connection` / `sync-facebook-ads` → HTTP на worker, если URL задан
