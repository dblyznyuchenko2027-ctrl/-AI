# ЧекСкан AI — каркас (ПР14) + основний сценарій (ПР15) + інтерфейс і повний шлях (ПР17) + етап 3: OCR / vision і зовнішній API + етап 4: стійкість і спостережуваність + етап 5: production-підготовка

Фото чека → структуровані дані (продавець, дата, позиції, сума) → перевірка → SQLite.

## Архітектура
Інтерфейс (`app/static/`: HTML + JS, клієнт API) → `main.py` (контролер) → `service.py` → `orchestration/` (контекст, шаблон, валідація, сценарій) → `gateway.py` → провайдер (`mock` | `recorded` | `openai_compat`).
**Етап 3** (схема `docs/architecture-stage3.svg`) додав те, що на схемі етапу 2 було пунктиром: крок **OCR / vision** в оркестрації (`app/ocr/`, `orchestration/ocr_step.py`) і **зовнішній API** — курс НБУ для суми в гривнях (`app/external/`, `orchestration/enrich.py`).
Порядок кроків сценарію: файл → **OCR** → контекст → шаблон → модель (шлюз) → валідація → **звірка з OCR** → **курс НБУ** → збереження. Обидва нові кроки вимикаються конфігурацією і не блокують чек при збої.

## Запуск
Python 3.12.x (версія зафіксована у `.python-version`). Для розробки встановіть зафіксований runtime + test набір з `requirements-dev.txt`; для production використовуйте `requirements-runtime.lock`.
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # .env у репозиторій не потрапляє
python -m app.init_db         # ідемпотентно створити таблиці SQLite
python -m app.run             # HOST/PORT із середовища; reload лише поза production
# В іншому терміналі:
pytest                        # за замовчуванням: без мережі, без ключа
```

## Режими провайдера (одна змінна)
| LLM_PROVIDER | що це | коли |
|---|---|---|
| `mock` | заготовлена відповідь (`MOCK_MODE=ok\|invalid_json\|bad_sum\|bad_then_ok\|not_receipt\|unreadable\|error_timeout`) | демо без ключа, тести застосунку |
| `recorded` + `RECORD_MODE=replay` | відповіді з `tests/recordings/` за хешем запиту | тести поведінки без мережі |
| `recorded` + `RECORD_MODE=record` | справжній виклик + запис | перші прогони |
| `openai_compat` | справжня модель (Gemini, OpenAI, Ollama…) | прогін, демонстрація |

Хмара ↔ локальна модель: лише `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` у `.env`.
Справжній провайдер у тестах — лише `pytest -m live`.

## Порядок роботи над ПР15 (коміти)
1. Справжній провайдер і перші виміряні виклики → `docs/measurements.md`
2. Шаблон і схема (`prompts/receipt_extract/v1.md`, `app/schemas.py`)
3. Збирання контексту (`orchestration/context.py`)
4. Валідація з тестами (`orchestration/validation.py`, `tests/test_validation.py`)
5. Записаний провайдер: `RECORD_MODE=record`, потім перевірити записи на персональні дані і закомітити
6. Прогін: `python -m eval.run --k 3 --label v1-<модель>-<дата> --out eval/runs/<мітка>.json`, аналіз провалів
7. Оновити паспорт, backlog, `AI_USAGE.md`

## Що саме робить код, а що модель
Модель лише читає друкований текст із фото. Код: перевіряє файл (розмір, формат за вмістом), рахує суму позицій і порівнює з підсумком, перевіряє дату, валюту й арифметику рядків, перевіряє власника запису в SQL, вирішує статус результату.

## Інтерфейс (ПР17)
Відкрийте `http://127.0.0.1:8000/` після `uvicorn app.main:create_app --factory --reload`.
Порожній екран → вибір фото → очікування → результат з походженням і перевірками → редагування → підтвердження → «Мої чеки».
- Перелік станів, помилок і способів їх викликати: `docs/ui-states.md`; рішення — `docs/decisions.md` (розділ «ПР17»).
- Нові маршрути: `GET /api/ui-config`, `GET /api/usage`, `GET /receipts`, `PATCH /receipts/{id}`, `POST /receipts/{id}/confirm`; `POST /receipts` приймає заголовок `Idempotency-Key`.
- Стани для перевірки в браузері — змінною `MOCK_MODE` у `.env` (`ok`, `not_receipt`, `unreadable`, `bad_then_ok`, `invalid_json`, `error_timeout`, `error_unavailable`) і перезапуском сервера.
- Тест повного шляху: `pytest tests/test_e2e_flow.py`.

