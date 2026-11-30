# ЧекСкан AI — каркас (ПР14) + основний сценарій (ПР15) + інтерфейс і повний шлях (ПР17)

Фото чека → структуровані дані (продавець, дата, позиції, сума) → перевірка → SQLite.

## Архітектура
Інтерфейс (`app/static/`: HTML + JS, клієнт API) → `main.py` (контролер) → `service.py` → `orchestration/` (контекст, шаблон, валідація, сценарій) → `gateway.py` → провайдер (`mock` | `recorded` | `openai_compat`).
OCR / зовнішній API з діаграми додаються пізніше як ще один провайдер або крок сценарію.

## Запуск
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # .env у репозиторій не потрапляє
uvicorn app.main:create_app --factory --reload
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
