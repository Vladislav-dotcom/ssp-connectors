# ssp-amocrm

Snapshot коннектора amoCRM / Kommo API v4.

## Env

| Переменная | Описание |
|------------|----------|
| `AMOCRM_AMO_SUBDOMAIN` | Поддомен amocrm.ru |
| `AMOCRM_AMO_ACCESS_TOKEN` | Bearer token (amo) |
| `AMOCRM_KOMMO_SUBDOMAIN` | Поддомен kommo.com |
| `AMOCRM_KOMMO_ACCESS_TOKEN` | Bearer token (kommo) |
| `AMOCRM_SYNC_START_DATE` | Начало первого прогона |
| `AMOCRM_SYNC_LOOKBACK_HOURS` | Overlap при hourly sync |

## Использование

```python
from ssp_amocrm.client import AmoCrmClient
from ssp_amocrm.reference.connector import AmoCrmConnector
```

Миграции-шаблон: `alembic/versions/`.

См. `skills/amocrm-api/SKILL.md` и `docs/INTEGRATION.md` в корне репо.
