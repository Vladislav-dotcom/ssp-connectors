# Политика: без автосинхронизации

`ssp-connectors` — **замороженный снимок**, не живая копия `SSP_dashboard`.

## Что это значит на практике

1. **Два независимых GitHub-репозитория**
   - https://github.com/Vladislav-dotcom/SSP_dashboard
   - https://github.com/Vladislav-dotcom/ssp-connectors

2. **Нет механизма автокопирования**
   - В `SSP_dashboard` нет workflow, который пушит в `ssp-connectors`
   - Нет shared deploy, submodules, dependabot-sync между репо
   - Webhooks на обоих репо: пусто

3. **CI только внутри своего репо**
   - `SSP_dashboard`: CI + (опционально) deploy на VPS
   - `ssp-connectors`: CI = ruff + pytest, **без деплоя**

4. **Обновлять snapshot вручную** (если когда-нибудь понадобится)
   - Скопировать файлы из SSP вручную или через `scripts/extract_from_ssp.py`
   - Отдельный commit и tag в `ssp-connectors`
   - Это сознательное действие, не side-effect от push в дашборд

## Если нужен коннектор в новом проекте

Берите **тег `v0.1.0`** (или форк) и развивайте у себя — не ждите обновлений из SSP.
