# Интеграция коннектора в новый FastAPI-проект

## 1. Установка

```bash
# из git (замените URL)
pip install "ssp-amocrm @ git+https://github.com/YOUR_ORG/ssp-connectors.git@v0.1.0#subdirectory=packages/amocrm"
pip install "ssp-connector-core @ git+https://github.com/YOUR_ORG/ssp-connectors.git@v0.1.0#subdirectory=packages/core"
```

Или скопируйте `packages/amocrm/src/ssp_amocrm/` в свой репозиторий.

## 2. Переменные окружения

См. `packages/<name>/README.md` и `packages/<name>/src/ssp_*/settings.py`.

Пример для amoCRM (`.env`):

```env
AMOCRM_AMO_SUBDOMAIN=your-subdomain
AMOCRM_AMO_ACCESS_TOKEN=...
AMOCRM_KOMMO_SUBDOMAIN=...
AMOCRM_KOMMO_ACCESS_TOKEN=...
```

## 3. Модели БД

Скопируйте `reference/models.py` в `app/db/models/` или импортируйте напрямую.

Зарегистрируйте таблицы в Alembic — используйте модели как шаблон миграции.

Для PostgreSQL можно заменить `JSON` на `JSONB` из `sqlalchemy.dialects.postgresql`.

## 4. Session factory

Reference connector (amoCRM, Finolog) создаёт собственные сессии через advisory lock:

```python
from ssp_connector_core.db import configure_session_factory, bind_async_session_factory

configure_session_factory(settings.DATABASE_URL)
bind_async_session_factory()
```

## 5. Запуск sync

```python
from ssp_amocrm.reference.connector import AmoCrmConnector
from ssp_connector_core.db import get_session_factory

async with get_session_factory()() as db:
    connector = AmoCrmConnector(settings=your_settings)
    raw = await connector.fetch()
    records = connector.parse(raw)
    await connector.load(db, records)
    await db.commit()
```

## 6. Scheduler (APScheduler)

```python
async def sync_amocrm():
    async with get_session_factory()() as db:
        connector = AmoCrmConnector()
        count = await connector.load(db, connector.parse(await connector.fetch()))
        await db.commit()
```

## 7. EU Ads Worker (опционально)

FB / Google Ads / X / LinkedIn в SSP делегируются на EU worker из-за geo-блокировок API.
Паттерн: отдельный `worker_main.py` с HTTP-эндпоинтами, см. SSP `backend/app/worker_main.py`.

## 8. Cursor skills

Скопируйте `skills/*` в `.cursor/skills/` нового проекта — обновите пути с `app.connectors` на `ssp_*`.

## Пакеты по сложности

| Сложность | Пакеты | Примечание |
|-----------|--------|------------|
| Низкая | `ssp-cbr`, `ssp-metrika` | Мало зависимостей |
| Средняя | `ssp-amocrm`, `ssp-direct`, `ssp-vk-ads` | ORM + chunked sync |
| Высокая | `ssp-finolog` | FX rates, order categories |
| Reference only | `ssp-gsheets` | SSP-специфичные листы |
