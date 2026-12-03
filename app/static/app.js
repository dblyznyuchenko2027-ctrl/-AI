"use strict";
/* Клієнт API ЧекСкан AI. Усе, що приходить із сервера (текст моделі, назви, примітка), вставляється як ТЕКСТ:
   el() ставить textContent / append(рядок); розмітка зі строк не будується (це перевіряє тест). */

const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "text") n.textContent = v;
    else if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids) if (c !== null && c !== undefined) n.append(c);
  return n;
};

/* ---------- словники: вид помилки → крок; позначки; підписи ---------- */
const ERROR_HINT = {
  invalid_input: "Виправте файл або примітку й спробуйте ще раз.",
  not_found: "Оновіть список «Мої чеки» і відкрийте чек знову.",
  conflict: "Оновіть чек: його стан міг змінитися.",
  timeout: "Зачекайте кілька секунд і повторіть.",
  rate_limit: "Провайдер обмежив частоту запитів. Зачекайте й повторіть.",
  user_rate_limit: "Ви досягли власного ліміту запитів. Дочекайтеся Retry-After.",
  internal: "Внутрішня помилка. Назвіть розробнику код запиту.",
  unavailable: "Сервіс тимчасово недоступний — спробуйте трохи пізніше.",
  auth: "Повтор нічого не змінить. Повідомте розробника й назвіть код запиту.",
  bad_request: "Повтор нічого не змінить. Повідомте розробника й назвіть код запиту.",
  invalid_output: "Зробіть чіткіше фото без відблисків і спробуйте знову.",
  budget: "Ліміт оновиться завтра. Повторювати зараз немає сенсу.",
  recording_missing: "Це тестовий режим: для цього файлу немає записаної відповіді.",
  access_denied: "Введіть актуальний ключ доступу й оновіть сторінку.",
};
const UNKNOWN_ERROR = { title: "Щось пішло не так.", hint: "Спробуйте пізніше. Якщо повторюється — назвіть розробнику код запиту." };
const KIND_LABEL = {
  main: "Основна модель", fallback: "Запасний варіант (не основна модель)", cache: "З кешу (раніше збережена відповідь)",
  mock: "Підставний провайдер — тестові дані, не з вашого фото", recorded: "Записана відповідь — тестовий режим",
};
const CHECK_LABEL = {
  schema: "Структура відповіді відповідає схемі",
  rules: "Дата, валюта та знаки чисел коректні",
  line_arithmetic: "У кожному рядку кількість × ціна = сума",
  subtotal_matches: "Сума позицій дорівнює проміжній сумі чека",
  total_matches: "Позиції + збори дорівнюють підсумку на чеку",
  ocr_total_found: "Підсумок знайдено в тексті OCR (незалежне читання фото)",
};
const FX_SOURCE = { nbu: "НБУ", cache: "НБУ, з кешу", mock: "підставний курс — тестові дані" };
const FIELD_LABEL = {
  merchant: "Продавець", purchase_date: "Дата покупки", currency: "Валюта", total_stated: "Підсумок на чеку",
  items: "Позиції", subtotal: "Проміжна сума", extra_charges: "Збори і податки",
};
const STATE_LABEL = { none: "", awaiting_confirmation: "очікує підтвердження", confirmed: "підтверджено" };

/* ---------- стан застосунку ---------- */
const S = {
  cfg: null, apiKey: "", file: null, key: null, state: "empty", ctrl: null, timer: null, countdown: null,
  variants: [], cur: 0, editing: false, previewUrl: null, longAnnounced: false, busyConfirm: false,
};

const newKey = () => (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2));
const mb = (b) => (b / 1048576).toFixed(1);
const num = (v) => (v === null || v === undefined ? "—" : Number(v).toLocaleString("uk-UA", { maximumFractionDigits: 2 }));
const announce = (t) => { const l = $("live"); l.textContent = ""; setTimeout(() => { l.textContent = t; }, 50); };
async function readJson(r) { try { return await r.json(); } catch { return null; } }
async function apiFetch(url, options = {}) {
  const headers = new Headers(options.headers || {});
  if (S.apiKey) headers.set("X-API-Key", S.apiKey);
  return fetch(url, { ...options, headers });
}

