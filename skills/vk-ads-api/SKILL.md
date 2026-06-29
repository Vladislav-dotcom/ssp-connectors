---
name: vk-ads-api
description: >-
  VK Ads (myTarget API v2) ETL for SSP Dashboard. Use when implementing, debugging,
  or planning vk_ads_client, vk_ads_mapper, vk_ads_reports, VkAdsConnector,
  vk_ads_* DB models, Alembic migrations, test-vk-ads / sync-vk-ads CLI,
  VK_ADS_ACCESS_TOKEN, OAuth link flow, or marketing sync.
---

# VK Ads API Skill — SSP Dashboard

Документация: [Авторизация](https://target.vk.ru/help/advertisers/api_authorization/ru) · [Статистика v2](https://target.vk.ru/adv/api-marketing/doc/stat-v2) · OAuth: `docs/vk-ads-oauth.md`

## Env

| Env | Назначение |
|-----|------------|
| `VK_ADS_ACCESS_TOKEN` | Bearer-токен |
| `VK_ADS_REFRESH_TOKEN` | refresh для auto-update |
| `VK_ADS_CLIENT_ID` / `VK_ADS_CLIENT_SECRET` | OAuth app из кабинета |
| `VK_ADS_REDIRECT_URI` | redirect для Authorization Code |
| `VK_ADS_AGENCY_CLIENT_NAME` | agency client (optional) |
| `VK_ADS_SANDBOX` | `true` → `target-sandbox.my.com` |
| `VK_ADS_SYNC_START_DATE` | default `2026-01-01` |
| `VK_ADS_DEV_LOOKBACK_DAYS` | default `2` |
| `VK_ADS_SYNC_LOOKBACK_DAYS` | default `3` |
| `VK_ADS_SYNC_CHUNK_DAYS` | default `7` |
| `VK_ADS_STATS_BATCH_SIZE` | default `200` (API max) |

`sync_logs.source` = `vk_ads:{account_key}`

## UI ↔ API

| UI VK Ads | API | Таблица |
|-----------|-----|---------|
| Кампания | `ad_plan` | `vk_ads_ad_plans` |
| Группа объявлений | `campaign` | `vk_ads_campaigns` |
| Объявление | `banner` | `vk_ads_banners` |

## ETL v1

**Справочники:** `GET /api/v2/ad_plans.json`, `campaigns.json`, `banners.json`  
**Статистика:** `GET /api/v2/statistics/banners/day.json` (`metrics=base`)  
**Cursors:** `vk_ads_sync_cursors` (`catalog:*`, `banner_stats_daily`)

## CLI

```bash
uv run python -m app.cli vk-ads-oauth-link
uv run python -m app.cli vk-ads-oauth-exchange --code <code>
uv run python -m app.cli test-vk-ads connection
uv run python -m app.cli test-vk-ads catalog banners
uv run python -m app.cli test-vk-ads stats 2026-05-22 2026-05-24
uv run python -m app.cli sync-vk-ads
uv run python -m app.cli reset-vk-ads-cursors
```

## Sync registration

- `SOURCE_VK_ADS` в `sync/catalog.py`
- `sync_marketing_sources()` после LinkedIn
- Sync page: `page:/departments/marketing/vk-ads` (sources: `vk_ads`, `metrika`, `amocrm`)

## Marketing VK page (UI + reports)

- **UI:** `/departments/marketing/vk-ads/*` — Обзор / Объявления / Воронка / Метрика
- **API:** `/api/v1/reports/marketing-vk/*`
- **Snapshot:** `marketing_vk_daily_snapshot` (миграция `0033`), `account_key` = `main` (см. `vk_ads_reports.account_key()`)
- **UTM:** whitelist `MARKETING_VK_UTM_SOURCE_PATTERNS` (default `vk_ads,mytarget`); каскад атрибуции: `utm_content` → `banner.id` → `campaign.id` → `ad_plan.id`, `utm_campaign` → `campaign.id` → `ad_plan.id` → name-match (`campaign/ad_plan`)
- **Metrika scope:** без фильтров `plan/campaign` используется `utm_source_medium`; при выборе `plan_ids`/`campaign_ids` включается `utm_campaign` match на VK map (`match_utm_to_vk_campaign`) + поле `unmatched_visits` в `/metrika`
- **Report contract:** Ads API отдаёт `impressions/cost/conversions/conversion_rate` (frontend matrix/export используют эти поля); Funnel API отдаёт `by_plan`
- **CRM scope in Ads:** CRM на уровне banner считается только для matched `utm_content` (`banner_id`); plan/group в UI агрегируются суммой banner rows
- **CRM UTM ETL:** `UTM_CONTENT/MEDIUM/TERM` в `amocrm_mapper` + Kommo REFERER fallback (см. skill `amocrm-api`)
- **CLI:** `rebuild-marketing-vk-snapshot`, `research-vk-utm`
- **Env:** `VK_SNAPSHOT_LOOKBACK_DAYS`, `VK_DEV_LOOKBACK_DAYS`, `VK_METRIKA_GOAL_DEFAULT`
