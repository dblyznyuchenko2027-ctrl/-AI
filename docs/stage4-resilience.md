# Етап 4 — стійкість, контроль витрат і спостережуваність

## Межі реалізації

- Увесь POST `/receipts` має один абсолютний дедлайн (`REQUEST_DEADLINE_S`), який поширюється на синхронні кроки OCR → модель/валідація/повтор → FX. Перед кроками та повтором перевіряється залишок. HTTP-клієнти отримують timeout не більший за залишок; socket/httpx timeout перериває мережеве очікування. Для OCR залишається `OCR_TIMEOUT_S` (Tesseract subprocess).
- Три мережеві timeout-фази: connect 5 s, read 25 s, загальний дедлайн сценарію 45 s. Це **стартові консервативні межі**, а не виміряні перцентили конкретного провайдера. До здавання потрібно заповнити `docs/measurements.md` справжніми p50/p95/p99 і зафіксувати перегляд значень; вигадувати вимірювання без ключа/провайдера не можна.
- OpenAI SDK retries вимкнено (`max_retries=0`). Єдина політика повторів — Gateway: лише timeout/rate_limit/unavailable, exponential backoff + jitter, повага до фактичного `Retry-After`, перевірка дедлайну перед сном і повтором. Для LLM обмеження — `GATEWAY_RETRIES=2`, тобто максимум 3 транспортні спроби на один виклик. Оркестрація може зробити ще один окремий виклик після невалідного JSON; гранично `(1 + 2) × 2 = 6` викликів. Тест `test_retry_attempt_limit_is_first_plus_configured_retries` фіксує межу.
- Кроки з побічними ефектами не повторюються. Зараз LLM-виклик — запит без серверної мутації; збереження в SQLite виконується після успіху та захищене `Idempotency-Key`. Підтвердження чека лишається ідемпотентним переходом стану.

## Карта залежностей і збоїв

| Залежність / збій | Дія коду | Що бачить людина | Вид помилки / деградація | Відтворення |
|---|---|---|---|---|
| LLM provider: timeout | 3 спроби максимум у межах дедлайну; circuit breaker | повідомлення про довгу відповідь; результат не створюється | `timeout` 504 | `MOCK_MODE=error_timeout`; тест `test_gateway_timeout_maps_to_504` |
| LLM provider: 429 | врахувати Retry-After, повтор лише якщо влізає в дедлайн | повідомлення про ліміт провайдера | `rate_limit` 429 | mock AppError rate_limit або live 429; тест gateway |
| LLM provider: 5xx/connection | backoff+jitter; breaker рахує availability failures | сервіс тимчасово недоступний | `unavailable` 503 | `MOCK_MODE=error_unavailable` |
| LLM auth / bad request | без повтору; breaker не збільшує лічильник | помилка конфігурації, не вина користувача | `auth` / `bad_request` 502 | підставити відповідний AppError у fake provider |
| OCR / Tesseract | OCR timeout/error → продовжити лише з моделлю | OCR позначено як недоступний; результат моделі доступний | `ocr.status=failed`, не HTTP-відмова | `OCR_ENGINE=mock`, `OCR_MOCK_MODE=error` |
| FX / НБУ: timeout/429/5xx | retry з jitter та Retry-After; circuit breaker; кеш історичного курсу | чек готовий, сума UAH відсутня | `fx.status=unavailable` | `FX_PROVIDER=mock`, `FX_MOCK_MODE=error_timeout` або `error_unavailable` |
| FX: валюта не підтримується | без повтору; не рахується як outage | чек готовий, курс не знайдено | `fx.status=no_rate` | `FX_MOCK_MODE=no_rate` |
| Власний per-user rate limit | token bucket на owner | запропоновано зачекати, заголовок Retry-After | `user_rate_limit` 429 | `USER_RATE_LIMIT=1`, два POST від того самого `X-User-Id` |
| Одночасність | неблокувальний semaphore; відхилити зайвий запит | сервіс зайнятий | `unavailable` 503 + Retry-After 5 | `MAX_CONCURRENT=1`, два паралельні POST |
| Денний бюджет | `Budget.reserve()` до кожного billable виклику; облік кожної спроби | денний ліміт вичерпано | `budget` 503 | `BUDGET_DAILY_CALLS=1` або `BUDGET_DAILY_USD` малий |
| Загальний дедлайн | один monotonic deadline на HTTP-сценарій; мережевий timeout обрізається залишком | timeout замість нескінченного очікування | `timeout` 504 | тест із простроченим `deadline_var`; live slow endpoint для перевірки socket abort |
| SQLite / сховище | помилка читання/запису не повторює мутацію автоматично; запит завершується internal, ключ і транзакція не дублюються | контрольована внутрішня помилка, чек не підтверджено | пошкодити/заблокувати тестову БД або підставити Repo, що кидає sqlite3.OperationalError |
| Кеш | owner-scoped ключ, TTL 300 s, лише успішний результат | у походженні видно «З кешу» | `meta.provider_kind=cache` | двічі надіслати те саме фото+примітку; `X-Bypass-Cache: true` для обходу |

## Ліміти і безкоштовний рівень

Різні обмеження не підміняють одне одного:

