# Демонстрація етапу 4 (5–7 хвилин)

## 1. Запуск і базовий шлях

```bash
pip install -r requirements.txt
cp .env.example .env
# у .env: LLM_PROVIDER=mock, OCR_ENGINE=mock, FX_PROVIDER=mock
uvicorn app.main:create_app --factory --reload
```

Відкрити `http://127.0.0.1:8000/`, надіслати фото двічі з тим самим текстом примітки. Перший результат має `provider_kind=mock`, другий — `provider_kind=cache`; модель викликається один раз. На повторі UI надсилає `X-Bypass-Cache: true`, якщо це саме ручна дія «Повторити» після помилки.

## 2. Показати health без виклику моделі

```bash
curl -i http://127.0.0.1:8000/health
```

Пояснити `circuits.llm`, `circuits.fx`, `ai_enabled`, concurrency та user rate limit. `/health` не викликає провайдера.

## 3. Показати контрольовані збої

Змінити `.env`, перезапускати сервер після кожної зміни:

- `MOCK_MODE=error_timeout` — транспортні спроби обмежені; UI бачить `timeout`, а не stack trace.
- `MOCK_MODE=error_unavailable` — availability failure і breaker.
- `OCR_ENGINE=mock`, `OCR_MOCK_MODE=error` — OCR недоступний, модельний шлях не блокується.
- `FX_PROVIDER=mock`, `FX_MOCK_MODE=error_timeout`, `MOCK_MODE=usd` — чек зберігається, але `total_uah` відсутня.
- `AI_ENABLED=false` — AI endpoint повертає контрольований `unavailable`, health показує вимикач.
- `USER_RATE_LIMIT=1`, `USER_RATE_PERIOD_S=60` — два запити з однаковим `X-User-Id` демонструють власний 429 і `Retry-After`.

## 4. Показати журнал і аналіз

```bash
grep '"request_id"' var/chekscan.jsonl | tail
python eval/analyze_logs.py var/chekscan.jsonl
```

За одним `X-Request-ID` зібрати `request_complete`, `pipeline_stage`, `llm_call`, `ocr`, `fx_call`, `cache_lookup`. Показати, що в JSONL немає примітки, OCR тексту, image data URL або ключа.

## 5. Пояснити рішення

1. Один абсолютний дедлайн — кроки не отримують кожен новий повний timeout.
2. SDK retry вимкнено — є одна видима межа спроб у Gateway.
3. Тільки availability failures відкривають breaker; помилка ключа чи невідома валюта не означає outage.
4. Чотири ліміти незалежні: квота провайдера, per-user, concurrency, денний бюджет.
5. Cache key містить owner і prompt fingerprint; кеш не перетинає користувачів і змінюється разом із prompt.
6. Немає fallback LLM без eval; збій моделі завершується прозорою контрольованою помилкою, OCR/FX деградують окремо.
7. 5/25/45 секунд — тимчасові межі до збору live p95/p99, а не вигадані результати вимірювання.

## Що зафіксувати після демонстрації

- Команди та фактичні відповіді для кожного рядка fault map.
- Скріншоти станів UI в `docs/screenshots/`.
- JSONL аналіз і порівняння кешу on/off у `docs/measurements.md`.
- Реальні p50/p95/p99, 429/Retry-After та квоти конкретного провайдера.