/* ---------- кнопки й поля — функція стану ---------- */
function applyState(state) {
  S.state = state;
  const busy = state === "waiting";
  $("main").setAttribute("aria-busy", String(busy));
  $("file").disabled = busy;
  $("note").disabled = busy;
  $("submit").disabled = busy || !inputValid(false);
  $("submit").textContent = S.variants.length ? "Розпізнати ще раз (новий варіант)" : "Розпізнати";
  $("cancel").hidden = !busy;
  $("wait").hidden = !busy;
  $("empty").hidden = busy || S.variants.length > 0;
  $("submit-hint").hidden = !!S.file && inputValid(false);
}

/* ---------- введення: межі беремо з /api/ui-config, не з власних констант ---------- */
function fileProblem() {
  if (!S.file) return "Виберіть фото чека.";
  if (!S.cfg.accepted_types.includes(S.file.type)) return "Потрібне зображення JPEG, PNG або WebP.";
  if (S.file.size === 0) return "Файл порожній.";
  if (S.file.size > S.cfg.max_image_bytes) return `Файл завеликий: ${mb(S.file.size)} МБ, дозволено до ${mb(S.cfg.max_image_bytes)} МБ.`;
  return "";
}
function noteProblem() {
  const n = $("note").value.length;
  return n > S.cfg.note_max_chars ? `Примітка задовга: ${n} символів, дозволено до ${S.cfg.note_max_chars}.` : "";
}
function setFieldError(inputId, errId, msg) {
  const p = $(errId); p.textContent = msg; p.hidden = !msg;
  const i = $(inputId);
  if (msg) i.setAttribute("aria-invalid", "true"); else i.removeAttribute("aria-invalid");
}
function inputValid(show) {
  const f = fileProblem(), n = noteProblem();
  if (show) { setFieldError("file", "file-error", S.file ? f : ""); setFieldError("note", "note-error", n); }
  return !f && !n;
}

$("file").addEventListener("change", () => {
  S.file = $("file").files[0] || null;
  S.key = newKey();
  if (S.previewUrl) { URL.revokeObjectURL(S.previewUrl); S.previewUrl = null; }
  const box = $("preview");
  box.hidden = !S.file;
  if (S.file) {
    $("file-info").textContent = `${S.file.name} · ${mb(S.file.size)} МБ`;   // ім'я файлу — недовірений текст
    if (S.cfg.accepted_types.includes(S.file.type)) { S.previewUrl = URL.createObjectURL(S.file); $("thumb").src = S.previewUrl; }
    else $("thumb").removeAttribute("src");
  }
  clearError(); inputValid(true); applyState(S.state === "waiting" ? "waiting" : "ready");
});
$("note").addEventListener("input", () => {
  S.key = newKey();                      // інша примітка — інший запит, інший ключ ідемпотентності
  $("note-count").textContent = $("note").value.length;
  inputValid(true); applyState(S.state);
});

/* ---------- відправлення ---------- */
$("form").addEventListener("submit", (e) => { e.preventDefault(); runRecognition(); });
$("cancel").addEventListener("click", () => { if (S.ctrl) S.ctrl.abort(); });

