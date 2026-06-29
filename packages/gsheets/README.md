# ssp-gsheets

**SSP-specific reference.** Google Sheets ETL из SSP Dashboard: планы, royalty, subscriptions, plan/fact, sales daily matrix.

Адаптируйте `reference/models.py` и парсеры под свой проект.

## Env

- `GSHEETS_SERVICE_ACCOUNT_JSON` — путь к JSON service account
- `GSHEETS_SPREADSHEETS` — JSON-конфиг листов (см. `gsheets_settings.py`)

## Зависимости

- `ssp-finolog` — `finolog_mapper` для external keys заказов