## Етап 3: OCR / vision і зовнішній API
Що це дає: (1) OCR читає те саме фото незалежно від моделі — його текст іде моделі як недовірена підказка, а після валідації код перевіряє, чи **підсумок від моделі є серед чисел OCR** (сигнал `ocr_total_found`, розбіжність — попередження, не відмова); (2) для чека в іноземній валюті показується **сума в гривнях за курсом НБУ** на дату чека.

| Змінна | Значення | Примітка |
|---|---|---|
| `OCR_ENGINE` | `off` · `mock` · `tesseract` | `off` — поведінка етапу 2 (шаблон v2); `mock`/`tesseract` — шаблон v3 |
| `OCR_MOCK_MODE` | `ok` · `mismatch` · `empty` · `error` | стани інтерфейсу без tesseract |
| `OCR_LANGS` | `eng`, `ukr+eng` … | потрібні мовні дані tesseract |
| `FX_PROVIDER` | `off` · `mock` · `nbu` | `nbu` — справжній виклик; ключ не потрібен |
| `FX_MOCK_MODE` | `ok` · `no_rate` · `error_timeout` · `error_unavailable` | разом із `MOCK_MODE=usd` дає чек в USD |

Швидка демонстрація без мережі й без tesseract: `OCR_ENGINE=mock`, `FX_PROVIDER=mock`, `MOCK_MODE=usd` у `.env` → перезапуск → фото → у результаті «OCR підтвердив підсумок…» і «≈ 4668.75 UAH за курсом…».
Справжній OCR: `apt install tesseract-ocr tesseract-ocr-ukr` (Windows — інсталятор UB-Mannheim, додати в PATH), `OCR_ENGINE=tesseract`, `OCR_LANGS=ukr+eng`.
Порівняння «з OCR / без OCR» на наборі: `python -m eval.run --k 3 --ocr off --label ... --out ...` і те саме з `--ocr tesseract`.
Тести: `pytest tests/test_amounts.py tests/test_ocr.py tests/test_fx.py tests/test_stage3_flow.py`; живий курс НБУ — лише `pytest -m live`.
Рішення й обмеження етапу — `docs/decisions.md`, розділ «Етап 3».


## Етап 4: стійкість і спостережуваність

Схема: [docs/architecture-stage4.svg](docs/architecture-stage4.svg). Сценарій захисту: [docs/demo-stage4.md](docs/demo-stage4.md). Параметри таймаутів, повторів, лімітів, circuit breaker, кешу та журналу описані в [docs/stage4-resilience.md](docs/stage4-resilience.md). Налаштування додані в `.env.example`. Журнал за замовчуванням — `var/chekscan.jsonl` (ротується й ігнорується git). Аналіз:

```bash
python eval/analyze_logs.py var/chekscan.jsonl
```

Перевірка: `pytest -q`. Реальні вимірювання провайдера й квоти тарифу залишаються обов'язковим пунктом перед фінальною демонстрацією; шаблон запису — `docs/measurements.md`.


## Stage 5: production і розгортання

- Конфігурація читається з environment; `APP_ENV=production` вимагає `DEPLOYMENT_API_KEY`, `LLM_PROVIDER=openai_compat`, `LLM_BASE_URL`, `LLM_API_KEY` і `LLM_MODEL`.
- `DEPLOYMENT_API_KEY` — окремий ключ доступу до демоверсії. Користувач вводить його на сторінці; він не вбудований у JS/HTML. Не плутати з `LLM_API_KEY`.
- `/receipts*` та `/api/usage` в production вимагають `X-API-Key`; `/health`, `/version`, `/api/ui-config` відкриті. Swagger/OpenAPI вимкнені.
- Усі авторизовані відвідувачі Stage 5 demo мають спільний простір чеків `demo`; це не повноцінні персональні акаунти.
- SQLite зберігає чеки й денний бюджет у `DB_PATH`; для production вкажіть шлях на постійному диску. TTL-кеш, circuit breaker і rate limiter живуть у пам'яті та скидаються після restart.
- `GET /health` — health check без виклику моделі; `GET /version` — версія, commit, модель і template version.
- Детальний вибір хостингу, конфігурація, процеси, state, smoke checks і rollback: [docs/deployment.md](docs/deployment.md). Підсумок реалізації та перевірок: [docs/stage5-summary.md](docs/stage5-summary.md).

Для чистого production розгортання не використовуйте `.env.example` як файл із секретами. Задайте production variables у менеджері секретів хостингу або захищеному EnvironmentFile.
