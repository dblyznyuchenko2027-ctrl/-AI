# Backlog

## Зроблено в ПР17
- Інтерфейс на статичній сторінці; стани, помилки, редагування, повтор як новий варіант, підтвердження, історія.
- Ідемпотентність створення, міграція БД, `provider_kind`/`checks` у результаті.
- Тест повного шляху (щасливий і зі збоєм).

## Зроблено в етапі 3
- OCR / vision як крок оркестрації: підказка моделі (шаблон v3) + звірка підсумку й сум рядків (`ocr_total_found`); деградація при збої; текст OCR не зберігається.
- Зовнішній API: курс НБУ, сума в гривнях, кеш і запобіжник, перерахунок після правки.
- Режими `mock` для обох кроків, стани інтерфейсу, тести, `eval.run --ocr`, схема етапу 3.

## Зроблено в етапі 4
- Спільний request deadline, connect/read timeout, перевірка дедлайну перед повтором; SDK retries вимкнено, gateway має обмежену кількість спроб, backoff+jitter і підтримку Retry-After.
- Власний per-user token bucket, ліміт одночасності, окремий денний бюджет; circuit breaker для LLM і FX з health станом.
- Owner-scoped TTL cache з prompt fingerprint, bypass header і позначкою `provider_kind=cache` у результаті.
- Єдиний перелік помилок з `internal`, request ID через HTTP pipeline, JSONL telemetry з allowlist і ротацією поза git.
- AI kill switch, health без звернення до моделі, fault map, тестові сценарії й аналізатор журналу.
- Автотести етапу 4: дедлайн, max attempts, breaker, user rate limit, tenant cache isolation, cache hit, request ID, privacy журналу.

## Далі (потрібне реальне середовище / демонстрація)
- [ ] Заповнити вимірювання реальної моделі: p50/p95/p99 connect/read/full POST; уточнити 5/25/45 s за вимірюваннями.
- [ ] Перевірити справжні 429 + Retry-After, 5xx і обрив TCP на живому провайдері.
- [ ] Звірити RPM/TPM/RPD безкоштовного тарифу у кабінеті провайдера й підігнати локальні ліміти.
- [ ] Запустити `eval/analyze_logs.py`, зберегти latency/error/retry/cache/cost report.
- [ ] Зробити однаковий eval з кешем і `X-Bypass-Cache: true`, порівняти час і витрати.
- [ ] Виконати кожен рядок fault map на реальних зовнішніх залежностях; зберегти докази/скриншоти.
- [ ] Прогін `pytest -m live` для курсу НБУ з мережею й запис результату в `docs/measurements.md`.
- [ ] Порівняти набір з OCR і без нього (`eval.run --ocr off|tesseract`): чи зменшує OCR кількість хибних підсумків; чи варті `ukr+eng` мовні дані.
- [ ] Курс у SQLite замість памʼяті (переживає перезапуск; історичний курс незмінний).
- [ ] OCR-кандидат як запасний варіант, коли модель дала `invalid_output` (зараз OCR лише звіряє).
- [ ] Підсвічувати в таблиці конкретні рядки, сум яких OCR не знайшов (зараз лише лічильник).
- [ ] Знімки екрана основних станів у `docs/screenshots/` (під час демонстрації).
- [ ] Прогін сценарію одногрупником без пояснень: записати, де зупинився, і що змінено.
- [ ] Браузерний тест (pytest-playwright): щасливий шлях + збій (за бажанням).
- [ ] Редагування зборів і податків (`extra_charges`) у формі.
- [ ] Експорт журналу (CSV із захистом від формул) — «результат у файлі».
- [ ] Зворотний звʼязок «корисно / ні» з версією шаблону й моделі; пари «модель ↔ правка» → набір прикладів ПР19.
- [ ] Серверне скасування й фонова задача, якщо з'явиться довгий крок (OCR / зовнішній API з діаграми).
- [ ] Автентифікація замість `X-User-Id: demo` (ПР20).


## Stage 5 — зроблено в цій архівній версії
- [x] Production config через environment; перевірка обов'язкових production settings на startup.
- [x] Окремий deployment API key; захист операцій з чеками й usage; ключ не вбудовується у frontend.
- [x] Production UI запитує ключ доступу; у production клієнт не може підмінити owner через `X-User-Id`.
- [x] Денний бюджет зберігається в SQLite разом із чеками; `GET /api/usage` читає актуальне значення з БД.
- [x] `GET /version`, idempotent DB init, one-command runner, Python version file, pinned dependency files.
- [x] Документація deployment/state/host decision, systemd і Caddy приклади, restart/rollback smoke checklist.
- [ ] Створити реальний OCI VM, DNS і HTTPS; зафіксувати публічний URL.
- [ ] Підтвердити остаточну модель з PR19, додати production secrets у secret store і виконати реальний model smoke test.
- [ ] Повторити smoke checks після реального restart; зафіксувати logs/screenshots і commit hash.
- [ ] Провести clean clone + чисте Python 3.12 venv встановлення з `requirements.lock` на окремій машині.
- [ ] Виконати браузерні перевірки та перевірити фактичну роботу форми доступу в реальному браузері.
- [ ] Створити annotated release tag і зафіксувати rollback commit після deploy.
