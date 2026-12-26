// Хід агента — одним блоком, як на arena.ai: кроки (команди, читання, запис, пошук, думки) рядками з іконками,
// поруч текст відповіді. Дії на вашому ПК (через hub.py) виділені окремим кольором.
import { html, useState, Icon, cx, openModal, closeModal, Modal, copy } from "../lib.js";
import { Markdown } from "../amd.js";
import { t, tPlural } from "../i18n.js";

const toolName = (p) => String(p.type || "").replace(/^tool-/, "");
const isDone = (p) => /output-available|output-error/.test(p.state || "") || p.state === "done";
const failed = (p) => p.state === "output-error" || (p.output && (p.output.status === "error" || (p.output.exit_code != null && p.output.exit_code !== 0)));
const short = (s, n = 90) => { s = String(s || "").replace(/\s+/g, " ").trim(); return s.length > n ? s.slice(0, n - 1) + "…" : s; };
const t_open = (p) => t("Відкрити") + " " + fname((p.input || {}).path || (p.input || {}).file_path || t("файл"));
const fname = (p) => String(p || "").split("/").pop() || p;

// ── дії через hub.py — це вже ваш ПК ─────────────────────────────────────────
const HUB_RE = /(?:^|[\s;&|(])(?:python3?|py(?:\s+-3)?)\s+[^\s]*hub\.py\s+([\w-]+)\s*([\s\S]*)$/;
const PC_LABEL = {
  status: ["plug", "Підключився до вашого ПК", "Підключається до ПК"], ls: ["folder-open", "Переглянув папку на ПК", "Переглядає папку на ПК"],
  read: ["file-text", "Прочитав файл з ПК", "Читає файл з ПК"], write: ["file-pen", "Записав файл на ПК", "Записує файл на ПК"],
  run: ["square-terminal", "Виконав команду на ПК", "Виконує команду на ПК"], send: ["download", "Передав вам файл", "Передає файл"],
  get: ["paperclip", "Забрав ваше вкладення", "Забирає вкладення"], next: ["message-square", "Прочитав ваші повідомлення", "Перевіряє ваші повідомлення"],
  reply: ["message-circle", "Відповів у програму", "Відповідає у програму"], ask: ["circle-help", "Поставив вам питання", "Ставить питання"],
  help: ["book-open", "Переглянув команди hub.py", "Дивиться команди hub.py"], progress: ["sparkles", "Оновив прогрес", "Оновлює прогрес"],
};
function pcLabel(sub) {
  const row = PC_LABEL[sub];
  return row ? [row[0], t(row[1]), t(row[2])] : null;
}
function hubCall(p) {
  if (toolName(p) !== "bash") return null;
  const cmd = String((p.input || {}).command || "");
  const m = cmd.match(HUB_RE);
  if (!m) return null;
  const sub = m[1].toLowerCase();
  let arg = m[2].replace(/\s--?(out|from|attach|file|timeout|shell|cwd|wait|o|f)\s+\S+/g, "").trim();
  arg = arg.replace(/^["']|["']$/g, "");
  return { sub, arg: short(arg, 120) };
}

// ── класифікація кроку ───────────────────────────────────────────────────────
function classify(p) {
  const n = toolName(p), i = p.input || {}, o = p.output || {};
  const hub = hubCall(p);
  if (hub) return { group: "run", hub };          // 6.5: команди йдуть пачкою «Виконав команди · N», як на сайті; дії на ПК всередині підсвічені
  const path = i.path || i.file_path || i.filename || "";
  const one = (icon, done, doing, extra = {}) => ({ group: "single", one: true, icon, done, doing, ...extra });
  switch (n) {
    // команди
    case "bash": case "shell_command": return { group: "run" };
    // перегляд: файли, пошук у файлах, сторінки
    case "read_file": return { group: "explore", item: t("Прочитав") + " " + fname(path) };
    case "list_files": return { group: "explore", item: t("Переглянув") + " " + (i.path || i.dir || t("папку")) };
    case "grep_files": return { group: "explore", item: t("Шукав «{term}» у файлах", {term: short(i.pattern, 50)}) };
    case "glob_files": return { group: "explore", item: t("Знайшов файли «{term}»", {term: short(i.pattern, 50)}) };
    case "fetch_page": case "web_fetch": return { group: "explore", item: t("Прочитав сторінку") + " " + short((i.url || "").replace(/^https?:\/\//, ""), 60) };
    // зміни файлів
    case "write_file": return { group: "file", one: true, verb: t("Записав"), path };
    case "create_file": return { group: "file", one: true, verb: t("Створив"), path };
    case "edit_file": return { group: "edit", item: t("Змінив") + " " + fname(path), path };
    case "apply_patch": { const m = String(i.input || "").match(/^(?:\+\+\+ b\/|\*\*\* (?:Update|Add) File: )(.+)$/m); return { group: "edit", item: t("Змінив") + " " + fname(m ? m[1].trim() : t("файл")), path: m ? m[1] : "" }; }
    case "delete_file": return { group: "edit", item: t("Видалив") + " " + fname(path), path };
    case "present_file": return { group: "edit", item: t("Показав") + " " + fname(path), path };
    // пошук в інтернеті й медіа
    case "web_search": return { group: "web", query: i.query || "", item: "«" + short(i.query || "", 80) + "»" };
    case "image_search": return { group: "search", one: true, query: i.query || "", images: true };
    case "fetch_media": return one("image", t("Знайшов медіа «{term}»", {term: short(i.query, 50)}), t("Шукає медіа «{term}»", {term: short(i.query, 50)}));
    case "generate_image": return { group: "media", one: true, label: isDone(p) ? t("Згенерував зображення") : t("Генерує зображення…"), url: o.url || (o.images && o.images[0] && (o.images[0].url || o.images[0])) || "" };
    case "generate_speech": return { group: "media", one: true, audio: true, label: isDone(p) ? t("Згенерував мовлення") : t("Генерує мовлення…"), url: o.url || o.audioUrl || "" };
    case "add_voice": return one("volume-2", t("Підібрав голос"), t("Підбирає голос"));
    // процеси, сервери, збирання
    case "start_process": return one("play", t("Запустив") + " " + short(i.name || i.command || t("процес"), 60), t("Запускає") + " " + short(i.name || i.command || t("процес"), 60), { out: true });
    case "get_process_output": return one("scroll-text", t("Подивився вивід процесу"), t("Читає вивід процесу"), { out: true });
    case "stop_process": return one("circle-stop", t("Зупинив процес"), t("Зупиняє процес"));
    case "install_npm_packages": return one("package", t("Встановив пакети") + " " + short([].concat(i.packages || []).join(", "), 60), t("Встановлює пакети"), { out: true });
    case "build_project": return one("hammer", t("Зібрав проєкт"), t("Збирає проєкт"), { out: true });
    case "build_and_start": return one("rocket", t("Зібрав і запустив застосунок"), t("Збирає й запускає застосунок"), { out: true });
    case "deploy_project": return one("cloud-upload", t("Опублікував проєкт"), t("Публікує проєкт"), { out: true });
    // план, питання, службове
    case "propose_plan": case "update_plan": return { group: "plan", one: true, update: n === "update_plan" };
    case "ask_user": return { group: "ask", one: true };
    case "list_connector_tools": return one("plug", t("Подивився інструменти") + " " + (i.connector || i.slug || t("конектора")), t("Завантажує інструменти конектора"));
    case "compact": return one("archive", t("Стиснув памʼять розмови"), t("Стискає памʼять розмови"));
    default: return { group: "tools", item: t("Використав") + " " + n.replace(/__/g, " · ").replace(/_/g, " ") };
  }
}
const GROUP = {
  run: { icon: "square-terminal", done: (n) => (n === 1 ? t("Виконав команду") : t("Виконав команди · {n}", {n})), doing: () => t("Виконує команди") },
  web: { icon: "globe", done: (n) => (n === 1 ? t("Шукав в інтернеті") : t("Шукав в інтернеті · {n}", {n})), doing: () => t("Шукає в інтернеті") },
  explore: { icon: "eye", done: (n) => t("Переглянув · {n}", {n}), doing: () => t("Переглядає") },
  edit: { icon: "file-pen", done: (n) => t("Змінив файли · {n}", {n}), doing: () => t("Змінює файли") },
  tools: { icon: "wand-sparkles", done: (n) => (n === 1 ? t("Використав інструмент") : t("Інструменти · {n}", {n})), doing: () => t("Працює з інструментами") },
};

// розбити частини повідомлення на рядки для показу
export function rows(parts, running) {
  const out = [];
  let cur = null;
  for (const p of parts || []) {
    if (!p || p.type === "step-start") continue;
    if (p.type === "text") { cur = null; if (String(p.text || "").trim()) out.push({ kind: "text", p }); continue; }
    if (p.type === "reasoning") { cur = null; out.push({ kind: "think", p }); continue; }
    if (p.type === "error") { cur = null; out.push({ kind: "error", text: p.errorText }); continue; }
    if (p.type === "file" && /^image\//.test(p.mediaType || "")) { cur = null; out.push({ kind: "image", url: p.url }); continue; }
    if (!String(p.type).startsWith("tool-")) continue;
    const c = classify(p);
    if (c.one) { cur = null; out.push({ kind: c.group, p, c }); continue; }
    if (cur && cur.kind === "group" && cur.group === c.group) { cur.items.push({ p, c }); continue; }
    cur = { kind: "group", group: c.group, items: [{ p, c }] };
    out.push(cur);
  }
  return out;
}

// ── окремі рядки ─────────────────────────────────────────────────────────────
function Row({ icon, label, tone, busy, children, meta, onToggle, open }) {
  return html`<div class=${cx("at-step", tone, busy && "busy", open && "open")}>
    <button class="at-step-head" onClick=${onToggle} disabled=${!onToggle}>
      <span class="at-step-ic">${busy ? html`<span class="at-dot-pulse"></span>` : html`<${Icon} name=${icon} size=${15} />`}</span>
      <span class=${cx("at-step-label", busy && "at-shimmer")}>${label}</span>
      ${meta ? html`<span class="at-step-meta">${meta}</span>` : null}
      ${onToggle ? html`<${Icon} name="chevron-right" size=${14} class="chev" />` : null}
    </button>
    ${open && children ? html`<div class="at-step-body">${children}</div>` : null}
  </div>`;
}
// 6.5: у виводі команд посилання (сервери, сайти, превʼю) — клікабельні кнопки, як «Workspace» на сайті
const URL_RE = /https?:\/\/[^\s"'<>)\]]+/g;
function Links({ text }) {
  const urls = [...new Set(String(text || "").match(URL_RE) || [])].filter((u) => !/hub\.py|extendsclass/.test(u)).slice(0, 4);
  if (!urls.length) return null;
  return html`<div class="at-links">${urls.map((u) => { let host = u; try { const x = new URL(u); host = x.host + (x.pathname.length > 1 ? x.pathname.slice(0, 24) : ""); } catch (e) { /* */ }
    return html`<a class="at-link" href=${u} target="_blank" rel="noreferrer"><${Icon} name="external-link" size=${12} />${host}</a>`; })}</div>`;
}
function Out({ text }) { return text ? html`<pre class="at-out">${String(text).slice(0, 6000)}</pre><${Links} text=${text} />` : null; }
// перегляд файлу, який агент записав, — повністю, як на сайті при натисканні на файл
export function openFileView(name, content) {
  openModal(() => html`<${Modal} title=${name} icon="file-text" wide foot=${html`<button class="btn ghost" onClick=${() => copy(content)}><${Icon} name="copy" size=${14} />${t("Копіювати")}</button><button class="btn" onClick=${closeModal}>${t("Закрити")}</button>`}>
    <pre class="at-out at-file">${content}</pre></${Modal}>`);
}
function openImage(url) {
  openModal(() => html`<${Modal} title=${t("Зображення")} icon="image" wide foot=${html`<a class="btn ghost" href=${url} target="_blank" rel="noreferrer"><${Icon} name="external-link" size=${14} />${t("Відкрити")}</a><button class="btn" onClick=${closeModal}>${t("Закрити")}</button>`}>
    <img src=${url} alt="" style="max-width:100%;border-radius:12px;display:block;margin:auto" /></${Modal}>`);
}
function bashBody(p) {
  const o = p.output || {};
  return html`<div class="at-cmd"><code>$ ${(p.input || {}).command || ""}</code></div><${Out} text=${(o.stdout || "") + (o.stderr ? "\n" + o.stderr : "") || p.errorText} />`;
}

function Group({ r, live, replies }) {
  const [open, setOpen] = useState(false);
  const pcN = r.items.filter((x) => x.c.hub).length;
  const g = GROUP[r.group] || GROUP.tools;
  const busy = live && r.items.some((x) => !isDone(x.p));
  const n = r.items.length;
  const bad = r.items.some((x) => failed(x.p));
  let label = busy ? g.doing() : g.done(n);
  let icon = g.icon, meta = "";
  if (r.group === "edit" && n === 1) label = busy ? r.items[0].c.item.replace(/^\S+/, t("Пише")) : r.items[0].c.item;
  if (r.group === "explore" && n === 1 && !busy) label = r.items[0].c.item;
  if (r.group === "tools" && n === 1) label = busy ? r.items[0].c.item.replace(/^(?:Використав|Used)/, t("Використовує")) : r.items[0].c.item;
  if (r.group === "run" && n === 1 && r.items[0].c.hub) { const h = r.items[0].c.hub; const L = pcLabel(h.sub) || ["monitor", t("Дія на ПК:") + " " + h.sub, t("Дія на ПК:") + " " + h.sub]; icon = L[0]; label = busy ? L[2] : L[1]; meta = h.arg; }
  else if (r.group === "run" && n === 1) { const cmd = (r.items[0].p.input || {}).command || ""; label = busy ? t("Виконує команду") : t("Виконав команду"); meta = short(cmd, 70); }
  else if (r.group === "run" && pcN) meta = pcN === n ? t("на вашому ПК") : t("з них на ПК: {n}", {n:pcN});
  if (r.group === "web" && n === 1) meta = r.items[0].c.item;
  return html`<${Row} icon=${icon} label=${label} meta=${meta} busy=${busy} tone=${cx(pcN && "pc", bad && "warn")} open=${open} onToggle=${() => setOpen(!open)}>
    ${r.items.map(({ p, c }, i) => html`<div class=${cx("at-sub", c.hub && "pc")} key=${i}>
      ${c.hub ? html`<div class="at-sub-line"><${Icon} name=${(pcLabel(c.hub.sub) || ["monitor"])[0]} size=${13} /> <b>${(pcLabel(c.hub.sub) || [0, t("Дія на ПК:") + " " + c.hub.sub])[1]}</b> <span class="muted">${c.hub.arg}</span></div>
          ${c.hub.sub === "reply" && (replies || [])[0] ? html`<div class="at-reply"><${Markdown} text=${replies[0]} /></div>` : html`<${Out} text=${((p.output || {}).stdout || "") + ((p.output || {}).stderr ? "\n" + p.output.stderr : "")} />`}`
        : r.group === "run" ? bashBody(p)
        : r.group === "web" ? html`<div class="at-sub-line"><${Icon} name="search" size=${13} /> ${c.item}</div>${((p.output || {}).results || []).slice(0, 6).map((x, k) => html`<a class="at-sub-line link" key=${k} href=${x.url} target="_blank" rel="noreferrer"><${Icon} name="link" size=${12} /> ${short(x.title || x.url, 90)}</a>`)}`
        : html`<div class="at-sub-line"><${Icon} name=${failed(p) ? "circle-x" : "check"} size=${13} /> ${c.item}</div>`}
      ${r.group === "edit" && (p.input || {}).content ? html`<button class="at-open" onClick=${() => openFileView(fname((p.input || {}).path || (p.input || {}).file_path || t("файл")), p.input.content)}><${Icon} name="file-text" size=${13} />${t_open(p)}</button><${Out} text=${String(p.input.content).slice(0, 1500)} />` : null}
      ${r.group === "edit" && toolName(p) === "apply_patch" ? html`<${Out} text=${p.input.input} />` : null}
      ${r.group === "explore" && p.output && (p.output.matches || p.output.files) ? html`<${Out} text=${[].concat(p.output.matches || p.output.files).map((x) => (typeof x === "string" ? x : x.path || JSON.stringify(x))).join("\n")} />` : null}
      ${r.group === "edit" && (p.input || {}).new_string ? html`<${Out} text=${p.input.new_string} />` : null}
      ${r.group === "tools" && p.output ? html`<${Out} text=${typeof p.output === "string" ? p.output : JSON.stringify(p.output, null, 1)} />` : null}
    </div>`)}
  <//>`;
}

function PcRow({ r, live }) {
  const [open, setOpen] = useState(false);
  const { sub, arg } = r.c.hub;
  const [icon, done, doing] = pcLabel(sub) || ["monitor", t("Дія на ПК:") + " " + sub, t("Дія на ПК:") + " " + sub];
  const busy = live && !isDone(r.p);
  const o = r.p.output || {};
  const bad = failed(r.p) || /^(?:ПОМИЛКА|ERROR)/.test(o.stdout || "");
  return html`<${Row} icon=${icon} tone=${cx("pc", bad && "warn")} busy=${busy} label=${busy ? doing : done} meta=${arg} open=${open} onToggle=${() => setOpen(!open)}>
    <${Out} text=${(o.stdout || "") + (o.stderr ? "\n" + o.stderr : "")} />
  <//>`;
}

// запис файла — картка як на сайті: назва, кількість рядків, перші рядки й «Відкрити»
function FileCard({ r, live }) {
  const [open, setOpen] = useState(false);
  const i = r.p.input || {}, busy = live && !isDone(r.p);
  const content = String(i.content || "");
  const lines = content ? content.split("\n").length : 0;
  const name = fname(r.c.path || t("файл"));
  return html`<div class=${cx("at-step", busy && "busy")}>
    <button class="at-step-head" onClick=${() => setOpen(!open)}><span class="at-step-ic">${busy ? html`<span class="at-dot-pulse"></span>` : html`<${Icon} name="file-pen" size=${15} />`}</span>
      <span class=${cx("at-step-label", busy && "at-shimmer")}>${busy ? t("Пише") + " " + name : r.c.verb + " " + name}</span>${lines ? html`<span class="at-step-meta">${tPlural(lines, "рядок", "рядки", "рядків")}</span>` : null}<${Icon} name="chevron-right" size=${14} class="chev" /></button>
    ${content ? html`<div class=${cx("at-filecard", open && "open")} onClick=${() => openFileView(name, content)} title=${t("Відкрити")}>
      <div class="at-fc-head"><${Icon} name="file-text" size=${13} /><b>${name}</b><span class="grow"></span><span class="at-fc-open">${t("Відкрити")}</span></div>
      <pre>${content.split("\n").slice(0, open ? 40 : 6).join("\n")}</pre></div>` : null}
  </div>`;
}

function Single({ r, live }) {
  const [open, setOpen] = useState(false);
  const busy = live && !isDone(r.p);
  const o = r.p.output;
  const text = !r.c.out || !o ? "" : typeof o === "string" ? o : [o.stdout, o.stderr, o.output, o.logs, o.message].filter(Boolean).join("\n") || JSON.stringify(o, null, 1);
  return html`<${Row} icon=${r.c.icon} label=${busy ? r.c.doing : r.c.done} busy=${busy} tone=${failed(r.p) ? "warn" : ""} open=${open} onToggle=${text ? () => setOpen(!open) : null}>
    <${Out} text=${text} />
  <//>`;
}

function Think({ p, live }) {
  const [open, setOpen] = useState(false);
  const busy = live && p.state === "streaming";
  const s = Math.round((p.ms || 0) / 1000);
  const label = busy ? t("Думає…") : s >= 60 ? t("Думав {m} хв {s} с", {m: Math.floor(s / 60), s:s % 60}) : s > 1 ? t("Думав {s} с", {s}) : t("Подумав");
  return html`<${Row} icon="brain" label=${label} busy=${busy} open=${open} onToggle=${p.text ? () => setOpen(!open) : null}>
    <div class="at-think-body"><${Markdown} text=${p.text} /></div>
  <//>`;
}

function Search({ r, live }) {
  const [open, setOpen] = useState(false);
  const busy = live && !isDone(r.p);
  const q = r.c.query;
  const res = ((r.p.output || {}).results || []).slice(0, 8);
  return html`<${Row} icon=${r.c.images ? "image" : "globe"} busy=${busy} label=${busy ? t("Шукає «{term}»", {term:short(q, 60)}) : t("Шукав «{term}»", {term:short(q, 60)})}
    open=${open} onToggle=${res.length ? () => setOpen(!open) : null}>
    ${res.map((x, i) => html`<a class="at-sub-line link" key=${i} href=${x.url} target="_blank" rel="noreferrer"><${Icon} name="link" size=${12} /> ${short(x.title || x.url, 90)}</a>`)}
  <//>`;
}

function Plan({ r, live }) {
  const [open, setOpen] = useState(true);
  const i = r.p.input || {};
  const text = i.plan || i.markdown || i.content || (Array.isArray(i.steps) ? i.steps.map((s, n) => `${n + 1}. ${s.title || s}`).join("\n") : "");
  return html`<${Row} icon="list-checks" label=${live && !isDone(r.p) ? (r.c.update ? t("Оновлює план…") : t("Складає план…")) : (r.c.update ? t("Оновив план") : t("План"))} busy=${live && !isDone(r.p)} open=${open} onToggle=${text ? () => setOpen(!open) : null}>
    <div class="at-plan-body"><${Markdown} text=${text} /></div>
  <//>`;
}

function Ask({ r }) {
  const i = r.p.input || {};
  const qs = i.questions || (i.question ? [{ question: i.question, options: i.options }] : []);
  return html`<${Row} icon="circle-help" label=${t("Питання до вас")} open=${true} onToggle=${null}>
    ${qs.map((q, n) => html`<div class="at-sub-line" key=${n}>${q.question || q.text || ""}${(q.options || []).length ? html` <span class="muted">(${(q.options || []).map((o) => o.label || o).join(" / ")})</span>` : ""}</div>`)}
  <//>`;
}

// ── хід агента ───────────────────────────────────────────────────────────────
export function AgentTurn({ message, live, activity, starting, replies }) {
  const list = rows(message ? message.parts : [], live);
  const lastText = [...list].reverse().find((r) => r.kind === "text");
  const tail = list[list.length - 1];
  const thinkingNow = live && (!tail || tail.kind !== "text" || tail.p.state !== "streaming") && !list.some((r) => r.kind !== "text" && rowBusy(r));
  return html`<div class=${cx("at-turn", live && "live")}>
    <div class="at-turn-avatar"><span class="at-orb"></span></div>
    <div class="at-turn-body">
      ${list.map((r, i) => {
        const k = i;
        switch (r.kind) {
          case "text": return html`<${Markdown} key=${k} text=${r.p.text} live=${live && r === lastText && r.p.state === "streaming"} />`;
          case "think": return html`<${Think} key=${k} p=${r.p} live=${live} />`;
          case "group": return html`<${Group} key=${k} r=${r} live=${live} replies=${replies} />`;
          case "file": return html`<${FileCard} key=${k} r=${r} live=${live} />`;
          case "pc": return html`<${PcRow} key=${k} r=${r} live=${live} reply=${r.c.hub && r.c.hub.sub === "reply" ? (replies || [])[0] : null} />`;
          case "search": return html`<${Search} key=${k} r=${r} live=${live} />`;
          case "plan": return html`<${Plan} key=${k} r=${r} live=${live} />`;
          case "ask": return html`<${Ask} key=${k} r=${r} />`;
          case "single": return html`<${Single} key=${k} r=${r} live=${live} />`;
          case "media": return html`<div key=${k}><${Row} icon=${r.c.audio ? "volume-2" : "image"} label=${r.c.label} busy=${live && !isDone(r.p)} />
            ${r.c.url && !r.c.audio ? html`<img class="at-gen-img" src=${r.c.url} alt="" onClick=${() => openImage(r.c.url)} />` : null}${r.c.url && r.c.audio ? html`<audio controls preload="none" src=${r.c.url}></audio>` : null}</div>`;
          case "image": return html`<img key=${k} class="at-gen-img" src=${r.url} alt="" onClick=${() => openImage(r.url)} />`;
          case "error": return html`<div key=${k} class="at-turn-error"><${Icon} name="triangle-alert" size=${15} /> ${r.text}</div>`;
          default: return null;
        }
      })}
      ${thinkingNow ? html`<div class="at-thinking"><span class="at-dot-pulse"></span><span class="at-shimmer">${activity || (starting ? t("Агент починає роботу…") : t("Думає…"))}</span></div>` : null}
    </div>
  </div>`;
}
function rowBusy(r) {
  if (r.kind === "group") return r.items.some((x) => !isDone(x.p));
  if (r.kind === "think") return r.p.state === "streaming";
  if (r.p && String(r.p.type || "").startsWith("tool-")) return !isDone(r.p);
  return false;
}

// 6.5: що зараз робить розширення в Chrome (відкриває arena.ai, прикріплює файли, вставляє задачу, надсилає) —
// тими самими рядками, що й хід агента, щоб було видно: воно справді це робить.
const EXT_IC = [[/відкрива|вкладк/i, "app-window"], [/прикріпл|файл/i, "paperclip"], [/agent|режим/i, "bot"], [/пиш|встав|запрошен|задач/i, "keyboard"],
  [/надсила|надісл/i, "send"], [/завантаж/i, "globe"], [/створ/i, "message-square-plus"]];
export function ExtSteps({ d, onRetry }) {
  const [open, setOpen] = useState(false);
  if (!d || !(d.steps || []).length) return null;
  const done = !!d.finished, ok = d.ok;
  const steps = d.steps;
  const last = steps[steps.length - 1];
  const icon = (x) => (EXT_IC.find(([re]) => re.test(x.text)) || [0, "chevron-right"])[1];
  const head = done ? (ok ? (d.type === "new_agent" ? t("Розширення передало задачу агенту на arena.ai") : t("Повідомлення доставлено агенту")) : t("Розширення не змогло:") + " " + last.text) : last.text;
  return html`<div class="at-turn at-ext"><div class="at-turn-body">
    <${Row} icon=${done ? (ok ? "circle-check" : "circle-alert") : "chrome"} tone=${done && !ok ? "warn" : "ext"} busy=${!done} label=${head}
      open=${open || !done} onToggle=${done ? () => setOpen(!open) : null}>
      ${done && !ok && onRetry ? html`<button class="at-open" onClick=${onRetry}><${Icon} name="rotate-ccw" size=${13} />${t("Спробувати ще раз")}</button>` : null}
      ${steps.map((x, i) => html`<div class="at-sub-line" key=${i}><${Icon} name=${x.state === "error" || x.state === "interrupted" ? "x" : i === steps.length - 1 && !done ? "loader-circle" : icon(x)} size=${13} class=${i === steps.length - 1 && !done ? "spin" : ""} /> ${x.text}</div>`)}
    <//></div></div>`;
}
