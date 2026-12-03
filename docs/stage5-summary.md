# Stage 5 — підсумок підготовки архіву

Дата підготовки: 2026-12-03.

## Реалізовано в коді
- Production environment settings і fail-fast перевірка обов'язкових змінних.
- Окремий `DEPLOYMENT_API_KEY` (мінімум 32 символи), без зберігання ключа в HTML/JS.
- UI-вхід: ключ вводиться вручну, живе в `sessionStorage` поточної вкладки.
- Захист `/receipts*` і `/api/usage`; production ігнорує довільний `X-User-Id`, використовує спільний owner `demo`.
- Production per-IP rate limit через довірений локальний reverse proxy; same-origin CORS за замовчуванням, точний allowlist за потреби.
- Денний бюджет `calls` і `usd` зберігається в таблиці `budget_usage` тієї самої SQLite БД, що й чеки.
- Shutdown закриває SQLite connections; Swagger/OpenAPI вимкнено в production.
- `/health`, `/version`, `python -m app.run`, ідемпотентний `python -m app.init_db`.
- Розділені runtime/dev залежності та lock-файли.
- OCI Always Free deployment plan, systemd/Caddy приклади, state matrix, smoke/restart/rollback процедури.

## Перевірено на копії архіву
- Початковий стан: 99 passed, 2 skipped, 1 deselected.
- Після Stage 5: **105 passed, 2 skipped, 1 deselected**.
- `python -m compileall -q app` — успішно.
- `node --check app/static/app.js` — успішно.
- `python -m app.init_db` двічі з тим самим шляхом — успішно; таблиці `receipts` і `budget_usage` збережені.
- Тести OpenAI SDK пропущені, бо пакет `openai` не встановлено в середовищі перевірки. Live NBU тест залишається позначеним як live і не виконувався.

## Що не виконано
- Не створено OCI VM, DNS, TLS або публічний URL.
- Не внесено справжні секрети й не викликано платну модель.
- Не перевірено production UI у реальному браузері.
- Не виконано clean install lock-файлу на окремій машині.
- Не створено Git commit/tag у віддаленому репозиторії.

## Рекомендована послідовність комітів
1. `feat(stage5): production configuration and api access`
2. `feat(stage5): persist daily budget in sqlite`
3. `chore(stage5): pin runtime and test dependencies`
4. `docs(stage5): deployment, smoke checks and rollback`

Цей файл фіксує результати перевірки архівної копії; він не є доказом реального розгортання.