async function runRecognition(bypassCache = false) {
  if (S.state === "waiting") return;                       // захист від подвійного натискання
  if (S.variants.some((v) => v.edited) && S.variants[S.cur] && S.variants[S.cur].edited &&
      !confirm("У поточному варіанті є ваші правки. Новий варіант зʼявиться поруч, правки не втратяться. Продовжити? Це новий виклик моделі.")) return;
  clearError();
  if (!inputValid(true)) return;
  applyState("waiting"); startWait();
  S.ctrl = new AbortController();
  const fd = new FormData();
  fd.append("file", S.file); fd.append("note", $("note").value);
  try {
    const r = await apiFetch("/receipts", { method: "POST", body: fd, signal: S.ctrl.signal, headers: { "Idempotency-Key": S.key, ...(bypassCache ? { "X-Bypass-Cache": "true" } : {}) } });
    const body = await readJson(r);
    stopWait();
    if (!r.ok) { applyState("error"); showServerError(r, body, () => runRecognition(true)); return; }
    S.key = newKey();
    S.variants.push(body); S.cur = S.variants.length - 1; S.editing = false;
    history.replaceState(null, "", `?id=${encodeURIComponent(body.id)}`);
    applyState("result"); renderResult(); announce(resultAnnouncement(body)); loadHistory();
  } catch (e) {
    stopWait();
    applyState("error");
    if (e && e.name === "AbortError") showCancelled();
    else showConnectionError(() => runRecognition(true));
  }
}

function startWait() {
  const t0 = Date.now(); S.longAnnounced = false; $("wait-sec").textContent = "0";
  announce("Розпізнаємо чек. Зазвичай це займає кілька секунд.");
  S.timer = setInterval(() => {
    const s = Math.floor((Date.now() - t0) / 1000);
    $("wait-sec").textContent = s;
    if (s >= 10 && !S.longAnnounced) { S.longAnnounced = true; announce("Триває довше звичайного. Можна скасувати очікування."); }
  }, 1000);
}
function stopWait() { clearInterval(S.timer); S.timer = null; }

/* ---------- помилки ---------- */
function clearError() {
  clearTimeout(S.countdown);
  const b = $("error-box"); b.hidden = true; b.replaceChildren(); b.className = "error-box";
  setFieldError("file", "file-error", ""); setFieldError("note", "note-error", "");
}
function startCountdown(btn, secs) {
  let n = secs;
  const tick = () => {
    if (n <= 0) { btn.disabled = false; btn.textContent = "Повторити"; return; }
    btn.disabled = true; btn.textContent = `Повторити через ${n} с`; n -= 1; S.countdown = setTimeout(tick, 1000);
  };
  tick();
}
function errorBox({ title, hint, requestId, retry, retryAfter, info }) {
  const b = $("error-box"); b.replaceChildren(); b.className = "error-box" + (info ? " info" : ""); b.hidden = false;
  b.append(el("h2", { text: title }), el("p", { text: hint }));
  if (retry) {
    const btn = el("button", { type: "button", class: "primary", text: "Повторити", onclick: retry });
    b.append(el("p", {}, btn));
    if (retryAfter > 0) startCountdown(btn, retryAfter);
  }
  if (requestId) {
    b.append(el("p", { class: "hint" }, "Код запиту: ", el("code", { text: requestId }), " ",
      el("button", { type: "button", text: "Копіювати", onclick: () => navigator.clipboard && navigator.clipboard.writeText(requestId) })));
  }
  announce(title);
}
function showServerError(r, body, retry) {
  const err = body && body.error;
  if (!err || typeof err !== "object") {
    return errorBox({ title: "Сервер повернув неочікувану відповідь.", hint: UNKNOWN_ERROR.hint, retry });
  }
  const known = Object.prototype.hasOwnProperty.call(ERROR_HINT, err.kind);
  const fields = Array.isArray(err.fields) ? err.fields : [];
  const own = fields.filter((f) => f.field === "file" || f.field === "note");
  own.forEach((f) => setFieldError(f.field, f.field + "-error", f.message));
  const retryAfter = parseInt(r.headers.get("Retry-After") || err.retry_after || "0", 10) || 0;
  errorBox({
    title: known && typeof err.message === "string" ? err.message : UNKNOWN_ERROR.title,
    hint: known ? ERROR_HINT[err.kind] : UNKNOWN_ERROR.hint,
    requestId: err.request_id,
    retry: err.retryable === true ? retry : null,     // повтор лише для видів із ознакою «можна повторити»
    retryAfter,
  });
}
function showConnectionError(retry) {
  errorBox({ title: "Немає звʼязку із сервером.", hint: "Перевірте мережу. Введене збережено — натисніть «Повторити».", retry });
}
function showCancelled() {
  errorBox({ title: "Очікування скасовано.", info: true, retry: () => runRecognition(true),
    hint: "Запит міг дійти до сервера й зберегтися — перевірте «Мої чеки». Якщо повторити, той самий запит не створить дубліката. Введене збережено." });
}