1. 429 провайдера — зовнішній ліміт, зчитуємо `Retry-After`.
2. Власний per-user bucket — за замовчуванням 10 запитів / 60 s на `X-User-Id`; відповідь `user_rate_limit` з Retry-After.
3. Одночасність — за замовчуванням 4 запити процесу; зайві відхиляються, а не накопичують чергу.
4. Денний бюджет — 200 billable викликів і $1.00 за замовчуванням; рахується кожна спроба. Для локальної/mock моделі фінансовий бюджет не застосовується.

Для безкоштовного тарифу провайдера не можна вказати універсальну цифру: вона залежить від провайдера, моделі, регіону й акаунта. Перед live демонстрацією перенести фактичні RPM/TPM/RPD з панелі провайдера у `docs/measurements.md`; виставити `USER_RATE_LIMIT`, `BUDGET_DAILY_CALLS` та concurrency нижче цього значення з запасом. Наші 10/min, 4 одночасні й 200/day — локальні запобіжники, не твердження про квоту провайдера.

## Circuit breaker і деградація

- Окремий breaker є на мережевій залежності LLM і FX. Лічильник збільшується лише для timeout/rate_limit/unavailable; auth, bad_request, invalid_output та no_rate не є outage.
- Поріг 3 послідовні availability failures, cooldown 30 s; після cooldown один пробний виклик (half-open). Стан віддається `GET /health` без виклику моделі. Відкриття фіксується подією `circuit_open`.
- Сходинки деградації: OCR failed → модель без OCR; FX failed/no_rate → чек залишається доступним без `total_uah`; кеш → повертається успішний попередній результат із `provider_kind=cache`; LLM outage → HTTP-помилка. Автоматичного fallback LLM немає: у конфігурації не задано незалежну запасну модель і набір оцінювання для неї. Поле `fallback` не використовується, доки модель не пройде повний eval.
- `AI_ENABLED=false` вимикає AI endpoint із контрольованим `unavailable`; health показує прапорець. Адміністратор може вимкнути функцію без зміни коду.

## Формат помилки

Закриті `kind`: `invalid_input`, `not_found`, `conflict`, `timeout`, `rate_limit`, `user_rate_limit`, `unavailable`, `auth`, `bad_request`, `invalid_output`, `budget`, `recording_missing`, `internal`. Відповідь усіх відмов: `{"error":{"kind":"...","message":"...","retryable":false,"request_id":"..."}}`; необов'язкові `fields` та `retry_after`. Невідомий виняток стає `internal`, користувач не отримує stack trace чи `detail`. Усі AppError мають єдину мапу статусів у `app/errors.py`.

## Request ID і журнал

- `X-Request-ID` (або створений сервером) додається у відповідь і проходить через middleware/contextvar у gateway, OCR, FX, cache та помилки. Для пошуку траси: `grep '"request_id":"<id>"' var/chekscan.jsonl`.
- Фонових задач у поточній архітектурі немає; усі події асинхронних/фонових задач, якщо їх додадуть, мають використовувати той самий `request_id` і ту саму схему помилки.
- JSON Lines: один JSON об'єкт на рядок. Ротація 2 MB × 5 файлів. Шлях `JSONL_PATH`, типовий `var/chekscan.jsonl`, виключений із git.
- Allowlist полів у `app/telemetry.py`; не журналюються ключі, текст користувача, OCR-текст, зображення, продавець, позиції, персональні дані або raw-відповідь моделі. Для owner є лише короткий SHA-256 відбиток. Тест `test_jsonl_contains_trace_but_not_user_text_or_secret` перевіряє відсутність контрольного секретного рядка й data URL.
- Події: `request_complete`, `app_error`, `unexpected_error`, `pipeline_stage` (context/validation/FX/storage), `llm_call`, `ocr`, `fx_call`, `cache_lookup`, `circuit_open`, `validation_failed`.
- Allowlist: `request_id`, `kind`, `status`, `type`, `provider`, `model`, `purpose`, `attempt`, `ok`, `tokens_in`, `tokens_out`, `cost_usd`, `latency_s`, `template_version`, `schema`, `validation_attempt`, `errors`, `dependency`, `failures`, `cooldown_s`, `cache_hit`, `stage`, `duration_s`, `owner_hash`, `retry_after`, `fallback`, `event_id`, `engine`, `chars`, `source`, `currency`.

## Кеш

Кешується тільки успішний розбір. Ключ: owner + SHA-256 фото + примітка + модель/версія + режим structured output + провайдер + OCR engine/langs + FX provider + ціни токенів + fingerprint усіх prompt-файлів. TTL 300 s, максимум 256 записів. Після правки чека очищається кеш власника. Повторний POST створює окремий receipt для цього owner, але не викликає модель. Інший owner ніколи не отримує запис із кешу іншого owner. `X-Bypass-Cache: true` примусово обходить кеш. Після зміни prompt fingerprint автоматично змінюється, старий ключ не влучає. FX має власний кеш історичних курсів.

## Перевірки і що ще треба зробити на живому середовищі

`pytest -q` перевіряє детерміновані сценарії: ліміт спроб, дедлайн до виклику, breaker, per-user 429, tenant isolation кешу, cache hit, request ID, JSONL privacy. Обов'язково окремо перевірити реальний провайдер: затримку connect/read, реальний 429 із Retry-After, 5xx/відключення TCP та фактичні квоти. Без ключа й доступу до конкретного тарифу ці сценарії не можна чесно позначити як виконані.
