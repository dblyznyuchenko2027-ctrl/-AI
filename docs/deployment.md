# Stage 5 — розгортання та експлуатація

**Дата рішення щодо хостингу: 2026-12-03.** Це план розгортання; він не означає, що сервер уже створено або застосунок доступний в інтернеті.

## 1. Рішення щодо хостингу

Обрано **Oracle Cloud Infrastructure (OCI) Always Free VM.Standard.A1.Flex** з Ubuntu 24.04, одним екземпляром і SQLite на boot volume. Причина вибору — застосунку потрібне постійне локальне сховище для чеків і денного лічильника бюджету. На VM можна зберегти поточну SQLite-архітектуру без міграції на іншу БД.

### Ліміти, які вплинули на рішення

| Параметр | OCI Always Free A1 | Наслідок для ChekScan |
|---|---:|---|
| CPU | до 2 OCPU сумарно | достатньо для невеликої демоверсії; зовнішня модель виконується не на VM |
| RAM | до 12 GB сумарно | локальна OCR-програма необов'язкова; модель на VM не завантажується |
| Диск | 200 GB Block Volume сумарно, включно з boot volumes | SQLite, конфігурація та журнали зберігаються на постійному boot volume |
| Засинання вебсервісу | автоматичного scale-to-zero немає для звичайної VM | немає холодного старту платформи; VM може бути перезапущена або reclaimed за правилами Always Free |
| HTTP request timeout | платформа не задає єдиного managed request timeout для процесу на VM | власний `REQUEST_DEADLINE_S=45`; Caddy проксіює запити до локального Uvicorn |
| Безкоштовний обсяг compute | 1 500 OCPU-hours і 9 000 GB-hours на місяць для A1 Always Free, що відповідає 2 OCPU і 12 GB RAM | одна VM у межах безкоштовної квоти за умови правильного розміру |

OCI Always Free compute доступний у home region. Ресурсна місткість A1 у вибраному регіоні не гарантована: при `out of host capacity` треба спробувати інший availability domain або пізніше. Oracle може reclaim idle Always Free VM, якщо протягом 7 днів CPU (95-й перцентиль) нижче 20%, мережа нижче 20%, а для A1 також RAM нижче 20%. Тому Always Free — придатний варіант для навчальної демоверсії, але не SLA-хостинг і не гарантія безперервної доступності.

Офіційні джерела:
- [OCI Always Free Resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)
- [OCI Free Tier](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier.htm)

### Чому не Render Free або Koyeb Free

- **Render Free:** сервіс засинає після 15 хвилин без вхідного трафіку; запуск після засинання займає близько хвилини. Локальна файлова система ефемерна: SQLite втрачається після restart, redeploy або spin-down. Free web services не підтримують persistent disks; Free Postgres видаляється через 30 днів. Це прямо суперечить вимозі зберігати бюджет і дані між перезапусками.
- **Koyeb Free:** 512 MB RAM, 0.1 vCPU, 2 GB SSD; free instance не підтримує volumes і масштабується до нуля після години без трафіку. Локальне SSD-сховище ефемерне, отже SQLite на ньому не можна вважати постійним.

