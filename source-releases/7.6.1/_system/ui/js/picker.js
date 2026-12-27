import {TaskOverrides,scopedMenuGuard} from "./task-overrides.js";
// 5.4 — вибір моделі: Arena · Агент, сайти (DeepSeek, Qwen, Z.ai, AI Studio) з їхніми функціями, Arena Direct (4 вкладки, Max, родини моделей)
import { html, useState, useEffect, useMemo, useRef, Icon, BrandIcon, GET, POST, store, cx, toast, openPop, ago } from "./lib.js";
import { t } from "./i18n.js";
import { gL, gatewayHint, gatewayRowHint } from "./wb-gateway-ui.js";
import { wbLoginFlow, wbSelectLogin } from "./wb-login.js";
import { refreshNativeCatalog, modelCatalogStatus } from "./wb-model-catalog.js";
import { useModules, moduleEnabled } from "./module-registry.js";
import { ARENA_LOGO, ARENA_MODE_ICONS, ARENA_MODALITY_ICONS, ARENA_MODES, ARENA_MODALITIES } from "./arena_icons.js";

export const ENGINES = {
  "arena-agent": { name: "Arena · Агент", hint: "агент у хмарі arena.ai, керує вашим ПК" },
  arena: { name: "Arena · Direct", hint: "одна модель arena.ai" },
  deepseek: { name: "DeepSeek", hint: "chat.deepseek.com" },
  qwen: { name: "Qwen", hint: "chat.qwen.ai" },
  zai: { name: "Z.ai · GLM", hint: "chat.z.ai" },
  aistudio: { name: "Google AI Studio", hint: "aistudio.google.com" },
  google: { name: "Google AI Mode", hint: "google.com · AI Mode" },
  workbuddy: { name: "CodeBuddy CLI", hint: "Офіційний CodeBuddy CLI · моделі, файли, інструменти" },
};
// SITES — сайти з агентним режимом; ALL_SITES — усі сайти, з якими можна просто поговорити
export const SITES = ["deepseek", "qwen", "zai", "aistudio"];
export const ALL_SITES = [...SITES, "google"];
const SITE_SUB = { google: "відповідь ШІ з пошуком Google · простий чат", designarena: "сайти, слайди, 3D, SVG… кількома моделями" };
const arenaModels = () => (store.state && store.state.llm && store.state.llm.arena_models) || [];

// CodeBuddy is the core engine. Explicit provider selections stay unchanged;
// corrupt/missing engine values must not carry a former provider's options into CLI.
export const DEFAULT_PROVIDER = "workbuddy";
const hasProvider = e => typeof e?.provider === "string" && !!e.provider.trim();
const providerOf = e => hasProvider(e) ? e.provider : DEFAULT_PROVIDER;
const objectOptions = o => !!o && typeof o === "object" && !Array.isArray(o);
export const defaultSelection = () => ({engine:{provider:DEFAULT_PROVIDER},opts:{}});
export function normalizeSelection(value) {
  if (!hasProvider(value?.engine)) return defaultSelection();
  return objectOptions(value.opts) ? value : {...value,opts:{}};
}

// These are future trusted builtin IDs, not synthetic catalog entries.
export const OPTIONAL_UI_IDS=Object.freeze({pet:"hub.pet",rooms:"hub.rooms",arena:"hub.arena",external:"hub.external-sites"});
const legacySnapshot=s=>Array.isArray(s?.modules)&&(s.installMode==="legacy"||s.installMode===undefined);
export function optionalUiEnabled(snapshot,kind) {
  const id=OPTIONAL_UI_IDS[kind];
  if(typeof id!=="string"||!Array.isArray(snapshot?.modules))return false;
  if(snapshot.installMode!=="public"&&!legacySnapshot(snapshot))return false;
  const row=snapshot.modules.find(m=>m.id===id);
  return row ? row.source==="builtin"&&moduleEnabled(snapshot,id) : legacySnapshot(snapshot);
}
export function engineOptionalKind(engine) {
  const p=providerOf(engine);
  return p==="arena"||p==="arena-agent"?"arena":ALL_SITES.includes(p)||p==="designarena"?"external":null;
}
export function providerAllowed(snapshot,engine) {
  const kind=engineOptionalKind(engine);
  return kind?optionalUiEnabled(snapshot,kind):providerOf(engine)===DEFAULT_PROVIDER||legacySnapshot(snapshot);
}
export function visibleSelection(value,snapshot) {
  const normalized=normalizeSelection(value);
  if(snapshot?.installMode==="public"&&normalized.engine.provider==="workbuddy"&&normalized.opts?.model_source==="hub-api"&&!moduleEnabled(snapshot,"hub.mistralember"))return defaultSelection();
  return providerAllowed(snapshot,normalized.engine)?normalized:defaultSelection();
}

export function engineName(e, models, opts) {
  e = e || {};
  const p = providerOf(e);
  if (p === "arena" && e.mode === "battle") return "Battle";
  if (p === "arena" && e.mode === "side-by-side") { const n = (id) => ((models || arenaModels()).find((x) => x.id === id) || {}).name || "?"; return `${n(e.model)} vs ${n(e.model_b)}`; }
  if (p === "arena" && e.model) { const m = (models || arenaModels()).find((x) => x.id === e.model); return m ? m.name : e.model; }
  const base = t((ENGINES[p] || { name: p }).name);
  if (opts && opts.model && ALL_SITES.includes(p)) return opts.model;
  if (opts && opts.mode && p === "designarena") return "DesignArena · " + opts.mode;
  return base;
}
export function engineBrand(e, models) {
  e = e || {};
  const p = providerOf(e);
  if (p === "arena-agent") return { provider: "arena" };
  if (p === "arena" && e.mode !== "direct" && e.mode) return { provider: "arena" };
  if (p === "arena") { const m = (models || arenaModels()).find((x) => x.id === e.model); return { org: m && m.org, name: m ? m.name : e.model }; }
  return { provider: p };
}

// що вміє кожен сайт, поки розширення ще не прочитало сторінку (потім — реальні дані з сайту)
const QWEN_TOP = 3;
const PICKS_RX = /^(auto|thinking|fast|think|швидко|авто|міркування)$/i;

const optCache = {};
export async function loadSiteOptions(pid, force, full) {
  if (!force && optCache[pid] && Date.now() / 1000 - optCache[pid].ts < 300) return optCache[pid];
  let d = {};
  try { d = force ? await POST(`/api/v5/providers/${pid}/options/refresh${full ? "?full=1" : ""}`, {}) : await GET(`/api/v5/providers/${pid}/options`, { quiet: true }); }
  catch (e) { if (force) throw e; }
  const models = (Array.isArray(d.models) ? d.models : []).map((m) => ({ id: m.id || m.name, name: m.name || m.id, desc: m.desc || "" }));
  const togglesRaw = Array.isArray(d.toggles) ? d.toggles : [];
  const picks = [...new Set([...(d.picks || []), ...togglesRaw.filter((x) => PICKS_RX.test(x.label)).map((x) => x.label)])];
  const toggles = togglesRaw.filter((x) => !PICKS_RX.test(x.label));
  const modes = (Array.isArray(d.modes) ? d.modes : []).map((m) => ({ name: m.name || m, desc: m.desc || "" }));
  const out = { models, toggles, picks: picks, pick_current: d.pick_current || "", modes, current: d.current || "", ts: d.ts || 0, limit: d.limit || null, live: !!d.ts,
    catalog: Array.isArray(d.catalog) ? d.catalog : [], current_id: d.current_id || "", model_settings: d.model_settings && typeof d.model_settings === "object" ? d.model_settings : {}, paid: d.paid || 0 };
  optCache[pid] = out;
  return out;
}