/* ---------- результат ---------- */
function resultAnnouncement(r) {
  if (r.status === "not_receipt") return "На фото не касовий чек.";
  if (r.status === "unreadable") return "Чек не вдалося прочитати.";
  return "Результат готовий. Перевірте дані й підтвердіть.";
}
function provenance(r) {
  const k = r.meta.provider_kind;
  return el("p", { class: "badge " + (k === "main" ? "main" : "test") }, "Походження: " + (KIND_LABEL[k] || "невідомо"));
}
function variantTabs() {
  if (S.variants.length < 2) return null;
  const g = el("div", { class: "tabs", role: "group", "aria-label": "Варіанти розпізнавання" });
  S.variants.forEach((v, i) => g.append(el("button", {
    type: "button", text: `Варіант ${i + 1}${v.edited ? " (відредаговано)" : ""}`, "aria-pressed": String(i === S.cur),
    onclick: () => { S.cur = i; S.editing = false; renderResult(); },
  })));
  return g;
}
function missingPanel(r) {
  if (!r.missing_fields.length) return null;
  const names = r.missing_fields.map((f) => FIELD_LABEL[f] || f);
  return el("div", { class: "panel warn" }, el("h3", { text: "Даних не вистачає" }),
    el("p", { text: "Не вдалося прочитати: " + names.join(", ") + "." }),
    el("p", { text: r.status === "ok" ? "Допишіть їх вручну («Редагувати») або зробіть нове фото." : "Зробіть чіткіше фото всього чека й спробуйте ще раз." }));
}
function summaryList(r) {
  const dash = (v) => (v ? v : "— не розпізнано");
  return el("dl", {}, el("dt", { text: "Продавець" }), el("dd", { text: dash(r.merchant) }),
    el("dt", { text: "Дата" }), el("dd", { text: dash(r.purchase_date) }),
    el("dt", { text: "Валюта" }), el("dd", { text: dash(r.currency) }));
}
function itemsTable(r) {
  const t = el("table", {}, el("caption", { text: "Позиції чека" }),
    el("thead", {}, el("tr", {}, el("th", { scope: "col", text: "Назва" }), el("th", { scope: "col", class: "num", text: "К-сть" }),
      el("th", { scope: "col", class: "num", text: "Ціна" }), el("th", { scope: "col", class: "num", text: "Сума" }))));
  const tb = el("tbody");
  r.items.forEach((i) => tb.append(el("tr", {}, el("td", { text: i.name }), el("td", { class: "num", text: num(i.quantity) }),
    el("td", { class: "num", text: num(i.unit_price) }), el("td", { class: "num", text: num(i.line_total) }))));
  r.extra_charges.forEach((c) => tb.append(el("tr", {}, el("td", { text: c.name }), el("td", {}), el("td", {}), el("td", { class: "num", text: num(c.amount) }))));
  t.append(tb);
  return el("div", { style: null }, t);
}
function ocrNote(r) {
  const o = r.ocr; if (!o) return null;
  if (o.status === "failed") return { text: "OCR недоступний — чек розпізнано лише моделлю, незалежної перевірки цифр немає." };
  if (o.status === "empty") return { text: "OCR не знайшов тексту на фото — незалежної перевірки цифр немає." };
  if (o.total_found === false) return { warn: true, text: "OCR не знайшов цього підсумку серед чисел на чеку — звірте підсумок із фото." };
  if (o.total_found === true && o.lines_total) return { text: `OCR підтвердив підсумок і ${o.lines_found} із ${o.lines_total} сум рядків.` };
  return null;
}
function fxNote(r) {
  if (!r.fx || r.fx.status === "not_needed" || r.fx.status === "skipped") return null;
  if (r.fx.status === "ok") {
    return el("p", { class: "hint", text: `≈ ${num(r.total_uah)} UAH за курсом (${FX_SOURCE[r.fx.source] || r.fx.source}): ${r.fx.rate} на ${r.fx.rate_date}. Довідкова сума, не частина чека.` });
  }
  return el("p", { class: "hint", text: r.fx.status === "no_rate"
    ? "Курс для цієї валюти на дату чека не знайдено — суму в гривнях не показано."
    : "Курс НБУ тимчасово недоступний — суму в гривнях не показано. Чек це не блокує." });
}
function signals(r) {
  const box = el("div", { class: "panel" }, el("h3", { text: "Перевірки (виконує код, не модель)" }));
  const ul = el("ul", { class: "checks" });
  r.checks.forEach((c) => ul.append(el("li", { text: CHECK_LABEL[c] || c })));
  box.append(ul);
  if (r.total_matches === false) {
    box.className = "panel warn";
    box.append(el("p", { text: `Сума не збігається: пораховано ${num(r.computed_total)}, на чеку ${num(r.total_stated)}. Перевірте позиції.` }));
  }
  if (r.total_matches === null) box.append(el("p", { class: "hint", text: "Підсумок на чеку не розпізнано — порівняти суму не вдалося." }));
  const on = ocrNote(r);
  if (on) { if (on.warn) box.className = "panel warn"; box.append(el("p", on.warn ? {} : { class: "hint" }, on.text)); }
  if (r.meta.attempts > 1) box.append(el("p", { class: "hint", text: "З першої спроби відповідь не пройшла перевірку, тому модель викликали ще раз." }));
  return box;
}
function originalDetails(r) {
  if (!r.edited || !r.original) return null;
  const o = r.original;
  const lines = (o.items || []).map((i) => `${i.name}: ${num(i.quantity)} × ${num(i.unit_price)} = ${num(i.line_total)}`);
  return el("details", {}, el("summary", { text: "Показати версію моделі (до ваших правок)" }),
    el("p", { text: `Продавець: ${o.merchant || "—"}; дата: ${o.purchase_date || "—"}; валюта: ${o.currency || "—"}; підсумок на чеку: ${num(o.total_stated)}` }),
    el("ul", {}, ...lines.map((l) => el("li", { text: l }))));
}

