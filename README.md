# ssp-connectors

Одноразовый **snapshot** ETL-коннекторов из [SSP Dashboard](https://github.com/Vladislav-dotcom/SSP_dashboard).

**Не синхронизируется** с SSP Dashboard — форкайте и адаптируйте под свой проект.

## Автообновление отключено

Этот репозиторий **полностью отдельный** от `SSP_dashboard`:

| Что | Есть связь? |
|-----|-------------|
| Push в `SSP_dashboard` → обновляет `ssp-connectors` | **Нет** |
| Deploy SSP на VPS → трогает `ssp-connectors` | **Нет** |
| Submodule / git subtree между репо | **Нет** |
| GitHub webhooks между репо | **Нет** |
| CI в `SSP_dashboard`, который пушит сюда | **Нет** |

Push в `SSP_dashboard` запускает только CI/deploy **дашборда**.  
Push в `ssp-connectors` запускает только CI **этого** репо (тесты, без деплоя).

Подробнее: [docs/NO_AUTO_SYNC.md](docs/NO_AUTO_SYNC.md)

## Пакеты

| Пакет | Источник | Назначение |
|-------|----------|------------|
| `ssp-connector-core` | `base.py`, sync helpers | Базовый контракт `BaseConnector` |
| `ssp-amocrm` | amoCRM + Kommo | CRM ETL |
| `ssp-finolog` | Finolog | Финансы |
| `ssp-cbr` | ЦБ РФ | Курсы валют |
| `ssp-metrika` | Яндекс.Метрика | Аналитика |
| `ssp-direct` | Яндекс.Директ | Реклама |
| `ssp-facebook-ads` | Meta Ads | Реклама |
| `ssp-gads` | Google Ads | Реклама |
| `ssp-xads` | X Ads | Реклама |
| `ssp-linkedin` | LinkedIn Ads | Реклама |
| `ssp-vk-ads` | VK Ads | Реклама |
| `ssp-gsheets` | Google Sheets | **SSP-specific reference** |

## Быстрый старт

```bash
git clone <this-repo>
cd ssp-connectors
uv sync --all-packages
uv run pytest packages/ -q
```

Установка одного пакета в другой проект:

```bash
pip install "ssp-amocrm @ git+https://github.com/Vladislav-dotcom/ssp-connectors.git@v0.1.0#subdirectory=packages/amocrm"
```

## Структура пакета

```
packages/amocrm/
  src/ssp_amocrm/
    client.py      # HTTP API (без БД)
    mapper.py      # API → dict
    uid.py         # UID-хелперы
    settings.py    # env через pydantic-settings
    reference/
      connector.py # ETL fetch/parse/load
      models.py    # SQLAlchemy ORM (шаблон)
  tests/
  README.md
```

Подробнее: [docs/INTEGRATION.md](docs/INTEGRATION.md)

## Важно

- Reference-модели используют `JSON` вместо PostgreSQL `JSONB` для совместимости с SQLite в тестах; в production можно вернуть JSONB.
- `ssp-gsheets` завязан на таблицы SSP (планы, royalty, sales matrix) — адаптируйте под свой проект.
- Перед запуском reference connector: `ssp_connector_core.db.configure_session_factory(DATABASE_URL)`.

См. [SNAPSHOT.md](SNAPSHOT.md) для commit-hash источника.