// ── сімейства моделей arena.ai ─────────────────────────────────────────────
const FAMILIES = [
  [/^gemini|^gemma|^imagen|^veo|^nano.?banana/i, "Gemini", "google"],
  [/^gpt|^o\d|^chatgpt|^dall|^sora|^codex/i, "GPT", "openai"],
  [/^claude/i, "Claude", "anthropic"],
  [/^grok/i, "Grok", "xai"],
  [/^deepseek/i, "DeepSeek", "deepseek"],
  [/^qwen|^qwq|^wan/i, "Qwen", "alibaba"],
  [/^llama|^meta/i, "Llama", "meta"],
  [/^mistral|^magistral|^codestral|^devstral|^pixtral/i, "Mistral", "mistral"],
  [/^glm|^cogview/i, "GLM", "zhipu"],
  [/^kimi|^moonshot/i, "Kimi", "moonshot"],
  [/^minimax|^hailuo/i, "MiniMax", "minimax"],
  [/^hunyuan/i, "Hunyuan", "tencent"],
  [/^seed|^doubao/i, "Seed", "bytedance"],
  [/^ernie/i, "ERNIE", "baidu"],
  [/^command|^aya/i, "Cohere", "cohere"],
  [/^nova|^amazon/i, "Amazon", "amazon"],
  [/^flux/i, "FLUX", "bfl"],
  [/^ideogram/i, "Ideogram", "ideogram"],
  [/^recraft/i, "Recraft", "recraft"],
  [/^kling/i, "Kling", "kuaishou"],
  [/^sonar|^perplexity|^ppl/i, "Perplexity", "perplexity"],
];
function familyOf(m) {
  const n = String(m.name || "");
  for (const [rx, name, org] of FAMILIES) if (rx.test(n)) return { key: name, org: m.org || org };
  const o = String(m.org || t("інші"));
  return { key: o.charAt(0).toUpperCase() + o.slice(1), org: m.org };
}
const isMax = (m) => m.org === "boss-bandit" || /^max$/i.test(String(m.name || ""));
export const DIRECT_TABS = [
  { id: "chat", out: "text", icon: "message-square-text", label: "Текст" },
  { id: "webdev", out: "web", icon: "code-xml", label: "Код" },
  { id: "image", out: "image", icon: "image", label: "Зображення" },
  { id: "search", out: "search", icon: "globe", label: "Пошук" },
];
const OUTS = { chat: "text", webdev: "web", image: "image", search: "search", video: "video" };
function modelsFor(tab, models) {
  const out = OUTS[tab] || "text";
  return models.filter((m) => (m.outs && m.outs.length ? m.outs.includes(out) : out === "text"));
}