function renderResult() {
  const box = $("result"); box.replaceChildren();
  const r = S.variants[S.cur];
  if (!r) { box.hidden = true; return; }
  box.hidden = false;
  box.append(el("h2", { id: "result-title", text: "Результат" }));
  const tabs = variantTabs(); if (tabs) box.append(tabs);
  box.append(provenance(r));

  if (r.status === "not_receipt") {
    box.append(el("div", { class: "panel warn" }, el("h3", { text: "Це не схоже на касовий чек" }),
      el("p", { text: "Завантажте фото касового чека — зображення без чека система не розпізнає." })));
    return;
  }
  if (r.status === "unreadable") {
    const m = missingPanel(r);
    box.append(m || el("div", { class: "panel warn" }, el("h3", { text: "Чек не вдалося прочитати" }), el("p", { text: "Зробіть чіткіше фото й спробуйте ще раз." })));
    return;
  }
  if (S.editing) { renderEdit(box, r); return; }

  const badges = [];
  if (r.edited) badges.push(el("span", { class: "badge", text: "✎ відредаговано" }));
  if (r.state === "confirmed") badges.push(el("span", { class: "badge main", text: "✔ підтверджено, у журналі" }));
  if (badges.length) box.append(el("p", {}, ...badges));
  box.append(summaryList(r), itemsTable(r));
  box.append(el("dl", {}, el("dt", { text: "Сума позицій" }), el("dd", { text: num(r.items_sum) }),
    el("dt", { text: "З урахуванням зборів" }), el("dd", { text: num(r.computed_total) }),
    el("dt", { text: "Підсумок на чеку" }), el("dd", { text: num(r.total_stated) })));
  const fn = fxNote(r); if (fn) box.append(fn);
  const m = missingPanel(r); if (m) box.append(m);
  box.append(signals(r));
  const od = originalDetails(r); if (od) box.append(od);

  if (r.state === "awaiting_confirmation") {
    box.append(el("div", { class: "actions" }, el("button", { type: "button", text: "Редагувати", onclick: () => { S.editing = true; renderResult(); $("e-merchant").focus(); } })));
    const where = `${r.merchant || "без назви"}, ${num(r.computed_total)} ${r.currency || ""}`.trim();
    box.append(el("div", { class: "panel" }, el("h3", { text: "Підтвердження" }),
      el("p", { text: `Буде зроблено: чек «${where}» додано в журнал витрат. Після підтвердження змінити його не можна.` }),
      el("p", { text: r.total_matches === false ? "⚠ Підстава: суму позицій і зборів НЕ збігається з підсумком на чеку — перевірте перед підтвердженням." : "Підстава: результат пройшов усі перевірки." }),
      el("button", { type: "button", class: "primary", id: "confirm-btn", text: "Підтвердити і додати в журнал", onclick: confirmCurrent })));
  } else if (r.state === "confirmed") {
    box.append(el("p", { class: "panel ok", text: "Чек збережено в журналі. Його видно в списку «Мої чеки» і після перезавантаження сторінки." }));
  }
}

