---
name: amocrm-api
description: >-
  amoCRM and Kommo CRM API v4 ETL for SSP Dashboard. Use when implementing,
  debugging, or planning amocrm_client, amocrm_mapper, AmoCrmConnector,
  amocrm_* DB models, Alembic migrations, test-amocrm CLI, scheduler sync,
  long-lived Bearer tokens, kommo.com subdomain, entity uid prefixes (amo_/kommo_),
  PII blacklist, EAV custom fields for leads only, or /departments/sales data layer.
---

# amoCRM / Kommo API Skill — SSP Dashboard

**При любых правках `amocrm_client.py`, `amocrm_mapper.py`, `amocrm.py`, моделей `amocrm_*`, миграций, тестов amoCRM, CLI `test-amocrm`, `scheduler` (AmoCrmConnector) — сначала прочитай этот skill и план коннектора.**

**Автоматически при задачах:** коннектор amoCRM, отдел продаж (данные CRM), sync `amocrm:amo` / `amocrm:kommo`, конфиденциальные поля контактов, два аккаунта в одной БД.

Документация: [API Reference](https://www.amocrm.ru/developers/content/crm_platform/api-reference) · [OAuth / долгосрочные токены](https://www.amocrm.ru/developers/content/oauth/step-by-step) · [Ограничения 7 RPS](https://www.amocrm.ru/developers/content/api/recommendations).

Сверяйся с планом: `.cursor/plans/amocrm_connector_plan_*.plan.md` (матрица полей, PII).

## Два аккаунта, один коннектор

| `account_key` | Base URL | Env |
|---------------|----------|-----|
| `amo` | `https://{subdomain}.amocrm.ru` | `AMOCRM_AMO_SUBDOMAIN`, `AMOCRM_AMO_ACCESS_TOKEN` |
| `kommo` | `https://{subdomain}.kommo.com` | `AMOCRM_KOMMO_SUBDOMAIN`, `AMOCRM_KOMMO_ACCESS_TOKEN` |

- API v4 идентично; отличается только хост.
- **Все ссылки — через `*_uid`**, не голые `status_id` / `pipeline_id` из CRM.
- Хелпер `crm_uid(account_key, kind, external_id)` в `amocrm_uid.py` (см. план).
- kind: `lead`, `contact`, `company`, `user`, `pipeline`, `status`, `tag`, `task`, `event`, `note`, `cf`, `loss_reason`, `source`.
- Примеры: `amo_lead_19619`, `amo_status_{pipeline_ext}_142` (не `amo_status_142` — коллизия между воронками), `amo_event_01pz…`.
- Хелпер `status_crm_uid(account_key, pipeline_external_id, status_external_id)` в `amocrm_uid.py`.
- PK справочников: `status_uid`, `pipeline_uid`; leads: `status_uid`, `pipeline_uid`, `responsible_user_uid`.
- `leads_history`: `status_before_uid`, `status_after_uid`, `pipeline_uid`, `lead_uid`, `event_uid`.
- Пустой токен → skip аккаунта (как Finolog).

## Аутентификация

- **Долгосрочный access token** (вкладка «Ключи» интеграции, 1 день — 5 лет, без refresh).
- Заголовок: `Authorization: Bearer {token}`.
- Не использовать устаревший API-key пользователя.

## Лимиты и клиент

- **7 запросов/сек** на subdomain (token bucket в `amocrm_client`).
- Пагинация: `limit=250` (leads/contacts/…), events `limit=100`.
- Retry на 429 с backoff.
- Коннектор в `scheduler` — **последним** после Finolog/CBR/Sheets (долгий первый прогон).

## Окна синхронизации

| Режим | PROD | DEV |
|-------|------|-----|
| **Первый прогон** (cursor пуст) | с `AMOCRM_SYNC_START_DATE` (2026-01-01) | `AMOCRM_DEV_HISTORY_MONTHS` (2 мес) |
| **Hourly** | дельта: `max(floor, min(cursor−overlap, now−LOOKBACK))` | то же |
| `AMOCRM_SYNC_LOOKBACK_HOURS` | default **6** (защита от пропущенных scheduler) | |

| Сущность | Примечание |
|----------|------------|
| leads, contacts, companies, tasks | `filter[updated_at][from]` + cursor |
| `amocrm_leads_history` | только `lead_status_changed`, cursor по `created_at` |
| `amocrm_events` | прочие типы; **без DELETE** в БД при sync |
| notes (call_*) | cursor `notes_leads` / `notes_contacts` / `notes_companies` по `created_at`; legacy `notes` подхватывается |
| pipelines, users, CF, tags | полный снимок |

Инкремент: `amocrm_sync_cursors` (checkpoint каждые `AMOCRM_CURSOR_EVERY_PAGES` страниц — resume после рестарта без truncate). Links: bulk только для lead_id из прогона; `sync-amocrm --full-links` — все leads из БД.

### HTTP v2 (клиент)

| Env | default | Назначение |
|-----|---------|------------|
| `AMOCRM_RPS` | 7 | средний лимит запросов/с |
| `AMOCRM_RATE_BURST` | 10 | token bucket burst |
| `AMOCRM_PIPELINE_INFLIGHT` | 3 | параллельных страниц в полёте |
| `AMOCRM_UPSERT_EVERY_PAGES` | 5 | upsert в БД раз в N страниц (фоновый writer) |
| `AMOCRM_CURSOR_EVERY_PAGES` | 5 | commit cursor в БД раз в N страниц |

`truncate-amocrm` — только CLI вручную; рестарт DEV **не** очищает БД.

Удалённые: `only_deleted=true` → **hard delete** в БД по uid.

## Хранение данных (объём БД)

Ориентир: **до ~1.5 GB** на все `amocrm_*` при двух аккаунтах; при 22 GB на сервере — запас большой. Не хранить полный JSON ответа.

- **Нет `raw_json`** на leads/contacts/companies/tasks (в отличие от Finolog `orders`).
- **`amocrm_events`:** только upsert, накопление (purge отключён).
- **EAV select:** в значениях — `enum_id` (int), подписи enum только в `amocrm_custom_fields.enums`.
- **EAV replace:** при upsert lead — delete старых values по `entity_uid`, затем insert актуальных.
- **Индексы:** целевые под дашборды (`account_key` + период/воронка/менеджер/entity_uid) — в миграции v1, не урезать ради «экономии».
- **Колонки** — только поля из матрицы плана.
- **EAV** — только `entity_type=lead`, типы: `text`, `numeric`, `select`, `date`, `checkbox`, `url`.
- Связи: `amocrm_entity_links` через **массовый** `GET /api/v4/leads/links?filter[entity_id][]=…` (пакеты по 50 lead), не N× `GET …/leads/{id}/links`.

## PII — обязательный blacklist (mapper)

Никогда не писать в БД (коды полей, регистронезависимо):

`PHONE`, `EMAIL`, `IM`, `WEB`, `ADDRESS`, `POSITION`, `BIRTHDAY`, `PASSPORT`, `INN`, `KPP`, `OGRN`, `BANK`, `TRACKING`

Типы полей — пропуск: `multitext`, `file`, `tracking_data`, `linked_entity`, `chained_list`, `smart_address`, `legal_entity`, `payer`, `category`.

**Исключение для маркетинг-отчётов:** из `tracking_data` сохраняются только UTM-коды из whitelist `UTM_TRACKING_FIELD_CODES` в `amocrm_mapper.py`:

`UTM_SOURCE`, `UTM_CAMPAIGN`, `UTM_CONTENT`, `UTM_MEDIUM`, `UTM_TERM`

Kommo: если в API нет tracking UTM, `_append_kommo_utm_from_referer` дополняет все 5 параметров из поля REFERER (url).

Проверка наполнения после backfill:

```sql
SELECT field_uid, count(*) FROM amocrm_custom_field_values
WHERE field_uid IN (
  'amo_cf_542511','amo_cf_542515','amo_cf_542519','amo_cf_542513','amo_cf_542517',
  'kommo_cf_1151016','kommo_cf_1151014','kommo_cf_1151010','kommo_cf_1151012','kommo_cf_1151018'
) GROUP BY 1 ORDER BY 1;
```

SQL-хелперы отчётов: `backend/app/services/marketing_utm.py` (`effective_utm_*_expr`, `apply_utm_joins(include_content=True)`).

### Контакты

- **Не парсить** `custom_fields_values` (телефон/email даже если API вернул).
- **Не хранить** ФИО (`name`, `first_name`, `last_name`).
- Хранить: `external_id`, uid, `responsible_user_id`, даты, `is_deleted`.

### Пользователи CRM

- Запрос: `GET /api/v4/users?with=group` (имя группы в `_embedded.groups[]`).
- Хранить: `name`, `is_active`, `group_external_id` (из `rights.group_id`, fallback `group_id`), `group_name` (match по id в embedded, иначе `groups[0].name`, иначе NULL).
- **Не хранить** `email`.

### Примечания звонков (`call_in`, `call_out`)

- ETL: только `filter[note_type]=call_in,call_out` (не все типы notes).
- Хранить: `duration_sec`, `call_status` (int из `params.call_status`, NULL если ключа нет), `call_source`, даты, `responsible_user_id`, привязка к entity.
- **Не хранить** `params.phone`, `params.uniq`, `call_result` (текст).
- Метрика «Дозвоны»: `call_status = 4` AND `duration_sec > 60`.

### `amocrm_leads_history`

- Только `lead_status_changed`, окно **2 года**.
- Колонки: `event_uid` (PK), `lead_uid`, `lead_external_id`, `created_at`, `status_before_uid`, `status_after_uid`, `pipeline_uid`, `created_by_uid`.
- Парсинг: `crm_uid(account, "status", value_*[0].lead_status.id)`, `crm_uid(account, "pipeline", pipeline_id)`.
- **Не дублировать** в `amocrm_events`.

### События (`amocrm_events`)

- Прочие типы, **3 месяца**; `changes_json` max 2 KB.

## Ключевые эндпоинты

| Данные | Метод |
|--------|--------|
| Проверка | `GET /api/v4/account` |
| Воронки | `GET /api/v4/leads/pipelines` |
| Сделки | `GET /api/v4/leads` |
| Контакты | `GET /api/v4/contacts` |
| Компании | `GET /api/v4/companies` |
| Связи | `GET /api/v4/links` |
| Задачи | `GET /api/v4/tasks` |
| История этапов | `GET /api/v4/events?filter[type]=lead_status_changed&filter[entity]=lead` → `amocrm_leads_history` |
| События (прочие) | `GET /api/v4/events` (без `lead_status_changed`) |
| Примечания | `GET /api/v4/{leads\|contacts\|companies}/notes?filter[note_type]=call_in,call_out` |
| Поля | `GET /api/v4/{leads\|contacts\|companies}/custom_fields` |
| Пользователи | `GET /api/v4/users?with=group` |

Leads list: **без** `with=catalog_elements`. Для имён source/loss_reason — точечная денормализация `name` в колонки, не весь `_embedded`.

## Код в репозитории (целевая структура)

| Файл | Назначение |
|------|------------|
| `backend/app/connectors/amocrm_client.py` | HTTP, throttle, pagination |
| `backend/app/connectors/amocrm_mapper.py` | API → dict, PII, EAV, uid |
| `backend/app/connectors/amocrm.py` | `AmoCrmConnector`, SyncLog `amocrm:amo` / `amocrm:kommo` |
| `backend/app/db/models/amocrm_*.py` | ORM |
| `backend/tests/unit/test_amocrm_*.py` | mapper, blacklist, uid |

CLI: `uv run python -m app.cli test-amocrm [amo\|kommo] [entity] [limit]` — без БД.

## Связанные skills

- **`backend-dev`** — слои, Alembic, `BaseConnector`, upsert, scheduler.
- **`deployment`** — redeploy DEV **только после того, как пользователь подтвердил** заполнение `AMOCRM_*` в `.env`.
- **DEV:** реальный API, `AMOCRM_DEV_HISTORY_MONTHS=2`, `truncate-amocrm` перед первым тестовым sync.
- **Не смешивать с `finolog-api`** — источники независимы.

## История изменений skill

| Дата | Изменение |
|------|-----------|
| 2026-05-21 | Создан: dual account amo/kommo, long-lived token, PII, field matrix, no raw_json |
| 2026-05-22 | `amocrm_users.group_name` (`with=group`, `rights.group_id`); `amocrm_notes.call_status` (`params.call_status`); backfill: `sync-amocrm --only reference` / `--only notes` (+ сброс cursors notes); `--from STEP` = с этого шага до конца |
| 2026-05-28 | UTM tracking whitelist: 5 полей (SOURCE/CAMPAIGN/CONTENT/MEDIUM/TERM); Kommo REFERER fallback; `marketing_utm.py` content/medium/term expr |