export function DirectPanel({ value, onPick, lockTab, side = true }) {
  const cur = value.engine.provider === "arena" ? value.engine.model : "";
  const [tab, setTab] = useState((value.opts && value.opts.modality) || "chat");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState({});
  const catalog = arenaModels();
  const list = useMemo(() => modelsFor(tab, catalog), [tab, catalog]);
  const tq = q.trim().toLowerCase();
  const max = list.find((m) => isMax(m) && (!tq || String(m.name || "Max").toLowerCase().includes(tq)));
  const rest = list.filter((m) => !isMax(m));
  const fams = useMemo(() => {
    const m = new Map();
    for (const x of rest) {
      if (tq && !String(x.name).toLowerCase().includes(tq) && !String(x.org || "").toLowerCase().includes(tq)) continue;
      const f = familyOf(x);
      if (!m.has(f.key)) m.set(f.key, { ...f, items: [] });
      m.get(f.key).items.push(x);
    }
    const arr = [...m.values()];
    arr.forEach((f) => f.items.sort((a, b) => (a.rank ?? 9999) - (b.rank ?? 9999)));
    return arr.sort((a, b) => Math.min(...a.items.map((x) => x.rank ?? 9999)) - Math.min(...b.items.map((x) => x.rank ?? 9999)));
  }, [tab, tq, list]);
  const pick = (m) => onPick({ engine: { provider: "arena", model: m.id }, opts: { modality: tab } });
  return html`<div class="picker-side">
    ${side ? html`<div class="ps-head"><${BrandIcon} provider="arena" size=${20} /><div class="grow"><b>Direct</b><div class="muted" style="font-size:11.5px">${t("Розмова з однією моделлю arena.ai")}</div></div></div>` : null}
    ${lockTab ? null : html`<div class="dr-tabs">${DIRECT_TABS.map((x) => html`<button type="button" aria-pressed=${tab === x.id} class=${cx(tab === x.id && "on")} onClick=${() => { setTab(x.id); setOpen({}); }}><${Icon} name=${x.icon} size=${13} />${t(x.label)}</button>`)}</div>`}
    <div class="dr-search"><${Icon} name="search" size=${16} /><input aria-label=${t("Знайти модель…")} placeholder=${t("Знайти модель…")} value=${q} onInput=${(e) => { setQ(e.target.value); setOpen({}); }} /></div>
    <div class="ps-body">
      ${max ? html`<button type="button" class=${cx("max-row", cur === max.id && "on")} aria-pressed=${cur === max.id} onClick=${() => pick(max)}>
        <${BrandIcon} provider="arena" size=${24} /><span class="grow"><strong>Max</strong><small>${t("Сам вибирає найкращу модель під запит")}</small></span>
        ${cur === max.id ? html`<${Icon} name="check" size=${15} class="acc" />` : null}</button>` : null}
      ${fams.map((f) => {
        const current = f.items.some((m) => m.id === cur);
        const isOpen = open[f.key] ?? (!!tq || current);
        return html`<div class=${cx("fam", isOpen && "open")} key=${f.key}>
        <button type="button" class="fam-head" aria-expanded=${isOpen} onClick=${() => setOpen({ ...open, [f.key]: !isOpen })}>
          <${BrandIcon} org=${f.org} name=${f.items[0].name} size=${21} /><span>${f.key}</span><span class="fam-count">${f.items.length}</span>
          ${current ? html`<span class="dot accent"></span>` : null}<${Icon} name="chevron-right" size=${15} class="chev" /></button>
        <div class="fam-body"><div>${isOpen && f.items.map((m) => html`<button type="button" class=${cx("fam-model", m.id === cur && "on")} aria-pressed=${m.id === cur} key=${m.id} onClick=${() => pick(m)}>
          <span class="ellipsis">${m.name}</span>${m.vision ? html`<${Icon} name="eye" size=${14} class="muted" />` : null}${m.rank ? html`<span class="rank">#${m.rank}</span>` : null}
          ${m.id === cur ? html`<${Icon} name="check" size=${15} class="acc" />` : null}</button>`)}</div></div></div>`; })}
      ${!fams.length && !max ? html`<div role="status" class="muted" style="padding:20px;text-align:center;font-size:12.5px">${list.length ? t("Нічого не знайдено") : t("Список моделей зʼявиться, щойно розширення відкриє arena.ai")}</div>` : null}
    </div></div>`;
}

function modeIcon(n) {
  return /agent/i.test(n) ? "bot" : /image|зображ/i.test(n) ? "image-plus" : /video|відео/i.test(n) ? "clapperboard" : /research|дослід/i.test(n) ? "telescope" : /search|пошук/i.test(n) ? "globe" : /dev|code|код/i.test(n) ? "code-xml" : "sparkles";
}

// 5.5: спершу — сайт (arena.ai, DeepSeek, Qwen, Z.ai, AI Studio); для сайтів праворуч — їхні функції
function Picker({ value, onChange, close, crew }) {
  const {snapshot}=useModules();
  const arenaEnabled=optionalUiEnabled(snapshot,"arena"),externalEnabled=optionalUiEnabled(snapshot,"external");
  value = normalizeSelection(value);
  const p = value.engine.provider;
  const isArena = p === "arena-agent" || p === "arena";
  const llm = (store.state && store.state.llm) || {};
  const prov = (id) => (llm.providers || []).find((x) => x.id === id) || {};
  const item = (id, label, sub, brand, on, onClick, arrow) => html`<button type="button" aria-pressed=${!!on} class=${cx("pk-item", on && "on")} key=${id} onClick=${onClick}>
    <${BrandIcon} ...${brand} size=${24} /><span class="pk-t"><span class="pk-name">${label}</span><span class="pk-sub">${sub}</span></span>
    ${arrow ? html`<${Icon} name="chevron-right" size=${15} class="pk-arrow" />` : on ? html`<${Icon} name="check" size=${15} class="pk-check" />` : null}</button>`;
  // 6.0: спершу агентні ШІ (працюють з вашими папками), нижче — звичайні чати
  const AGENTIC = ["qwen", "zai"];
  const PLAIN = ALL_SITES.filter((x) => !AGENTIC.includes(x));
  const site = (id) => item(id, t(ENGINES[id].name), crew ? t("GLM в агентному режимі") : SITE_SUB[id] ? t(SITE_SUB[id]) : prov(id).logged || prov(id).guest ? t("ви увійшли · {s}", { s: ENGINES[id].hint }) : t("увійдіть на {s}", { s: ENGINES[id].hint }),
    { provider: id }, p === id, () => { if (p !== id) onChange({ engine: { provider: id }, opts: AGENTIC.includes(id) ? { agent: true } : {} }); close(); }, false);
  return html`<div class="picker-main">

      ${crew ? null : item(DEFAULT_PROVIDER, "CodeBuddy CLI", gL("Офіційний CLI · моделі, файли, інструменти","Official CLI · models, files, tools"), { provider: DEFAULT_PROVIDER }, p === DEFAULT_PROVIDER,
        () => { if (p !== DEFAULT_PROVIDER) onChange(defaultSelection()); close(); wbSelectLogin(); })}
      ${arenaEnabled&&item("arena", "arena.ai", crew ? t("Arena-агенти керують вашим ПК") : t("Battle · Agent · Side by Side · Direct"), { provider: "arena" }, isArena,
        () => { if (!isArena) onChange({ engine: { provider: "arena-agent" }, opts: {} }); close(); })}
      ${externalEnabled&&(crew ? ["zai"] : AGENTIC).map(site)}
      ${crew||!externalEnabled ? null : html`<div class="pk-sep"></div><div class="pk-head"><${Icon} name="message-circle" size=${13} />${t("Звичайні ШІ")}<span class="pk-head-sub">${t("просто чат")}</span></div>
      ${PLAIN.map(site)}`}
    </div>`;
}

// вибір моделі arena.ai для додаткових чатів (Battle · Side by Side · Direct): Max зверху, родини згорнуті
function OptionalArenaModelPicker({modality,value,onPick,close}) {
  const {snapshot}=useModules();
  if(!optionalUiEnabled(snapshot,"arena"))return html`<div class="muted pad" role="status">${gL("Модуль недоступний","Module unavailable")}</div>`;
  return html`<${DirectPanel} side=${false} lockTab value=${{engine:{provider:"arena",model:value},opts:{modality}}}
    onPick=${v=>{onPick(v.engine.model);close()}}/>`;
}
export function openArenaModelPicker(e, modality, value, onPick) {
  openPop(e, ({ close }) => html`<${OptionalArenaModelPicker} ...${{modality,value,onPick,close}}/>`, { align: "right" });
}

export function openPicker(e, value, onChange, opts = {}) {
  let cur = normalizeSelection(value);
  openPop(e, ({ close, refresh }) => html`<${Picker} value=${cur} crew=${opts.crew} close=${close} onChange=${(v) => { cur = v; onChange(v); refresh(); }} />`, { align: opts.align || "right", above: opts.above });
}

// кнопка-«пігулка» сайту (праворуч) + ланцюжок виборів arena.ai ліворуч від неї:
// [модель B] [модель A] [модальність] [режим] [arena.ai]
const SvgIc = ({ svg, size = 16 }) => html`<span class="svg-ic" style=${{ width: size + "px", height: size + "px" }} dangerouslySetInnerHTML=${{ __html: svg }}></span>`;
export function ModelPill({ value, onChange, crew, disabled, above }) {
  const {snapshot}=useModules();
  const models = arenaModels();
  value = normalizeSelection(value);
  const e = value.engine;
  const o = value.opts;
  const p = providerOf(e);
  const isArena = p === "arena-agent" || p === "arena";
  const extra = (o.mode ? 1 : 0) + Object.values(o.toggles || {}).filter(Boolean).length;
  return html`<button class="model-pill" disabled=${disabled} onClick=${(ev) => !disabled && openPicker(ev, value, onChange, { crew, above })}>
    ${!providerAllowed(snapshot,e)?html`<${Icon} name="lock" size=${15}/><span>${gL("Модуль недоступний","Module unavailable")}</span>`:isArena ? html`<${SvgIc} svg=${ARENA_LOGO} size=${17} /><span>arena.ai</span>` : html`<${BrandIcon} ...${engineBrand(e, models)} size=${17} /><span>${(ENGINES[p] || {}).name || p}</span>`}
    ${disabled ? null : html`<${Icon} name="chevron-down" size=${14} class="chev" />`}</button>`;
}
function modeOf(e) { return providerOf(e) === "arena-agent" ? "agent" : e.mode || "direct"; }
function menuPop(ev, render, above) { openPop(ev, render, { align: "right", above }); }
// 5.7: меню в стилі «Agent» arena — для всіх списків вибору сайтів
function amMenu(ev, items, above) {
  openPop(ev, ({ close }) => html`<div class="arena-menu">${items.map((x, i) => x.head !== undefined
    ? html`<div class="am-head" key=${"h" + i}>${x.head}</div>`
    : html`<button key=${x.key || x.title} aria-pressed=${!!x.on} class=${cx("am-item", x.on && "on")} disabled=${x.disabled} onClick=${() => { if (!x.keep) close(); x.onClick && x.onClick(); }}>
      ${x.node || html`<${Icon} name=${x.icon || "sparkles"} size=${18} />`}<span class="grow"><b>${x.title}</b>${x.sub ? html`<span>${x.sub}</span>` : null}</span>
      ${x.right || (x.on ? html`<${Icon} name="check" size=${15} class="acc" />` : null)}</button>`)}</div>`, { align: "right", above });
}
const toggleIcon = (l) => /map|карт/i.test(l) ? "map-pin" : /think|reason|deep|мисл/i.test(l) ? "brain" : /search|web|google|пошук/i.test(l) ? "globe" : /url|link/i.test(l) ? "link"
  : /code|код/i.test(l) ? "terminal" : /function|функц/i.test(l) ? "square-function" : /struct|json/i.test(l) ? "braces" : "sparkles";

// DesignArena: категорії сайту (назви — як на сайті, показуємо українською)
const DA = [
  [/^сайт|website/i, "Сайт", "globe", "лендінг чи багатосторінковий сайт"], [/слайд|slides/i, "Слайди", "presentation", "презентація"],
  [/таблиц|spreadsheet/i, "Таблиця", "sheet", "електронна таблиця"], [/^pdf/i, "PDF", "file-text", "документ PDF"],
  [/изображ|image/i, "Зображення", "image", "картинка від кількох моделей"], [/игр|game/i, "Гра", "gamepad-2", "браузерна гра"],
  [/3d/i, "3D-дизайн", "box", "тривимірна сцена"], [/вектор|svg/i, "SVG-графіка", "pen-tool", "масштабована векторна графіка"],
  [/визуал|data/i, "Візуалізація даних", "chart-bar", "графіки й дашборди"], [/ui|компонент/i, "UI-компонент", "component", "окремий елемент інтерфейсу"],
  [/мобил|mobile/i, "Мобільний застосунок", "smartphone", "екрани застосунку"], [/речь|speech|tts/i, "Текст у мовлення", "audio-lines", "озвучення тексту"],
  [/код-арт|code art/i, "Код-арт", "brush", "генеративне мистецтво кодом"], [/код в видео|code to video/i, "Код у відео", "clapperboard", "анімація з коду"],
  [/^видео|^video/i, "Відео", "video", "коротке відео"], [/ascii/i, "ASCII-арт", "type", "малюнок символами"],
];
const daInfo = (n) => { const x = DA.find(([rx]) => rx.test(String(n || ""))); return x ? { label: x[1], icon: x[2], sub: x[3] } : { label: n, icon: "palette", sub: "" }; };
const DA_SPEED = { "Быстро": ["Швидко", "zap", "швидші моделі, результат за кілька хвилин"], "Про": ["Про", "rocket", "найсильніші моделі, довше"] };

// AI Studio: назви налаштувань правої панелі — українською
const STUDIO_UA = { "Thinking Level": "Рівень мислення", "Thinking level": "Рівень мислення", "Structured outputs": "Структурований вивід", "Code execution": "Виконання коду",
  "Function calling": "Виклик функцій", "Grounding with Google Search": "Пошук Google", "Grounding with Google Maps": "Google Карти", "URL context": "Контекст з посилань",
  "Media resolution": "Роздільність медіа", "Maximum output tokens": "Макс. довжина відповіді", "Temperature": "Температура", "Top P": "Top P", "Thinking budget": "Бюджет мислення",
  "Set thinking budget": "Обмежити мислення", "Output length": "Довжина відповіді", "Aspect ratio": "Співвідношення сторін", "Resolution": "Роздільність" };
const STUDIO_CAT_UA = { Gemini: "Gemini", Live: "Live", Images: "Зображення", Video: "Відео", Audio: "Аудіо", Music: "Музика", Agents: "Агенти", Gemma: "Gemma" };
const stL = (l) => t(STUDIO_UA[l] || l);

function StudioModels({ o, cur, onPick }) {
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("");
  const base = (o.catalog || []).length ? o.catalog.filter((m) => m.chat !== false) : (o.models || []).map((m) => ({ id: m.id, name: m.name, desc: m.desc, cats: [] }));
  const cats = [...new Set(base.flatMap((m) => m.cats || []))];
  const tq = q.trim().toLowerCase();
  const shown = base.filter((m) => (!cat || (m.cats || []).includes(cat)) && (!tq || (m.name + " " + m.id).toLowerCase().includes(tq)));
  const groups = [];
  if (cat || tq || !cats.length) groups.push(["", shown]);
  else {
    const feat = shown.filter((m) => m.featured);
    if (feat.length) groups.push([t("Рекомендовані"), feat]);
    for (const c of cats) { const it = shown.filter((m) => !m.featured && (m.cats || [])[0] === c); if (it.length) groups.push([t(STUDIO_CAT_UA[c] || c), it]); }
    const other = shown.filter((m) => !m.featured && !(m.cats || []).length);
    if (other.length) groups.push([t("Інші"), other]);
  }
  return html`<div class="studio-pop">
    <div class="ps-head"><${BrandIcon} provider="aistudio" size=${20} /><div class="grow"><b>Google AI Studio</b><div class="muted" style="font-size:11.5px">${t("безплатні моделі за категоріями")}</div></div></div>
    <div class="dr-search"><${Icon} name="search" size=${16} /><input aria-label=${t("Знайти модель…")} placeholder=${t("Знайти модель…")} value=${q} onInput=${(e) => setQ(e.target.value)} /></div>
    ${cats.length ? html`<div class="st-cats">${["", ...cats].map((c) => html`<button type="button" aria-pressed=${cat === c} class=${cx("ps-chip", cat === c && "on")} onClick=${() => setCat(c)}>${c ? t(STUDIO_CAT_UA[c] || c) : t("Усі")}</button>`)}</div>` : null}
    <div class="st-list">${groups.map(([title, items]) => html`${title ? html`<div class="am-head">${title}<span>${items.length}</span></div>` : null}
      ${items.map((m) => html`<button key=${m.id} aria-pressed=${cur === m.id} class=${cx("am-item", cur === m.id && "on")} onClick=${() => onPick(m)}>
        <${BrandIcon} provider="aistudio" size=${18} /><span class="grow"><b>${m.name}${m.isNew ? html`<i class="st-new">${t("Нове")}</i>` : null}</b><span>${m.desc || m.id}</span></span>
        ${cur === m.id ? html`<${Icon} name="check" size=${15} class="acc" />` : null}</button>`)}`)}
      ${!shown.length ? html`<div class="muted" style="padding:18px;text-align:center;font-size:12.5px">${base.length ? t("Нічого не знайдено") : t("Натисніть «Оновити з сайту» — розширення прочитає список моделей AI Studio")}</div>` : null}</div>
    <div class="ps-foot"><span class="grow">${t("{n} безплатних", { n: base.length })}${o.paid ? " · " + t("платні ({n}) приховано", { n: o.paid }) : ""}</span></div>
  </div>`;
}

function StudioSettings({ o, opts, set, modelId, scan, busy }) {
  const list = (o.model_settings || {})[modelId] || (o.model_settings || {}).current || [];
  const vals = opts.settings || {};
  const setV = (label, v) => set({ settings: { ...vals, [label]: v } });
  const changed = Object.keys(vals).length;
  return html`<div class="studio-pop set">
    <div class="ps-head"><${Icon} name="sliders-horizontal" size=${18} /><div class="grow"><b>${t("Налаштування моделі")}</b><div class="muted ellipsis" style="font-size:11.5px">${opts.model || o.current || modelId || "AI Studio"}</div></div>
      ${changed ? html`<button class="btn ghost sm" onClick=${() => set({ settings: {} })}><${Icon} name="rotate-ccw" size=${13} />${t("Як на сайті")}</button>` : null}</div>
    <div class="st-list">
      ${list.map((x) => {
        const v = vals[x.label] ?? x.value;
        if (x.type === "select") return html`<div class="st-row" key=${x.label}><div class="st-l"><${Icon} name=${/think/i.test(x.label) ? "brain" : "image"} size=${15} />${stL(x.label)}</div>
          <div class="ps-chips" role="group" aria-label=${stL(x.label)}>${(x.options || []).map((op) => html`<button type="button" disabled=${!!x.disabled} aria-pressed=${v === op} class=${cx("ps-chip", v === op && "on")} onClick=${() => setV(x.label, op)}>${op}</button>`)}</div></div>`;
        if (x.type === "toggle") return html`<button type="button" role="switch" aria-checked=${!!v} disabled=${!!x.disabled} class=${cx("am-item st-sw", x.disabled && "off")} key=${x.label} onClick=${() => !x.disabled && setV(x.label, !v)}>
          <${Icon} name=${toggleIcon(x.label)} size=${18} /><span class="grow"><b>${stL(x.label)}</b>${stL(x.label) !== x.label ? html`<span>${x.label}</span>` : null}</span>
          <span aria-hidden="true" class=${cx("switch sm", v && "on")}></span></button>`;
        if (x.type === "number") return html`<div class="st-row num" key=${x.label}><div class="st-l"><${Icon} name="hash" size=${15} />${stL(x.label)}</div>
          <input class="st-num" aria-label=${stL(x.label)} disabled=${!!x.disabled} type="number" min=${x.min} max=${x.max} step=${x.step || 1} value=${v} onChange=${(e) => setV(x.label, e.target.value)} /></div>`;
        return null;
      })}
      ${!list.length ? html`<div class="muted" style="padding:16px;text-align:center;font-size:12.5px">${t("Налаштування цієї моделі ще не прочитані. Натисніть «Перевірити всі моделі».")}</div>` : null}
    </div>
    <div class="ps-foot"><span class="grow">${o.live ? t("з сайту · {a}", { a: ago(o.ts) }) : t("ще не синхронізовано")}</span>
      <button class="btn ghost sm" disabled=${busy} onClick=${scan}><${Icon} name="scan-search" size=${13} class=${busy ? "spin" : ""} />${busy ? t("Перевіряю… (до 4 хв)") : t("Перевірити всі моделі")}</button></div>
  </div>`;
}

function SiteSettings({ o, opts, set, refresh, busy, pid }) {
  const activePick = opts.picks?.[0] || o.pick_current || o.picks[0];
  return html`<div class="studio-pop set">
    <div class="ps-head"><${BrandIcon} provider=${pid} size=${20} /><div class="grow"><b>${t(ENGINES[pid].name)}</b><div class="muted" style="font-size:11.5px">${t("функції сайту")}</div></div></div>
    <div class="st-list">
      ${o.picks.length ? html`<div class="st-row"><div class="st-l"><${Icon} name="brain" size=${15} />${t("Мислення")}</div><div class="ps-chips" role="group" aria-label=${t("Мислення")}>${o.picks.map((p) => html`<button type="button" aria-pressed=${activePick === p} class=${cx("ps-chip", activePick === p && "on")} onClick=${() => set({ picks: [p] })}>
        <${Icon} name=${/fast/i.test(p) ? "zap" : /think/i.test(p) ? "brain" : "sparkles"} size=${13} />${p}</button>`)}</div></div>` : null}
      ${o.toggles.map((x) => { const on = (opts.toggles || {})[x.label] ?? !!x.on; return html`<button type="button" role="switch" aria-checked=${on} disabled=${!!x.disabled} class="am-item st-sw" key=${x.label} onClick=${() => set({ toggles: { ...(opts.toggles || {}), [x.label]: !on } })}>
        <${Icon} name=${toggleIcon(x.label)} size=${18} /><span class="grow"><b>${x.label}</b></span><span aria-hidden="true" class=${cx("switch sm", on && "on")}></span></button>`; })}
      ${o.modes.length ? html`<div class="am-head">${t("Режим")}</div>
        <button aria-pressed=${!opts.mode} class=${cx("am-item", !opts.mode && "on")} onClick=${() => set({ mode: "" })}><${Icon} name="message-circle" size=${18} /><span class="grow"><b>${t("Звичайний чат")}</b></span>${!opts.mode ? html`<${Icon} name="check" size=${15} class="acc" />` : null}</button>
        ${o.modes.map((m) => html`<button aria-pressed=${opts.mode === m.name} key=${m.name} class=${cx("am-item", opts.mode === m.name && "on")} onClick=${() => set({ mode: m.name })}><${Icon} name=${modeIcon(m.name)} size=${18} />
          <span class="grow"><b>${m.name}</b>${m.desc ? html`<span>${m.desc}</span>` : null}</span>${opts.mode === m.name ? html`<${Icon} name="check" size=${15} class="acc" />` : null}</button>`)}` : null}
      ${!o.picks.length && !o.toggles.length && !o.modes.length ? html`<div class="muted" style="padding:16px;text-align:center;font-size:12.5px">${t("Розширення ще не читало цей сайт — натисніть «Оновити з сайту».")}</div>` : null}
    </div>
    <div class="ps-foot"><span class="grow">${o.live ? t("з сайту · {a}", { a: ago(o.ts) }) : t("ще не синхронізовано")}${o.limit ? " · " + t("до {n} символів", { n: Number(o.limit).toLocaleString() }) : ""}</span>
      <button class="btn ghost sm" disabled=${busy} onClick=${refresh}><${Icon} name="refresh-cw" size=${13} class=${busy ? "spin" : ""} />${t("Оновити з сайту")}</button></div>
  </div>`;
}

function SiteControls({ value, onChange, disabled, above }) {
  const pid = value.engine.provider, opts = value.opts || {};
  const [o, setO] = useState(optCache[pid] || null);
  const [busy, setBusy] = useState(false);
  const [, bump] = useState(0);
  const refresh = async (full) => {
    setBusy(true);
    try { const x = await loadSiteOptions(pid, true, full); setO(x); bump((n) => n + 1); toast(full ? t("Усі безплатні моделі перевірено") : t("Функції сайту оновлено"), "ok"); }
    catch (e) { /* помилку показує API */ } finally { setBusy(false); }
  };
  useEffect(() => {
    if (pid === "google") return;
    let on = true;
    setO(optCache[pid] || null);
    loadSiteOptions(pid).then(async (x) => {
      if (!on) return; setO(x);
      if ((!x.ts || Date.now() / 1000 - x.ts > 1800) && store.state?.extension?.connected) {
        setBusy(true); try { const f = await loadSiteOptions(pid, true); if (on) setO(f); } catch (e) { /* API */ } finally { if (on) setBusy(false); }
      }
    });
    return () => { on = false; };
  }, [pid]);
  if (pid === "google") return null;
  const set = (patch) => onChange({ engine: value.engine, opts: { ...opts, ...patch } });
  const spin = html`<span class="model-pill static"><span class="ring-loader" style="width:13px;height:13px"></span></span>`;
  if (!o) return spin;
  const chev = disabled ? null : html`<${Icon} name="chevron-down" size=${13} class="chev" />`;
  const pop = (ev, render) => !disabled && openPop(ev, render, { align: "right", above });

  if (pid === "designarena") {
    const cats = o.modes.length ? o.modes : [];
    const cur = opts.mode || (cats[0] && cats[0].name) || "";
    const ci = daInfo(cur);
    const sp = (opts.picks || [])[0] || "Быстро";
    return html`${!cats.length ? html`<button class="model-pill" disabled=${disabled || busy} onClick=${() => refresh()}><${Icon} name="refresh-cw" size=${13} class=${busy ? "spin" : ""} /><span>${t("Прочитати сайт")}</span></button>` : html`
      <button class="model-pill" disabled=${disabled} onClick=${(ev) => !disabled && amMenu(ev, [...cats.map((c) => { const i = daInfo(c.name); return { key: c.name, icon: i.icon, title: t(i.label), sub: t(i.sub), on: c.name === cur, onClick: () => set({ mode: c.name }) }; }),
        { head: "" }, { key: "_r", icon: "refresh-cw", title: t("Оновити з сайту"), sub: o.live ? t("з сайту · {a}", { a: ago(o.ts) }) : "", onClick: () => refresh() }], above)}>
        <${Icon} name=${ci.icon} size=${15} /><span>${t(ci.label)}</span>${chev}</button>
      <button class="model-pill" disabled=${disabled} onClick=${(ev) => !disabled && amMenu(ev, Object.entries(DA_SPEED).map(([k, [l, ic, sub]]) => ({ key: k, icon: ic, title: t(l), sub: t(sub), on: sp === k, onClick: () => set({ picks: [k] }) })), above)}>
        <${Icon} name=${(DA_SPEED[sp] || DA_SPEED["Быстро"])[1]} size=${14} /><span>${t((DA_SPEED[sp] || [sp])[0])}</span>${chev}</button>`}`;
  }

  if (pid === "aistudio") {
    const curId = opts.model_id || o.current_id || ((o.catalog || []).find((m) => m.name === o.current) || {}).id || "";
    const curName = opts.model || o.current || t("Модель");
    const n = Object.keys(opts.settings || {}).length;
    return html`<button class=${cx("model-pill", n && "on")} disabled=${disabled} aria-label=${t("Налаштування моделі")} onClick=${(ev) => { let live = { ...opts }; pop(ev, ({ close, refresh: rr }) => html`<${StudioSettings} o=${optCache[pid] || o} opts=${live} modelId=${curId} busy=${busy}
        set=${(p) => { live = { ...live, ...p }; onChange({ engine: value.engine, opts: live }); rr && rr(); }} scan=${() => { close(); refresh(true); }} />`); }}><${Icon} name=${busy ? "loader-circle" : "sliders-horizontal"} size=${14} class=${busy ? "spin" : ""} />${n ? html`<span class="pill-count">${n}</span>` : null}</button>
      <button class="model-pill" disabled=${disabled} onClick=${(ev) => pop(ev, ({ close }) => html`<${StudioModels} o=${optCache[pid] || o} cur=${curId}
        onPick=${(m) => { set({ model: m.name, model_id: m.id, settings: {} }); close(); }} />`)}><span class="ellipsis" style="max-width:170px">${curName}</span>${chev}</button>`;
  }

  // DeepSeek / Qwen / Z.ai: до двох перемикачів — прямо в рядку (як на сайті), решта — у «Налаштуваннях»
  const inline = o.toggles.length <= 2 && !o.modes.length && !o.picks.length;
  const nOn = Object.values(opts.toggles || {}).filter(Boolean).length + (opts.mode ? 1 : 0);
  const curModel = opts.model || o.current || "";
  return html`
    ${inline ? o.toggles.map((x) => { const on = (opts.toggles || {})[x.label] ?? !!x.on; return html`<button key=${x.label} class=${cx("model-pill site-toggle", on && "on")} disabled=${disabled} aria-pressed=${on}
        onClick=${() => set({ toggles: { ...(opts.toggles || {}), [x.label]: !on } })}><${Icon} name=${toggleIcon(x.label)} size=${14} /><span>${x.label}</span></button>`; })
      : html`<button aria-label=${t("Налаштування моделі")} class=${cx("model-pill", nOn && "on")} disabled=${disabled} onClick=${(ev) => { let live = { ...opts }; pop(ev, ({ close, refresh: rr }) => html`<${SiteSettings} pid=${pid} o=${optCache[pid] || o} opts=${live} busy=${busy}
        set=${(p) => { live = { ...live, ...p }; onChange({ engine: value.engine, opts: live }); rr && rr(); }} refresh=${() => { close(); refresh(); }} />`); }}><${Icon} name=${busy ? "loader-circle" : opts.mode ? modeIcon(opts.mode) : "sliders-horizontal"} size=${14} class=${busy ? "spin" : ""} />
        ${opts.mode ? html`<span class="ellipsis" style="max-width:110px">${opts.mode}</span>` : nOn ? html`<span class="pill-count">${nOn}</span>` : null}</button>`}
    ${o.models.length ? html`<button class="model-pill" disabled=${disabled} onClick=${(ev) => !disabled && amMenu(ev, [...o.models.map((m) => ({ key: m.id, node: html`<${BrandIcon} provider=${pid} size=${18} />`, title: m.name, sub: m.desc, on: curModel === m.name, onClick: () => set({ model: m.name, model_id: m.id }) })),
        { head: "" }, { key: "_r", icon: "refresh-cw", title: t("Оновити з сайту"), sub: o.live ? t("з сайту · {a}", { a: ago(o.ts) }) : t("ще не синхронізовано"), onClick: () => refresh() }], above)}>
      <span class="ellipsis" style="max-width:150px">${curModel || t("Модель")}</span>${chev}</button>` : null}`;
}
// ── WorkBuddy: вибір моделі (локальний шлюз Hub) + хмарні моделі WorkBuddy ──
const wbCache = { data: null, ts: 0 };

function wbModelBrand(m) {
  const n = String(m.name || m.id || "");
  if (/^hy\d|^hy-|hunyuan/i.test(n)) return { org: "tencent", name: n };
  if (m.id === "quick-answer" || m.id === "auto" || m.id === "max-model") return { provider: "workbuddy" };
  if (/^kling/i.test(n)) return { org: "kling", name: n };
  return { name: n };
}
// Public composer picker: model selection only; detailed CLI tools stay in WorkBuddy/account.
// Automatic refresh is owner-opened, metadata-only, single-flight and rate bounded.
// Backend retains its existing 5-minute successful / 45-second empty-catalog cache.
let lastPickerCatalogAttempt=-Infinity, lastPickerCatalogFailure=-Infinity;
const PICKER_CATALOG_RETRY_MS=45000;
function NativeCloudChoices({initial,cur,pick,close,onFresh,onCheck,onInstall,onLogin,publicHost=false}) {
  const [d,sd]=useState(initial), [busy,sb]=useState(false), [failed,sf]=useState(()=>performance.now()-lastPickerCatalogFailure<PICKER_CATALOG_RETRY_MS);
  const alive=useRef(true), inflight=useRef(false);
  const remember=r=>{if(alive.current){onFresh(r);sd(r);}};
  const opened=async()=>{
    if(inflight.current)return;
    inflight.current=true;
    if(performance.now()-lastPickerCatalogFailure>=PICKER_CATALOG_RETRY_MS)sf(false);
    try{
      let fresh=wbCache.data||initial;
      // A long-open Home can hold an old snapshot. Passive GET observes the
      // official CLI status/cache, never asks for a login or model generation.
      if(!wbCache.data || Date.now()-wbCache.ts>=15000 || Date.now()<wbCache.ts){
        fresh=await GET("/api/wb/models",{quiet:true,timeout:8000});
        remember(fresh);
      }
      if(!alive.current)return;
      const c=fresh.cli||{}, now=performance.now();
      if(c.logged_in===true && c.catalog?.needs_refresh===true && now-lastPickerCatalogAttempt>=PICKER_CATALOG_RETRY_MS){
        lastPickerCatalogAttempt=now;sb(true);
        const r=await refreshNativeCatalog();lastPickerCatalogFailure=-Infinity;if(alive.current)sf(false);remember(r);
      }
    }catch{lastPickerCatalogFailure=performance.now();if(alive.current)sf(true);}
    finally{inflight.current=false;if(alive.current)sb(false);}
  };
  const explicit=async(fn)=>{
    if(inflight.current)return;
    inflight.current=true;sb(true);sf(false);
    try{const r=await fn();if(r)remember(r);}
    catch{if(alive.current)sf(true);}
    finally{inflight.current=false;if(alive.current)sb(false);}
  };
  useEffect(()=>{
    alive.current=true;opened();
    return ()=>{alive.current=false};
  },[]);
  const c=d.cli||{},models=(d.cloud||[]).filter(m=>!m.custom);
  const signed=c.logged_in===true;
  const install=c.found===false || (c.found===true&&!c.tui);
  const catalogUnavailable=failed || c.catalog?.state==="unavailable";
  const message=failed ? gL("Не вдалося оновити список.","Could not refresh models.") :
    c.catalog?.state==="unavailable" ? gL("Оновлення списку CLI недоступне.","CLI catalogue refresh unavailable.") :
    signed&&!models.length&&!busy ? gL("CLI ще не повідомив про доступні моделі.","CLI has not reported available models.") : "";
  return html`<div class="wb-cloud-options" aria-busy=${busy?"true":undefined}>
    ${models.map(m=>html`<button key=${m.id} type="button" data-cli-model=${m.id} disabled=${!m.usable} aria-pressed=${cur===m.id} class=${cx("am-item",cur===m.id&&"on")} title=${m.id}
      onClick=${()=>{if(!m.usable)return;pick(m.id,"cli",c.logged_in===true);close()}}>
      <${BrandIcon} ...${wbModelBrand(m)} size=${18}/>
      <span class="grow"><b>${m.name}</b><span>${modelCatalogStatus(m,c)}</span></span>
      ${m.usable ? null : html`<${Icon} name="lock" size=${14}/>`}
      ${m.free?html`<span class="badge ok">${t("безкоштовно")}</span>`:m.credits?html`<span class="badge">${m.credits}</span>`:null}</button>`)}
    ${busy&&!models.length?html`<div class="am-head" role="status"><span class="row" style="gap:6px"><${Icon} name="loader-circle" class="spin" size=${13}/>${gL("Перевіряємо список моделей…","Checking model list…")}</span></div>`:null}
    ${message?html`<div class="am-head" role=${catalogUnavailable?"alert":"status"}>${message}</div>`:null}
    ${!signed&&html`<div class="am-head" data-cli-essential style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
      ${install&&publicHost?html`<a class="btn sm" href="https://www.codebuddy.ai/docs/cli/installation"><${Icon} name="book-open" size=${13}/>${gL("Як встановити CLI","How to install CLI")}</a>`:install?html`<button type="button" class="btn sm" disabled=${busy} onClick=${e=>{e.stopPropagation();explicit(onInstall)}}><${Icon} name="download" size=${13}/>${gL("Встановити CodeBuddy CLI","Install CodeBuddy CLI")}</button>`:
        c.found&&c.logged_in===false?html`<button type="button" class="btn sm accent" disabled=${busy} onClick=${e=>{e.stopPropagation();onLogin()}}><${Icon} name="key-round" size=${13}/>${gL("Увійти в CodeBuddy CLI","Sign in to CodeBuddy CLI")}</button>`:
        null}

    </div>`}
  </div>`;
}
function WorkbuddyControls({ value, onChange, disabled, above }) {
  const {snapshot}=useModules();
  const gatewayEnabled=legacySnapshot(snapshot)||moduleEnabled(snapshot,"hub.mistralember");
  const opts = value.opts || {};
  const [data, setData] = useState(wbCache.data);
  useEffect(() => {
    let on = true;
    if (wbCache.data && Date.now() - wbCache.ts < 15000) { setData(wbCache.data); return; }
    GET("/api/wb/models", { quiet: true }).then((d) => { wbCache.data = d; wbCache.ts = Date.now(); if (on) setData(d); }).catch(() => {});
    return () => { on = false; };
  }, []);
  const local = gatewayEnabled?((data && data.local) || []):[];
  const cloud = ((data && data.cloud) || []).filter((m) => !m.custom);
  const gw = (data && data.gateway) || {};
  const cli = (data && data.cli) || {};
  const cur = opts.model || "";
  const reload = async (probe) => {
    try { if (probe) await POST("/api/wb/cli/check", {}); const d = await GET("/api/wb/models", { quiet: true }); wbCache.data = d; wbCache.ts = Date.now(); setData(d); return d; } catch (err) { if(probe)throw err; }
  };
  // WorkBuddy selection checks are initiated in the actual menu click handlers only.
  // Reloading, restoring a saved provider, and background GETs never trigger sign-in.
  useEffect(()=>{
    const update=()=>reload(false);
    const peers=e=>{if(e.key==="hub:cli-descriptors-updated")update()};window.addEventListener("hub-wb-auth-changed",update);window.addEventListener("storage",peers);
    return()=>{window.removeEventListener("hub-wb-auth-changed",update);window.removeEventListener("storage",peers)};
  },[]);
  const curModel = local.find(m => m.selection_id === cur) ||
    (opts.model_source === "cli" || !local.some(m=>m.id===cur) ? cloud.find(m=>m.id===cur) : null);
  const pick = (id, source="cli", verified=cli.logged_in===true) => {
    onChange({engine:value.engine,opts:{...opts,model:id,model_source:source}});
    if(source==="cli" && !verified)wbSelectLogin();
  };
  const checkRef = useRef(false);
  const checkGateway = async (close) => {
    if(checkRef.current)return;
    checkRef.current=true; close();
    toast(gL("Перевіряю список моделей вашого API…","Checking your API model list…"));
    try {
      const r=await POST("/api/wb/gateway/check", {});
      await reload(false);
      toast(gatewayHint(r), r.verified ? "ok" : "warn");
      window.dispatchEvent(new Event("hub-wb-auth-changed"));
    } catch {toast(gL("Не вдалося перевірити каталог API.","Could not check the API catalogue."),"warn");}
    finally {checkRef.current=false;}
  };
  const showMenu = (ev,fresh=data) => {const guard=scopedMenuGuard(ev.currentTarget);return openPop(ev, ({ close }) => html`<div class="arena-menu" style="min-width:350px;max-height:460px;overflow:auto">
    ${gatewayEnabled&&html`<div class="am-head">${gL("Власні API-моделі · MistralEmber","Your API models · MistralEmber")}</div>
    <div class="am-head" style="font-weight:500;line-height:1.5;color:var(--text-2)">${gatewayHint(gw)}</div>
    <div class="am-head" style="padding-top:0">
      ${gw.configured ? html`<button type="button" class="btn sm" data-wb-api-check title=${gL("Тільки список моделей. Запит моделі не надсилається.","Model list only. No prompt is sent.")} onClick=${()=>checkGateway(close)}><${Icon} name="refresh-cw" size=${13}/>${gL("Перевірити API-моделі","Check API models")}</button>` : html`<button type="button" class="btn sm" onClick=${()=>{close();location.hash="#/mistralember";}}>MistralEmber</button>`}
    </div>
    ${local.map((m) => html`<button key=${m.id} type="button" data-wb-api-model=${m.id} disabled=${!m.usable} aria-pressed=${cur === m.selection_id} class=${cx("am-item", cur === m.selection_id && "on")}
        onClick=${() => { if (!m.usable) return; pick(m.selection_id,"hub-api"); close(); }}>
      <${BrandIcon} ...${wbModelBrand(m)} size=${18} />
      <span class="grow"><b>${m.name}</b><span>${gatewayRowHint(m,gw,cli)}</span></span>
      ${m.usable ? null : html`<${Icon} name="lock" size=${14} />`}${cur === m.selection_id ? html`<${Icon} name="check" size=${15} class="acc" />` : null}</button>`)}
    `}
    <${NativeCloudChoices} publicHost=${snapshot?.installMode==="public"} initial=${fresh} cur=${cur} pick=${pick} close=${close}
      onFresh=${d=>{wbCache.data=d;wbCache.ts=Date.now();setData(d)}}
      onCheck=${()=>reload(true)}
      onInstall=${async()=>{await POST("/api/wb/cli/install");const d=await reload(false);if(!d?.cli?.found||!d?.cli?.tui)throw Error("CLI status unavailable");toast(gL("CodeBuddy CLI встановлено","CodeBuddy CLI installed"),"ok");return d;}}
      onLogin=${()=>{close();wbLoginFlow(()=>reload(false));}}/>
    ${fresh?.cli?.found&&fresh?.cli?.logged_in===true&&html`<${TaskOverrides} initial=${opts.cli_overrides||{}} onApply=${delta=>{if(!guard())throw Error("stale");return onChange({cli_overrides_patch:delta},guard)}}/>`}
  </div>`, { align: "right", above: above && !ev.currentTarget?.closest(".home-composer") });};
  const authBusy=useRef(false),lastUserAuthProbe=useRef(-Infinity);
  const menu=async ev=>{
    if(authBusy.current)return;
    const needsAuth=cli.logged_in==null&&cli.sdk_available===true;
    if((needsAuth||(!curModel&&!local.some(x=>x.usable)&&!cloud.some(x=>x.usable)))&&cli.found&&cli.tui&&cli.logged_in!==false){
      authBusy.current=true;const node=ev.currentTarget;
      try{
        let d=data;
        if(d.cli?.logged_in!==true && d.cli?.sdk_available===true&&performance.now()-lastUserAuthProbe.current>15000){lastUserAuthProbe.current=performance.now();d=await reload(true)}
        if(d?.cli?.logged_in===true&&d.cli?.catalog?.needs_refresh) {
          d=await refreshNativeCatalog();wbCache.data=d;wbCache.ts=Date.now();setData(d)
        }
        if(!(d?.cloud||[]).some(x=>x.usable) && !(d?.local||[]).some(x=>x.usable) && d?.cli?.logged_in!==false)
          {toast(gL("CLI ще не повернув доступних моделей.","The CLI has not returned available models yet."),"warn");return}
        if(node?.isConnected)showMenu({currentTarget:node,preventDefault(){},stopPropagation(){}},d);
      }catch{toast(gL("Не вдалося отримати список моделей CLI.","Could not retrieve the CLI model list."),"warn")}
      finally{authBusy.current=false}
      return
    }
    showMenu(ev);
  };
  if (!data) return html`<span class="model-pill static"><span class="ring-loader" style="width:13px;height:13px"></span></span>`;
  return html`<button class=${cx("model-pill", !cur && "unset")} disabled=${disabled} aria-label=${gL("Модель CodeBuddy CLI","CodeBuddy CLI model")} onClick=${(ev) => !disabled && menu(ev)}>
    ${curModel ? html`<${BrandIcon} ...${wbModelBrand(curModel)} size=${15} />` : html`<${Icon} name="plus" size=${14} />`}
    <span class="ellipsis" style="max-width:190px">${curModel?.name ||
       (cli.found===false || (cli.found===true && !cli.tui) ? gL("Встановити CodeBuddy CLI","Install CodeBuddy CLI") :
        cli.logged_in===false ? gL("Увійти в CodeBuddy CLI","Sign in to CodeBuddy CLI") :
        local.length || cloud.length ? t("Виберіть модель") : t("Немає моделей"))}</span>
    ${disabled ? null : html`<${Icon} name="chevron-down" size=${13} class="chev" />`}</button>`;
}

export function EngineBar({ value, onChange, crew, disabled, above, preview=false }) {
  const {snapshot}=useModules();
  // The first-run guide is illustrative: never mount a live model picker or
  // initiate a CLI status/login request while the user is watching the tour.
  if(preview) return html`<span class="engine-bar"><span class="model-pill static"><${Icon} name="plus" size=${14}/><span>${t("Виберіть модель")}</span></span><span class="model-pill static"><${BrandIcon} provider=${DEFAULT_PROVIDER} size=${17}/><span>CodeBuddy CLI</span></span></span>`;
  value = normalizeSelection(value);
  const e = value.engine;
  const p = providerOf(e);
  const permitted=providerAllowed(snapshot,e);
  const isArena = permitted && (p === "arena-agent" || p === "arena");
  const mode = modeOf(e);
  const modality = e.modality || "chat";
  const models = arenaModels();
  const setE = (patch) => onChange({ engine: { provider: "arena", mode, modality, model: e.model || "", model_b: e.model_b || "", ...patch }, opts: {} });
  const M = ARENA_MODES.find((x) => x.id === mode) || ARENA_MODES[1];
  const MD = ARENA_MODALITIES.find((x) => x.id === modality) || ARENA_MODALITIES[1];
  const modeMenu = (ev) => menuPop(ev, ({ close }) => html`<div class="arena-menu">${ARENA_MODES.filter((x) => !crew || x.id === "agent").map((x) => html`<button aria-pressed=${x.id === mode} class=${cx("am-item", x.id === mode && "on")} onClick=${() => {
      close(); if (x.id === "agent") onChange({ engine: { provider: "arena-agent" }, opts: {} }); else onChange({ engine: { provider: "arena", mode: x.id, modality: e.provider === "arena" ? modality : "chat", model: e.model || "", model_b: e.model_b || "" }, opts: {} }); }}>
    <${SvgIc} svg=${ARENA_MODE_ICONS[x.id]} size=${22} /><span class="grow"><b>${x.title}</b><span>${t(x.ua || x.sub)}</span></span>${x.id === mode ? html`<${Icon} name="check" size=${15} class="acc" />` : null}</button>`)}</div>`, above);
  const modalityMenu = (ev) => menuPop(ev, ({ close }) => html`<div class="arena-menu">${ARENA_MODALITIES.slice().reverse().map((x) => html`<button aria-pressed=${x.id === modality} class=${cx("am-item", x.id === modality && "on")} onClick=${() => { close(); setE({ modality: x.id }); }}>
    <${SvgIc} svg=${ARENA_MODALITY_ICONS[x.id]} size=${22} /><span class="grow"><b>${t(x.ua || x.title)}</b><span>${t(x.hint || x.sub)}</span></span>${x.id === modality ? html`<${Icon} name="check" size=${15} class="acc" />` : null}</button>`)}</div>`, above);
  const modelBtn = (key, label) => {
    const m = models.find((x) => x.id === e[key]);
    return html`<button class=${cx("model-pill", !m && "unset")} disabled=${disabled} key=${key} onClick=${(ev) => !disabled && openPop(ev, ({ close }) => html`<${DirectPanel} side=${false} lockTab value=${{ engine: { provider: "arena", model: e[key] }, opts: { modality: modality === "auto" ? "chat" : modality } }}
        onPick=${(v) => { setE({ [key]: v.engine.model }); close(); }} />`, { align: "right", above })}>
      ${m ? html`<${BrandIcon} org=${m.org} name=${m.name} size=${16} /><span>${m.name}</span>` : html`<${Icon} name="plus" size=${14} /><span>${label}</span>`}${disabled ? null : html`<${Icon} name="chevron-down" size=${13} class="chev" />`}</button>`;
  };
  return html`<span class="engine-bar">
    ${permitted&&ALL_SITES.includes(p) && !crew ? html`<${SiteControls} value=${value} onChange=${onChange} disabled=${disabled} above=${above} />` : null}
    ${p === "workbuddy" && !crew ? html`<${WorkbuddyControls} value=${value} onChange=${onChange} disabled=${disabled} above=${above} />` : null}
    ${isArena && mode === "side-by-side" ? modelBtn("model_b", t("Модель B")) : null}
    ${isArena && (mode === "direct" || mode === "side-by-side") ? modelBtn("model", mode === "direct" ? t("Модель") : t("Модель A")) : null}
    ${isArena && mode !== "agent" ? html`<button class="model-pill" disabled=${disabled} onClick=${(ev) => !disabled && modalityMenu(ev)}><${SvgIc} svg=${ARENA_MODALITY_ICONS[modality]} size=${16} /><span>${t(MD.ua || MD.title)}</span>${disabled ? null : html`<${Icon} name="chevron-down" size=${13} class="chev" />`}</button>` : null}
    ${isArena ? html`<button class="model-pill" disabled=${disabled} onClick=${(ev) => !disabled && modeMenu(ev)}><${SvgIc} svg=${ARENA_MODE_ICONS[mode]} size=${16} /><span>${M.short}</span>${disabled ? null : html`<${Icon} name="chevron-down" size=${13} class="chev" />`}</button>` : null}
    <${ModelPill} value=${value} onChange=${onChange} crew=${crew} disabled=${disabled} above=${above} />
  </span>`;
}
export function engineReady(e, opts) {
  e = e || {};
  const provider = providerOf(e);
  if (provider === DEFAULT_PROVIDER) return hasProvider(e) && !!(opts && (opts.model || opts.model_id));
  if (provider !== "arena") return true;
  if (e.mode === "direct") return !!e.model;
  if (e.mode === "side-by-side") return !!(e.model && e.model_b);
  return true;
}

// ── максимальна довжина запиту ─────────────────────────────────────────────
let limitsCache = null;
export function useLimits(enabled=true) {
  const [l, setL] = useState(limitsCache);
  useEffect(() => { if (enabled && !limitsCache) GET("/api/v5/limits", { quiet: true }).then((x) => { limitsCache = x; setL(x); }).catch(() => {}); }, []);
  return l || {};
}
export function limitFor(limits, engine, opts) {
  const p = providerOf(engine);
  if (p === "arena-agent" || p === "arena") return ((opts && opts.modality === "video") || (engine && engine.modality === "video")) ? limits["arena-video"] || 2500 : limits.arena || 120000;
  return limits[p] || null;
}
export function LenCount({ n, limit }) {
  if (!limit || n < limit * 0.6) return null;
  return html`<span class=${cx("len-count", n > limit && "over")}>${n.toLocaleString()} / ${limit.toLocaleString()}</span>`;
}