/* ---------- редагування ---------- */
function editRow(i = { name: "", quantity: 1, unit_price: 0, line_total: 0 }) {
  const L = S.cfg.limits;
  const mk = (cls, label, type, val, extra = {}) => el("input", { type, class: cls, value: val, "aria-label": label, required: true, ...extra });
  const row = el("div", { class: "row-edit", role: "group", "aria-label": "Позиція" },
    mk("r-name", "Назва", "text", i.name, { maxlength: L.item_name_max }),
    mk("r-qty", "Кількість", "number", i.quantity, { min: "0", step: "any" }),
    mk("r-price", "Ціна за одиницю", "number", i.unit_price, { min: "0", step: "any" }),
    mk("r-total", "Сума рядка", "number", i.line_total, { min: "0", step: "any" }),
    el("button", { type: "button", text: "Видалити", "aria-label": "Видалити позицію", onclick: () => row.remove() }));
  return row;
}
function labelled(id, label, input, errId) {
  return el("div", { class: "field" }, el("label", { for: id, text: label }), input,
    el("p", { id: errId, class: "field-error", hidden: true }));
}
function renderEdit(box, r) {
  const L = S.cfg.limits;
  const form = el("form", { id: "edit-form", novalidate: true, "aria-label": "Редагування результату" });
  form.append(
    labelled("e-merchant", "Продавець", el("input", { type: "text", id: "e-merchant", value: r.merchant || "", maxlength: L.merchant_max, "aria-describedby": "err-merchant" }), "err-merchant"),
    labelled("e-date", "Дата покупки", el("input", { type: "date", id: "e-date", value: r.purchase_date || "", "aria-describedby": "err-purchase_date" }), "err-purchase_date"),
    labelled("e-currency", "Валюта (3 літери, напр. UAH)", el("input", { type: "text", id: "e-currency", value: r.currency || "", maxlength: 3, "aria-describedby": "err-currency" }), "err-currency"),
    labelled("e-total", "Підсумок на чеку", el("input", { type: "number", id: "e-total", min: "0", step: "any", value: r.total_stated ?? "", "aria-describedby": "err-total_stated" }), "err-total_stated"));
  const rows = el("div", { id: "e-rows" }); r.items.forEach((i) => rows.append(editRow(i)));
  form.append(el("fieldset", {}, el("legend", { text: "Позиції" }), rows,
    el("button", { type: "button", text: "Додати позицію", onclick: () => { if (rows.children.length < L.items_max) rows.append(editRow()); } }),
    el("p", { id: "err-items", class: "field-error", hidden: true })));
  form.append(el("p", { id: "err-form", class: "field-error", hidden: true }));
  form.append(el("div", { class: "actions" },
    el("button", { type: "submit", class: "primary", id: "save-edit", text: "Зберегти правки" }),
    el("button", { type: "button", text: "Скасувати правки", onclick: () => { S.editing = false; renderResult(); } })));
  form.addEventListener("submit", (e) => { e.preventDefault(); saveEdit(); });
  box.append(form);
}
function editErr(field, msg) {
  const p = $("err-" + field) || $("err-form"); p.textContent = msg; p.hidden = !msg;
}
async function saveEdit() {
  ["merchant", "purchase_date", "currency", "total_stated", "items", "form"].forEach((f) => editErr(f, ""));
  const items = [];
  for (const row of $("e-rows").children) {
    items.push({ name: row.querySelector(".r-name").value.trim(), quantity: parseFloat(row.querySelector(".r-qty").value),
      unit_price: parseFloat(row.querySelector(".r-price").value), line_total: parseFloat(row.querySelector(".r-total").value) });
  }
  if (items.some((i) => !i.name || [i.quantity, i.unit_price, i.line_total].some(Number.isNaN))) {
    return editErr("items", "У кожної позиції має бути назва та три числові значення.");
  }
  const totalRaw = $("e-total").value;
  const patch = { merchant: $("e-merchant").value.trim() || null, purchase_date: $("e-date").value || null,
    currency: $("e-currency").value.trim().toUpperCase() || null, total_stated: totalRaw === "" ? null : parseFloat(totalRaw), items };
  const r = S.variants[S.cur], btn = $("save-edit");
  btn.disabled = true;
  try {
    const resp = await apiFetch(`/receipts/${encodeURIComponent(r.id)}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(patch) });
    const body = await readJson(resp);
    if (resp.ok) { S.variants[S.cur] = body; S.editing = false; renderResult(); announce("Зміни збережено."); loadHistory(); return; }
    const err = body && body.error;
    if (err && Array.isArray(err.fields) && err.fields.length) {
      err.fields.forEach((f) => editErr(f.field, f.message));      // 422 — біля полів; введене не зникає
      announce("Є помилки у виділених полях.");
    } else {
      editErr("form", (err && ERROR_HINT[err.kind]) ? err.message + (err.request_id ? ` Код запиту: ${err.request_id}.` : "") : "Не вдалося зберегти правки. " + UNKNOWN_ERROR.hint);
    }
  } catch { editErr("form", "Немає звʼязку із сервером. Правки в формі збережено, спробуйте ще раз."); }
  finally { btn.disabled = false; }
}

/* ---------- підтвердження (виконує сервер; кнопка — лише запит) ---------- */
async function confirmCurrent() {
  if (S.busyConfirm) return;
  S.busyConfirm = true;
  const btn = $("confirm-btn"); btn.disabled = true;
  const r = S.variants[S.cur];
  try {
    const resp = await apiFetch(`/receipts/${encodeURIComponent(r.id)}/confirm`, { method: "POST" });
    const body = await readJson(resp);
    if (resp.ok) { S.variants[S.cur] = body; renderResult(); announce("Чек підтверджено й додано в журнал."); loadHistory(); }
    else { btn.disabled = false; showServerError(resp, body, null); }
  } catch { btn.disabled = false; showConnectionError(null); }
  finally { S.busyConfirm = false; }
}

/* ---------- історія: результат видно після повернення ---------- */
async function loadHistory() {
  try {
    const r = await apiFetch("/receipts");
    if (!r.ok) return;
    const list = await r.json();
    const ul = $("history"); ul.replaceChildren();
    $("history-empty").hidden = list.length > 0;
    list.forEach((x) => {
      const when = new Date(x.created_at).toLocaleString("uk-UA");
      const label = x.status === "ok" ? `${x.merchant || "без назви"} · ${num(x.total)} ${x.currency || ""}`
        : x.status === "not_receipt" ? "не чек" : "не прочитано";
      const tail = [x.edited ? "відредаговано" : "", STATE_LABEL[x.state]].filter(Boolean).join(", ");
      ul.append(el("li", {}, el("button", { type: "button", text: `${when} — ${label}${tail ? " (" + tail + ")" : ""}`, onclick: () => openReceipt(x.id) })));
    });
  } catch { /* історія — необов'язкова частина: збій тут не ламає основний шлях */ }
}
async function openReceipt(id) {
  clearError();
  try {
    const resp = await apiFetch(`/receipts/${encodeURIComponent(id)}`);
    const body = await readJson(resp);
    if (!resp.ok) { applyState("error"); return showServerError(resp, body, null); }
    S.variants = [body]; S.cur = 0; S.editing = false;
    history.replaceState(null, "", `?id=${encodeURIComponent(id)}`);
    applyState("result"); renderResult(); $("result").scrollIntoView();
  } catch { showConnectionError(null); }
}

/* ---------- запуск і доступ ---------- */
async function startApp() {
  $("main").hidden = false;
  $("lim-size").textContent = mb(S.cfg.max_image_bytes); $("lim-note").textContent = S.cfg.note_max_chars;
  $("note-max").textContent = S.cfg.note_max_chars; $("note").setAttribute("maxlength", String(S.cfg.note_max_chars + 50));
  const kind = S.cfg.provider.name;
  if (kind !== "openai_compat") {
    const b = $("mode-badge"); b.hidden = false; b.className = "badge test";
    b.textContent = kind === "mock" ? "Тестовий режим: підставний провайдер" : "Режим: записані відповіді";
  }
  applyState("empty");
  await loadHistory();
  const id = new URLSearchParams(location.search).get("id");
  if (id) await openReceipt(id);
}

async function unlockAccess(key) {
  const message = $("access-error");
  message.hidden = true;
  try {
    const response = await fetch("/api/usage", { headers: { "X-API-Key": key } });
    if (!response.ok) {
      message.textContent = response.status === 401
        ? "Ключ не підійшов. Перевірте його та спробуйте ще раз."
        : "Не вдалося перевірити доступ. Спробуйте пізніше.";
      message.hidden = false;
      return false;
    }
    S.apiKey = key;
    sessionStorage.setItem("chekscan_api_key", key);
    $("access-panel").hidden = true;
    await startApp();
    return true;
  } catch {
    message.textContent = "Немає звʼязку із сервером.";
    message.hidden = false;
    return false;
  }
}

async function init() {
  try {
    const r = await fetch("/api/ui-config");
    S.cfg = await r.json();
  } catch {
    return errorBox({ title: "Немає звʼязку із сервером.", hint: "Оновіть сторінку, коли мережа зʼявиться.", retry: () => location.reload() });
  }
  if (S.cfg.access_required) {
    $("main").hidden = true;
    $("access-panel").hidden = false;
    $("access-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const key = $("access-key").value.trim();
      if (!key) {
        $("access-error").textContent = "Введіть ключ доступу.";
        $("access-error").hidden = false;
        return;
      }
      if (await unlockAccess(key)) $("access-key").value = "";
    });
    const saved = sessionStorage.getItem("chekscan_api_key") || "";
    if (saved && await unlockAccess(saved)) return;
    return;
  }
  await startApp();
}
init();
