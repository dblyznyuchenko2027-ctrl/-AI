# Використання AI-асистента

## ПР17 — інтерфейс і повний сценарій
- **Що робив асистент (Claude):** запропонував архітектуру інтерфейсу (статична сторінка + API-контракт), написав `app/static/*`, нові маршрути (`ui-config`, `PATCH`, `confirm`, історія), ідемпотентність, міграцію БД, тест повного шляху, `docs/ui-states.md`.
- **Що перевірила/змінила я:** _(заповніть: що запускали, які стани пройшли вручну, що виправили; де зупинився одногрупник)_.
- **Рішення, які можу пояснити:** чому статична сторінка, звідки межі введення, чому повтор лише для `retryable`, чому текст моделі вставляється як текст, що робить сервер у підтвердженні.

## Етап 3 — OCR / vision і зовнішній API
- **Що робив асистент (Claude):** за схемою етапу 2 (пунктирні блоки) і кодом ПР17 написав `app/ocr/*`, `app/external/fx.py`, `orchestration/ocr_step.py` і `enrich.py`, шаблон `v3.md`, зміни в `context.py`/`scenario.py`/`service.py`/`main.py`/`models.py`/`app.js`, тести (`test_amounts`, `test_ocr`, `test_fx`, `test_stage3_flow`), документацію й схему етапу 3.
- **Що асистент перевірив сам:** парсер сум, клієнт курсу (на підставних відповідях), кеш і запобіжник, кроки OCR/збагачення (на спрощеній заглушці pydantic) і справжній tesseract на `eval/images` — у середовищі без мережі, `fastapi`, `pydantic` і `pytest`. **Не запускалося:** `pytest` повністю, `uvicorn`, інтерфейс у браузері, живий API НБУ.
- **Що перевірила/змінила я:** _(заповніть: `pytest` повністю; які стани інтерфейсу пройшли вручну з `OCR_MOCK_MODE`/`FX_MOCK_MODE`; результат `pytest -m live`; що виправили)_.
- **Рішення, які можу пояснити:** чому OCR лише звіряє й підказує, а не замінює модель; чому розбіжність OCR — попередження, а не відмова; чому текст OCR не зберігається; чому збій OCR і курсу не блокують чек; що йде назовні в зовнішній API; навіщо кеш і запобіжник; чому v3 вмикається конфігурацією.



## Етап 4 — стійкість, ліміти й спостережуваність
- **Що зробив асистент (ChatGPT):** додав `app/resilience.py` (request deadline context, per-user token bucket, circuit breaker, owner-scoped cache); розширив gateway (ліміт спроб, backoff+jitter, Retry-After, deadline), HTTP timeouts OpenAI SDK з `max_retries=0`, FX timeout/retry/circuit, request ID middleware, health, JSONL allowlist/rotation, AI kill switch, `X-Bypass-Cache`, fault map, аналізатор JSONL та тести етапу 4.
- **Що перевірив асистент:** `python -m compileall -q app`; `pytest -q` — 99 passed, 2 skipped, 1 deselected на момент підготовки артефакту. Перевірені mock/fault-injection сценарії, tenant isolation кешу, відсутність контрольного приватного рядка в JSONL. OpenAI SDK timeout-тест і live FX тест пропущені в цьому середовищі (пакет `openai` не встановлено; live позначено окремо).
- **Що ще має перевірити власник проєкту:** реальний провайдер (429/Retry-After, 5xx, TCP abort, connect/read p95/p99), фактичний безкоштовний тариф, live FX; порівняння кешу on/off; демонстрація `AI_ENABLED=false`; заповнення `docs/measurements.md`. Ці дані не можна підмінити вигаданими вимірюваннями.
- **Рішення, які потрібно пояснити:** чому один дедлайн на весь сценарій; чому connect/read/deadline різні; чому повторюються лише availability failures; чому SDK retry вимкнено; різниця між 429 провайдера, per-user limit, concurrency та денним бюджетом; чому breaker не рахує auth/bad_request/no_rate; чому кеш включає owner і prompt fingerprint; чому немає fallback LLM без окремого eval; чому health не викликає модель; чому JSONL не містить prompt/зображення/PII.


## Етап 5 — production-підготовка та розгортання
- **Що зроблено в цій версії архіву:** production settings (`APP_ENV`, окремий `DEPLOYMENT_API_KEY`, `HOST`, `PORT`, `CORS_ORIGINS`, version metadata); startup validation; захист `/receipts*` і `/api/usage` через `X-API-Key`; форма входу у frontend без вбудованого ключа; спільний owner `demo` у production; SQLite persistence для денного бюджету; shutdown cleanup; `GET /version`; ідемпотентна `python -m app.init_db`; запуск `python -m app.run`; документація OCI deployment.
- **Що перевірив асистент на архівній копії:** початково 99 passed, 2 skipped, 1 deselected; після змін 105 passed, 2 skipped, 1 deselected. Тести OpenAI SDK і live NBU залишаються пропущеними; браузерний тест, справжній LLM і реальний OCI deployment не виконувалися.
- **Важливе обмеження:** один спільний deployment key дає доступ до спільного demo простору, а не персональних акаунтів. У production `X-User-Id` ігнорується; rate limit створення чека використовує IP клієнта за довіреним локальним reverse proxy. Для приватних багатокористувацьких даних потрібна окрема система акаунтів.
- **Що має виконати власник проєкту:** створити OCI VM, налаштувати домен/TLS, додати секрети в `/etc/chekscan/chekscan.env`, підтвердити точний LLM model з PR19, перевірити реальний сценарій і smoke checks після restart, записати URL/commit/фактичні результати. Архів не містить доказу виконаного deploy.