Офіційні джерела:
- [Render Free](https://render.com/docs/free)
- [Render Persistent Disks](https://render.com/docs/disks)
- [Koyeb Instances](https://www.koyeb.com/docs/reference/instances)
- [Koyeb Local SSD Storage](https://www.koyeb.com/docs/reference/storage)
- [Caddy official Ubuntu/Debian installation](https://caddyserver.com/docs/install)

Тарифи та квоти змінюються; перед створенням ресурсів перевірте актуальні цифри в OCI Console і на офіційних сторінках. Не створюйте ресурси, що не мають позначки **Always Free**.

## 2. Архітектура розгортання та стан

```text
Browser -- HTTPS --> Caddy -- localhost:8000 --> FastAPI / Uvicorn (1 worker)
                                                |-- SQLite: /var/lib/chekscan/chekscan.db
                                                |     |-- receipts
                                                |     `-- budget_usage
                                                |-- JSONL: /var/log/chekscan/
                                                `-- HTTPS --> configured LLM provider
```

| Дані / компонент | Де зберігається | Переживає restart/redeploy? |
|---|---|---|
| Чеки та підтвердження | таблиця `receipts` у SQLite | так, на OCI boot volume |
| Денний бюджет: calls і USD | `budget_usage` у тій самій SQLite | так; дата зберігається окремим рядком |
| Завантажене фото | лише в пам'яті запиту; фото не записується у файлову систему | ні, і це навмисно |
| JSONL-журнал | `/var/log/chekscan/` | так, поки зберігається boot volume; діє ротація |
| TTL-кеш, token bucket, circuit breaker | пам'ять процесу | ні; після restart створюються заново |
| Модель | зовнішній API провайдера | на VM не завантажується |
| OCR | `off` за замовчуванням; Tesseract — окрема системна програма, якщо її ввімкнути | локальний процес, без окремого сховища |

Додаток не має фонових job-ів: обробка чека виконується синхронно в HTTP-запиті. Якщо процес завершується посеред запиту, запит обривається і клієнт має повторити його. Не залишається job зі станом `running`. Лічильник платної спроби резервується до виклику провайдера й зберігається; якщо процес зупинився після резервування, але до запису результату, бюджет консервативно врахує спробу. `Idempotency-Key` захищає повторне збереження після успішного запису.

**Обмеження демоверсії:** всі відвідувачі з одним `DEPLOYMENT_API_KEY` працюють у спільному просторі чеків `demo`. Це не персональні акаунти. Виробниче використання з приватними чеками потребує окремої автентифікації користувачів.

## 3. Системні вимоги

- Ubuntu 24.04 LTS, Python 3.12.x, `git`, `venv`, `pip`, `Caddy`.
- Прямі runtime dependencies перелічені в `requirements-runtime.txt`; повний runtime lock з транзитивними залежностями — `requirements-runtime.lock`; повний lock разом із тестовими пакетами — `requirements.lock`.
- Tesseract не потрібен, якщо `OCR_ENGINE=off` (рекомендовано для першого розгортання). Для `OCR_ENGINE=tesseract` додайте системні пакети `tesseract-ocr` і `tesseract-ocr-ukr`, а `OCR_LANGS=ukr+eng`.
- Локальна LLM не встановлюється й не завантажується. У production використовується зовнішній OpenAI-compatible API. Конфігурація може вказувати на Ollama-сумісний endpoint, але для цього потрібен окремо встановлений model server і його власний CPU/RAM/disk budget; це не входить у вибраний розмір VM і не є перевіреним deployment-профілем.
- Один Uvicorn worker: кеш, limiter і circuit breaker є локальним станом процесу, а SQLite connection відкривається для одного процесу застосунку.

Фактичне споживання CPU/RAM і latency на OCI не вимірювалися в цьому репозиторії. Не вважайте наведені квоти результатом навантажувального тесту.

## 4. Конфігурація production

Всі значення задаються через environment/systemd EnvironmentFile; секрети не додаються до Git. Не копіюйте справжні ключі в `.env.example`, README, HTML або JavaScript.

Обов'язкові змінні:
- `APP_ENV=production`
- `DEPLOYMENT_API_KEY` — окремий випадковий ключ для входу в демоверсію; не є ключем LLM
- `LLM_PROVIDER=openai_compat`
- `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`
- `DB_PATH=/var/lib/chekscan/chekscan.db`
- `JSONL_PATH=/var/log/chekscan/events.jsonl`
- `HOST=127.0.0.1`, `PORT=8000`
- `AI_ENABLED=true` або `false` для kill switch

Також виставте `BUDGET_DAILY_USD`, `BUDGET_DAILY_CALLS`, `PRICE_IN_PER_1M` і `PRICE_OUT_PER_1M` відповідно до реального тарифу та актуальних цін обраної моделі. Внутрішній USD-лічильник точний лише настільки, наскільки точні ці значення; він не замінює білінг провайдера. Якщо кабінет провайдера підтримує hard spending cap/billing limit, увімкніть його окремо.

Production startup завершується зрозумілою помилкою, якщо немає deployment key, провайдера `openai_compat`, base URL, LLM key або model. `uvicorn` запускається без reload, з одним worker. `CORS_ORIGINS` порожній для same-origin UI; якщо окремий frontend дійсно розміщено на іншому origin, вкажіть точні origin-и через кому. Не використовуйте `*`.

Користувач вводить `DEPLOYMENT_API_KEY` у форму на сторінці. Браузер зберігає його лише в `sessionStorage` поточної вкладки та надсилає `X-API-Key` через HTTPS. Ключ не вбудовано у frontend bundle. Маршрути `/receipts*` та `/api/usage` захищені; `/health`, `/version`, `/api/ui-config` і статичні файли залишаються доступними для health check та завантаження сторінки. Swagger/OpenAPI вимкнено в production. У production `X-User-Id` не використовується для вибору власника: усі ключі ведуть до спільного owner `demo`.

## 5. Підготовка VM і запуск

1. Створіть OCI Always Free VM.Standard.A1.Flex у home region: Ubuntu 24.04, 2 OCPU, до 12 GB RAM. Переконайтеся, що compute і boot volume позначені Always Free. Дозвольте inbound TCP 22, 80, 443 у security list/network security group. Не відкривайте порт 8000 в інтернет.
2. Прив'яжіть public IPv4. Для власного домену створіть DNS A record на цю адресу.
3. Під'єднайтеся SSH і встановіть системні пакети:

```bash
sudo apt update
sudo apt install -y git python3.12 python3.12-venv python3-pip debian-keyring debian-archive-keyring apt-transport-https curl gnupg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo chmod o+r /usr/share/keyrings/caddy-stable-archive-keyring.gpg
sudo chmod o+r /etc/apt/sources.list.d/caddy-stable.list
sudo apt update
sudo apt install -y caddy
sudo adduser --system --group --home /home/chekscan chekscan
sudo mkdir -p /opt/chekscan /var/lib/chekscan /var/log/chekscan /etc/chekscan
sudo chown -R chekscan:chekscan /var/lib/chekscan /var/log/chekscan /opt/chekscan
```

4. Скопіюйте репозиторій у `/opt/chekscan` (замініть URL на адресу вашого GitHub repository), створіть середовище і встановіть залежності:

```bash
sudo -u chekscan git clone <REPOSITORY_URL> /opt/chekscan
cd /opt/chekscan
sudo -u chekscan python3.12 -m venv .venv
sudo -u chekscan .venv/bin/pip install --upgrade pip
sudo -u chekscan .venv/bin/pip install -r requirements-runtime.lock
```

5. Створіть `/etc/chekscan/chekscan.env` через `sudo nano`. Заповніть параметри з розділу 4. Для генерації окремого deployment key виконайте `openssl rand -hex 32` на довіреній машині та введіть результат у файл секретів. Не вставляйте його в командний рядок, історію shell чи Git. Захистіть файл:

```bash
sudo chown root:chekscan /etc/chekscan/chekscan.env
sudo chmod 640 /etc/chekscan/chekscan.env
```

6. Ініціалізуйте базу і перевірте конфігурацію:

```bash
sudo -u chekscan bash -lc 'cd /opt/chekscan && set -a && source /etc/chekscan/chekscan.env && set +a && .venv/bin/python -m app.init_db'
```

Команда `python -m app.init_db` ідемпотентна: створює потрібні таблиці, не видаляючи наявні записи.

7. Встановіть systemd unit і Caddy config:

```bash
sudo cp deploy/chekscan.service.example /etc/systemd/system/chekscan.service
sudo cp deploy/Caddyfile.example /etc/caddy/Caddyfile
sudo nano /etc/caddy/Caddyfile
sudo systemctl daemon-reload
sudo systemctl enable --now chekscan
sudo systemctl reload caddy
```

У Caddyfile замініть `chekscan.example.com` на домен, DNS якого вже вказує на VM. Caddy автоматично отримає TLS-сертифікат для домену. Для тесту без домену не передавайте ключ через незахищений HTTP: спочатку налаштуйте HTTPS.

8. Перевірте стан і журнали:

```bash
sudo systemctl status chekscan
sudo journalctl -u chekscan -n 100 --no-pager
curl -fsS https://YOUR_DOMAIN/health
curl -fsS https://YOUR_DOMAIN/version
```

## 6. Health check, smoke checks і перезапуск

- Health endpoint: `GET /health` — не викликає LLM.
- Build/version endpoint: `GET /version` — повертає `app_version`, `git_commit`, model/model_version і template_version.
- Access denied: `GET /api/usage` без `X-API-Key` має повернути 401. Перевірте також, що UI просить ключ.
- Реальний сценарій: увійдіть deployment key у UI, завантажте тестове фото з дозволеного демонстраційного набору, перевірте результат і підтвердження. Переконайтеся, що `AI_ENABLED=true` і використано той model ID, який затверджено в PR19/`docs/measurements.md`.
- Невалідний файл: PDF або текстовий файл має бути відхилений як invalid input, без виклику моделі.
- Kill switch: тимчасово встановіть `AI_ENABLED=false` і перезапустіть сервіс; POST має повертати контрольовану помилку `unavailable`. Після перевірки поверніть `AI_ENABLED=true` і повторіть основний сценарій.
- UI: перевірте завантаження, редагування, підтвердження, історію, помилку моделі та кнопку повтору.
- Логи: `journalctl -u chekscan` і JSONL у `/var/log/chekscan/`; перед передачею логів перевірте, що в них немає ключів чи персональних даних.
- Перезапуск: `sudo systemctl restart chekscan`; повторіть health/version, відкрийте попередній чек і перевірте, що `/api/usage` зберіг лічильник бюджету. Також повторіть реальний сценарій після рестарту.

Для production smoke test не використовуйте особисті чеки: завантажуйте тільки синтетичні/демонстраційні зразки без персональних даних.

## 7. Оновлення, release і rollback

Перед кожним оновленням:
1. Зробіть резервну копію SQLite.
2. Перевірте тести на чистому clone/venv.
3. Збережіть поточний Git commit як відому робочу версію.
4. Оновіть код і залежності; не перезаписуйте `/etc/chekscan/chekscan.env`.
5. Запустіть `python -m app.init_db`, потім `sudo systemctl restart chekscan`.
6. Перевірте `/health`, `/version`, захист 401, UI та реальний модельний сценарій.

Приклад резервного копіювання (виконуйте під час короткого maintenance або через SQLite backup API):

```bash
sudo systemctl stop chekscan
sudo -u chekscan cp /var/lib/chekscan/chekscan.db /var/lib/chekscan/chekscan.db.backup
sudo systemctl start chekscan
```

Rollback: поверніть робочий Git tag/commit, відновіть сумісний lock-файл, виконайте `python -m app.init_db` і перезапустіть сервіс. Не відновлюйте стару копію БД поверх новішої, якщо після релізу в ній з'явилися важливі записи. Перед релізом створіть annotated tag, наприклад `v0.5.0`, і збережіть commit hash. У production встановіть `GIT_COMMIT` у systemd EnvironmentFile відповідно до deployed commit.

## 8. Що ще треба виконати вручну

Цей репозиторій не може створити OCI tenancy, VM, DNS, TLS, секрети або запустити зовнішній LLM від імені власника. Після виконання розділу 5 потрібно додати URL сервісу, commit hash, модель і фактичні результати smoke checks у README та release notes. До цього моменту deployment status — **не розгорнуто / очікує ручного виконання**.


## 9. Рекомендована послідовність комітів

Після локального перегляду diff створіть коміти окремими логічними блоками:
1. `feat(stage5): production configuration and api access`
2. `feat(stage5): persist daily budget in sqlite`
3. `chore(stage5): pin runtime and test dependencies`
4. `docs(stage5): deployment, smoke checks and rollback`

Після успішного реального smoke test створіть annotated release tag (наприклад `v0.5.0`). Не створюйте release tag до фактичного deploy і перевірки моделі.
