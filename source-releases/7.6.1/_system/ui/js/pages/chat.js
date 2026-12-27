import {CurrentCliRun,ChatRunControl,WorkspaceMemory,patchConversation} from "../task-overrides.js";
import {useModules} from "../module-registry.js";
import {InlineEditor,pickReferences,localChatDraft,saveChatDraft,filePathUnavailable,resolvedDraftForSend} from "../inline-editor.js";
// Чат з агентом: повідомлення без аватарок, кнопки під відповіддю, наживо — кроки й текст, питання з таймером, файли
import { html, useState, useEffect, useLayoutEffect, useRef, useMemo, useStore, Icon, BrandIcon, GET, POST, api, refresh, onEvent, Markdown, clock, size, cx,
  copy, openModal, closeModal, Modal, openMenu, openPop, promptBox, confirmBox, toast, nav, useAutosize, Empty, agentLabel, store, Loader } from "../lib.js";
import { t, dateLocale, getLang } from "../i18n.js";
import { useLive, useTurn, TurnBlock, SidePanel, ComposerChips, engineName, engineBrand, useSideChats, SideTargetPill, SideThread, useDelivery, DeliveryCard } from "./chatwork.js";
import { L as LGuide } from "../guide.js";
import {ModelHint} from "../optional-pages.js";
import { Att, useUploads } from "./home.js";
import { useLimits, limitFor, LenCount } from "../picker.js";
import { Parts, PrimaryView, useTurns, withoutFinalReply } from "./parts.js";
import { Sources, MessageQueue, LatticeLoader, FuseButton } from "../kit.js";
import { addFolderFlow } from "./home.js";
import { AgentTurn, ExtSteps } from "./aturn.js";
import { useBorderGlow } from "../borderglow.js";

const DELIVERY = { queued: ["clock", "у черзі — піде, щойно агент звільниться"], waiting: ["clock", "чекає доставки"], sent: ["check", "надіслано"],
  seen: ["check-check", "агент прочитав"], answered: ["check-check", "агент відповів"], failed: ["circle-alert", "не доставлено"] };

export { Att } from "./home.js";

function dayLabel(ts) {
  if (!ts) return "";
  const d = typeof ts === "number" ? new Date(ts * (ts < 2e10 ? 1000 : 1)) : new Date(String(ts).replace(" ", "T"));
  const now = new Date();
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = (day(now) - day(d)) / 86400000;
  if (diff === 0) return t("Сьогодні");
  if (diff === 1) return t("Вчора");
  return d.toLocaleDateString(dateLocale(), { day: "numeric", month: "long" });
}
export const cleanText = (s) => (s || "").replace(/⟦hub[\s\S]*?⟦\/hub[^⟧]*⟧/g, "").trim();

export function Quoted({ m, byId, onJump }) {
  const src = byId[m.reply_to];
  if (!src) return null;
  return html`<button class="quoted" onClick=${() => onJump && onJump(src.id)}>
    <span class="q-bar"></span><span class="q-body"><span class="q-who">${src.sender === "user" ? t("Ви") : agentLabel(src.agent_name)}</span>
      <span class="q-text">${cleanText(src.text) || t("📎 вкладення")}</span></span></button>`;
}

function CopyBtn({ text }) {
  const [ok, setOk] = useState(false);
  return html`<button class=${cx("msg-act", ok && "done")} aria-label=${t("Копіювати")} onClick=${() => { copy(text, t("Скопійовано")); setOk(true); setTimeout(() => setOk(false), 1400); }}>
    <${Icon} name=${ok ? "copy-check" : "copy"} size=${15} /></button>`;
}

// Context Usage у стилі WorkBuddy: чип біля композера + поповер із розбивкою (usage з CLI)
function ContextPill({ u, msgs }) {
  const input = Number(u.input_tokens || 0), output = Number(u.output_tokens || 0);
  const ctx = Number(u.context || 0);
  const pct = ctx ? Math.min(100, (100 * input) / ctx) : 0;
  const fmt = (n) => (n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? (n / 1e3).toFixed(1) + "K" : String(n));
  // точна розбивка з CLI (usage_update: systemPrompt / tools / mcp / skills / conversation)
  const c = u.categories || null;
  let segs;
  if (c && (c.systemPrompt || c.tools || c.conversation || c.mcp || c.skills)) {
    segs = [
      { key: "sys", label: t("Системний промпт"), val: Number(c.systemPrompt || 0), color: "#8b5cf6" },
      { key: "tools", label: t("Інструменти"), val: Number(c.tools || 0), color: "#22c55e" },
      { key: "mcp", label: "MCP", val: Number(c.mcp || 0), color: "#06b6d4" },
      { key: "skills", label: t("Скіли"), val: Number(c.skills || 0), color: "#ec4899" },
      { key: "conv", label: t("Розмова"), val: Number(c.conversation || 0), color: "#f59e0b" },
    ].filter((s) => s.val > 0);
  } else {
    let chars = 0;
    (msgs || []).forEach((x) => { if (x) chars += cleanText(x.text || "").length; });
    const conv = Math.min(input, Math.max(0, Math.round(chars / 4)));
    const overhead = Math.max(0, input - conv);
    const sys = Math.round(overhead * 0.35), tools = overhead - sys;
    segs = [
      { key: "sys", label: t("Системний промпт"), val: sys, color: "#8b5cf6" },
      { key: "tools", label: t("Інструменти"), val: tools, color: "#22c55e" },
      { key: "conv", label: t("Розмова"), val: conv, color: "#f59e0b" },
    ];
  }
  const credits = Number(u.credits || 0);
  const ctxLabel = ctx >= 1e6 ? (ctx / 1e6).toFixed(ctx % 1e6 ? 1 : 0) + "M" : ctx >= 1e3 ? Math.round(ctx / 1e3) + "K" : String(ctx);
  const level = ctx >= 1e6 ? "Extra long" : "Long";
  const open = (ev) => openPop(ev, ({ close }) => html`<div class="card pad ctx-pop" style="width:336px;padding:14px 16px" role="dialog" aria-label="Context Usage">
      <div class="row" style="align-items:center;margin-bottom:10px"><b style="font-size:14px">Context Usage</b><span class="grow"></span><button class="icon-btn sm" aria-label=${t("Закрити")} onClick=${close}><${Icon} name="x" size=${15} /></button></div>
      <div class="row" style="align-items:baseline;gap:8px;margin-bottom:10px"><b style="font-size:22px">${pct.toFixed(1)}%</b><span class="muted" style="font-size:12px">Used ${fmt(input)}/ ${fmt(ctx)}</span></div>
      <div style="display:flex;height:8px;border-radius:6px;overflow:hidden;background:var(--surface-3);margin-bottom:12px">
        ${segs.map((s) => html`<i key=${s.key} style=${{ display: "block", width: Math.max(0, Math.min(100, (100 * s.val) / Math.max(ctx, 1))) + "%", background: s.color }}></i>`)}
      </div>
      ${segs.map((s) => html`<div key=${s.key} class="row" style="align-items:center;gap:9px;font-size:12.5px;padding:4px 0">
        <i style=${{ width: 9, height: 9, borderRadius: 5, background: s.color, flex: "none", display: "block" }}></i><span class="grow">${s.label}</span><span class="muted">${ctx ? ((100 * s.val) / ctx).toFixed(1) + "%" : "—"}</span></div>`)}
      <div style="border-top:1px solid var(--border);margin:10px 0 10px"></div>
      <div style="font-size:12.5px;margin-bottom:8px">${ctxLabel} context · ${level}</div>
      <div style="position:relative;height:14px"><div style="position:absolute;top:5px;left:0;right:0;height:4px;border-radius:2px;background:linear-gradient(90deg,#7dd3fc,#2563eb)"></div>
        <span style=${{ position: "absolute", top: 0, left: Math.max(0, Math.min(100, pct)) + "%", transform: "translateX(-50%)", width: 14, height: 14, borderRadius: 7, background: "#fff", boxShadow: "0 1px 4px rgba(0,0,0,.28)", display: "block" }}></span></div>
      ${u.credits != null && html`<div class="row" style="gap:8px;align-items:center;font-size:12.5px;margin-top:8px"><${Icon} name="credit-card" size=${13} class="muted" /><span class="grow">${t("Кредити за запит")}</span><b>${credits > 0 ? credits.toFixed(2) : "0"}</b></div>`}
      <div class="muted" style="font-size:11px;margin-top:10px;line-height:1.45">${(u.categories ? t("Дані про розбивку й кредити бере офіційний CLI WorkBuddy.") : t("Розподіл системи/інструментів — оцінка: CLI повертає лише загальний вхідний контекст."))}</div>
    </div>`, { align: "right", above: true });
  return html`<button class="ctx-pill" onClick=${open} title=${t("Використання контексту")} style="display:inline-flex;align-items:center;gap:5px;height:26px;padding:0 10px;border-radius:13px;border:0;background:var(--surface-2);color:var(--text-2);font:inherit;font-size:12px;cursor:pointer;white-space:nowrap">
    <b style="font-weight:600">${pct.toFixed(1)}%</b><span class="muted">· ${fmt(input)} / ${fmt(ctx)} context used</span></button>`;
}

export function Message({ m, chat, byId, onQuote, onJump, models, practice=false }) {
  const [retrying, setRetrying] = useState(false);
  const ts = m.ts || m.timestamp;
  if (m.sender === "user") {
    const d = DELIVERY[m.delivery] || null;
    return html`<div class="msg user" data-mid=${m.id}><div class="bubble">
      ${m.reply_to && html`<${Quoted} m=${m} byId=${byId} onJump=${onJump} />`}
      <div class="user-text">${cleanText(m.text)}</div>
      ${(m.attachments || []).length > 0 && html`<div class="att-row">${m.attachments.map((a) => html`<${Att} a=${a} />`)}</div>`}</div>
      <div class="msg-foot">
        ${!practice&&html`<div class="acts"><${CopyBtn} text=${cleanText(m.text)} /><button class="msg-act" aria-label=${t("Відповісти")} onClick=${() => onQuote(m)}><${Icon} name="corner-up-left" size=${15} /></button></div>`}
        <span class="who-tag">${m.via === "site" ? html`<span class="badge">${t("з сайту")}</span>` : null}${clock(ts)}
          ${d && html`<span style=${{ color: m.delivery === "failed" ? "var(--bad)" : m.delivery === "answered" || m.delivery === "seen" ? "var(--accent)" : "var(--text-3)", display: "inline-flex" }}><${Icon} name=${d[0]} size=${14} /><span class="dlv-txt">${t(d[1])}</span></span>`}</span>
      </div></div>`;
  }
  const brand = m.via === "local" ? { provider: Object.keys({ deepseek: 1, qwen: 1, zai: 1, aistudio: 1 }).find((k) => (m.agent_name || "").toLowerCase().includes(k.replace("aistudio", "studio"))) || "arena" }
    : engineBrand(chat.engine, models);
  const serviceError = m.via === 'local' && /^⚠ Локальний агент зупинився:/.test(m.text || '');
  const canRetry = serviceError && !Object.values(byId).some((x) => Number(x.id) > Number(m.id));
  return html`<div class="msg ai" data-mid=${m.id}><div class="bubble">
    ${m.reply_to && byId[m.reply_to] && byId[m.reply_to].sender === "ai" && html`<${Quoted} m=${m} byId=${byId} onJump=${onJump} />`}
    ${serviceError ? html`<div class="provider-error" role="alert"><${Icon} name="circle-alert" size=${18} /><div><b>${t('Сайт моделі не завершив запит')}</b><div>${String(m.text).replace(/^⚠ Локальний агент зупинився:\s*/, '')}</div>${canRetry ? html`<button class="btn sm" disabled=${retrying} onClick=${async () => { setRetrying(true); try { await POST('/api/v5/chats/' + chat.id + '/local/retry'); refresh(); } finally { setRetrying(false); } }}><${Icon} name="rotate-ccw" size=${13} />${t('Повторити запит')}</button>` : null}</div></div>` : html`<div class="md-wrap"><${Markdown} text=${m.text} /></div><${Sources} md=${m.text} />`}
    ${(m.attachments || []).length > 0 && html`<div class="att-row">${m.attachments.map((a) => html`<${Att} a=${a} />`)}</div>`}</div>
    <div class="msg-foot">
      <div class="acts"><${CopyBtn} text=${cleanText(m.text)} />
        <button class="msg-act" aria-label=${t("Відповісти")} onClick=${() => onQuote(m)}><${Icon} name="corner-up-left" size=${15} /></button></div>
      <span class="who-tag"><${BrandIcon} ...${brand} size=${14} />${agentLabel(m.agent_name || chat.agent_name)} · ${clock(ts)}</span>
    </div></div>`;
}

function InviteModal({ chat }) {
  const [text, setText] = useState("");
  useEffect(() => { GET(`/api/v5/chats/${chat.id}/invite`).then((r) => setText(r.text)); }, []);
  return html`<${Modal} title=${t("Запрошення для агента")} icon="link" wide foot=${html`
      <button class="btn" onClick=${() => copy(text, t("Скопійовано — вставте в новий чат arena.ai (режим Agent)"))}><${Icon} name="copy" />${t("Копіювати")}</button>
      <button class="btn accent" onClick=${async () => { await POST(`/api/v5/chats/${chat.id}/launch`); closeModal(); toast(t("Розширення відкриває arena.ai…"), "ok"); }}><${Icon} name="rocket" />${t("Відкрити агента автоматично")}</button>`}>
    <div class="dim">${t("Вставте цей текст у новий чат arena.ai у режимі Agent — агент сам завантажить помічника hub.py і підключиться.")}</div>
    <div class="invite-code">${text || "…"}</div>
  </${Modal}>`;
}

// питання від агента: по одному, з таймером і кнопкою «більше часу»
function useTick(ms = 1000) { const [, s] = useState(0); useEffect(() => { const i = setInterval(() => s((x) => x + 1), ms); return () => clearInterval(i); }, []); }
export function QuestionCard({ q, total, onAnswer, onExtend }) {
  useTick();
  const [custom, setCustom] = useState("");
  const dl = Number(q.deadline_ts || 0) * (Number(q.deadline_ts) < 2e10 ? 1000 : 1);
  const left = dl ? Math.max(0, Math.round((dl - Date.now()) / 1000)) : null;
  const span = Number(q.timeout_sec || 600);
  const fmt = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  return html`<div class="q-card">
    <div class="q-head"><span class="q-ic"><${Icon} name="message-circle-question" size=${15} /></span><b>${q.agent_name ? q.agent_name + " " + t("питає") : t("Агент питає")}</b>
      ${total > 1 ? html`<span class="q-queue"><${Icon} name="layers" size=${12} />${t("ще {n} у черзі", { n: total - 1 })}</span>` : null}
      <span class="grow"></span>
      ${left !== null && html`<span class=${cx("q-timer", left < 60 && "low")}><${Icon} name="timer" size=${13} />${fmt(left)}</span>
        <button class="btn sm ghost" onClick=${() => onExtend(q, 300)}><${Icon} name="alarm-clock-plus" size=${14} />+5 ${t("хв")}</button>`}</div>
    <div class="q-text"><${Markdown} text=${q.text || q.title} /></div>
    <div class="q-opts">${(q.options || []).map((o) => { const label = typeof o === "string" ? o : (o.label || o.text); return html`<button class="q-opt" onClick=${() => onAnswer(q, label)}><${Icon} name="chevron-right" size=${13} />${label}</button>`; })}</div>
    <div class="q-answer"><input class="input" placeholder=${t("Своя відповідь…")} value=${custom} onInput=${(e) => setCustom(e.target.value)} onKeyDown=${(e) => e.key === "Enter" && custom.trim() && onAnswer(q, custom)} />
      <button class="send-btn sm" disabled=${!custom.trim()} aria-label=${t("Надіслати")} onClick=${() => onAnswer(q, custom)}><${Icon} name="arrow-up" size=${16} /></button></div>
    ${left !== null && html`<span class="q-progress" style=${{ width: Math.max(0, Math.min(100, (100 * left) / span)) + "%" }}></span>`}
  </div>`;
}

// ── 6.4: дзеркало ходу агента з arena.ai (через розширення) ────────────────
const msgCache = new Map();        // повідомлення чатів — при поверненні в чат нічого не перезавантажується
const arenaCache = new Map();      // хід агента arena.ai по чатах
const tsOf = (v) => { if (v == null || v === "") return 0; if (typeof v === "number") return v > 2e10 ? v / 1000 : v; const n = Date.parse(String(v).replace(" ", "T")); return isNaN(n) ? 0 : n / 1000; };
const partsText = (m) => (m.parts || []).filter((p) => p.type === "text").map((p) => p.text).join("\n");
function useArena(id, aid) {
  const [a, setA] = useState(() => arenaCache.get(id) || null);
  const cur = useRef(a); cur.current = a;
  const put = (v) => { arenaCache.set(id, v); setA(v); };
  useEffect(() => {
    setA(arenaCache.get(id) || null);
    if (!aid) return;
    let alive = true, timer = 0;
    const load = () => GET(`/api/v5/chats/${id}/arena`, { quiet: true }).then((r) => { if (alive) put(r); }).catch(() => {});
    load();
    const off = onEvent((d) => {
      if (d.kind !== "bridge" || !d.data || d.data.kind !== "arena") return;
      const e = d.data;
      if (e.chat !== id && e.arena !== aid) return;
      const base = cur.current || { messages: [], live: null, running: false, actions: null };
      if (e.event === "live") put({ ...base, live: e.live, running: !!e.running });
      else if (e.event === "actions") put({ ...base, actions: e.actions });
      else if (e.event === "idle") put({ ...base, running: false });
      else if (e.event === "sync") { clearTimeout(timer); timer = setTimeout(load, 250); }
    });
    return () => { alive = false; clearTimeout(timer); off(); };
  }, [id, aid]);
  return a;
}
// стрічка: ваші повідомлення + відповіді через hub.py + хід агента з сайту — за часом
function buildFeed(msgs, ar, startingFor) {
  let ents = (msgs || []).map((m, i) => ({ k: "h" + (m.id != null ? m.id : i), ts: tsOf(m.ts || m.timestamp), m }));
  if (!ar) return ents;
  // службове «⚠️ Не вдалося запустити агента…» не показуємо — кроки розширення видно окремо
  ents = ents.filter((e) => !(e.m.sender !== "user" && /^⚠️ Не вдалося запустити агента/.test(e.m.text || "")));
  const arena = (ar.messages || []).slice();
  const live = ar.live;
  if (live && live.id && (ar.running || (live.parts || []).length)) {
    const i = arena.findIndex((m) => m.id === live.id);
    if (ar.running || i < 0) { if (i >= 0) arena.splice(i, 1); arena.push({ ...live, __live: !!ar.running, seen: Date.now() / 1000 }); }
  }
  const ts = arena.map((m) => (m.metadata && m.metadata.timing && m.metadata.timing.startedAt ? m.metadata.timing.startedAt / 1000 : m.seen || Date.now() / 1000));
  let next = Infinity;
  for (let i = arena.length - 1; i >= 0; i--) { ts[i] = Math.min(ts[i], next - 0.001); next = ts[i]; }
  const mine = (msgs || []).filter((m) => m.sender === "user").map((m) => cleanText(m.text).slice(0, 80)).filter(Boolean);
  arena.forEach((m, i) => {
    if (m.role === "user") {
      const tx = partsText(m);
      if (!tx.trim() || /hub\.py|AI_SYNC_HUB|⟦hub/.test(tx) || mine.some((x) => tx.includes(x))) return;   // це ваше ж повідомлення з програми
      ents.push({ k: "au" + m.id, ts: ts[i], m: { id: "a-" + m.id, sender: "user", via: "site", text: tx, ts: ts[i] } });
    } else if (m.role === "assistant") ents.push({ k: "at" + m.id, ts: ts[i], turn: m, live: !!m.__live, end: ((m.metadata && m.metadata.timing && m.metadata.timing.completedAt) || 0) / 1000 });
  });
  // відповідь агента через hub.py reply — це частина його ходу на сайті: показуємо її всередині ходу (рядок «Відповів у програму»), а не другим текстом
  const turns = ents.filter((e) => e.turn);
  ents = ents.filter((e) => {
    if (!e.m || e.m.sender === "user") return true;
    const tr = turns.find((x) => e.ts >= x.ts - 5 && e.ts <= (x.end || Date.now() / 1000) + 90);
    if (!tr) return true;
    (tr.replies = tr.replies || []).push(e.m.text || "");
    return false;
  });
  ents.sort((a, b) => a.ts - b.ts);
  const last = ents[ents.length - 1];
  if (startingFor && !(ar && ar.running) && last && last.m && last.m.sender === "user" && Date.now() / 1000 - last.ts < 600)
    ents.push({ k: "start" + last.k, ts: last.ts + 0.001, turn: null, live: true, starting: true });
  return ents;
}
// 6.5: коли arena.ai питає «Задачу виконано успішно?» — замість поля вводу зʼявляється смужка з кнопками сайту (чат лишається).
// «Авто»: через 5 с саме натискається «Продовжити роботу» (на кнопці видно, як спливає час).
const CONT_RE = /продолж|продовж|continue/i;
function SiteActions({ chat, actions }) {
  const [busy, setBusy] = useState("");
  const [, tick] = useState(0);
  const auto = !!chat.auto_continue;
  const deadline = auto && actions.auto_at ? actions.auto_at * 1000 : 0;
  useEffect(() => { if (!deadline) return; const i = setInterval(() => tick((x) => x + 1), 100); return () => clearInterval(i); }, [deadline]);
  if (!actions || !(actions.options || []).length) return null;
  const click = async (label) => {
    setBusy(label);
    try { const r = await POST(`/api/v5/chats/${chat.id}/arena/click`, { label }); if (!r.ok) toast(r.error || t("Не вдалося натиснути на сайті"), "warn"); }
    finally { setBusy(""); }
  };
  const setAuto = async () => { await POST(`/api/v5/chats/${chat.id}/auto`, { on: !auto }); refresh(); };
  const left = deadline ? Math.max(0, deadline - Date.now()) : 0;
  const ICON = (l) => (CONT_RE.test(l) ? "play" : /^(так|да|yes|accept|прийняти|approve|allow|run)/i.test(l) ? "circle-check" : /^(ні|нет|no|reject|відхилити|deny|cancel)/i.test(l) ? "circle-x" : "chevron-right");
  return html`<div class="sa-bar">
    <div class="sa-q"><${Icon} name=${actions.kind === "plan" ? "list-checks" : "message-circle-question"} size=${16} /><b>${actions.title || t("arena.ai чекає на вашу відповідь")}</b></div>
    <div class="sa-opts">${actions.options.map((o) => { const main = CONT_RE.test(o); const pct = main && deadline ? Math.min(100, 100 - (left / 5000) * 100) : 0;
      return html`<button class=${cx("sa-opt", main && "sa-main")} disabled=${!!busy} onClick=${() => click(o)}>
        ${main && deadline ? html`<i class="sa-fill" style=${{ width: pct + "%" }}></i>` : null}
        <${Icon} name=${busy === o ? "loader-circle" : ICON(o)} size=${15} class=${busy === o ? "spin" : ""} /><span>${o}${main && deadline && left > 0 ? ` · ${Math.ceil(left / 1000)}` : ""}</span></button>`; })}</div>
    <button class=${cx("sa-auto", auto && "on")} onClick=${setAuto} title=${t("Через 5 с натискати «Продовжити роботу» самостійно")}><span class=${cx("switch sm", auto && "on")}></span><b>${t("Авто")}</b></button>
  </div>`;
}
// перегляд файла з Workspace на місці стрічки чату (як на arena.ai)
function FileView({ fv, onClose }) {
  const [d, setD] = useState(null);
  useEffect(() => { setD(null); GET(`/api/v5/chats/${fv.cid}/storage/file?path=${encodeURIComponent(fv.path)}`, { quiet: true }).then(setD).catch((e) => setD({ error: e.message })); }, [fv.key]);
  return html`<div class="fv"><div class="fv-head"><${Icon} name="file-text" size=${16} /><div class="grow" style="min-width:0"><b class="ellipsis" style="display:block">${fv.path.split("/").pop()}</b><span class="muted">${fv.path}${fv.size ? " · " + size(fv.size) : ""}</span></div>
      ${d && d.text ? html`<button class="icon-btn sm" aria-label=${t("Копіювати")} onClick=${() => copy(d.text)}><${Icon} name="copy" size=${14} /></button>` : null}
      <button class="icon-btn sm" aria-label=${t("Закрити")} onClick=${onClose}><${Icon} name="x" size=${15} /></button></div>
    <div class="fv-body">${!d ? html`<div class="muted">${t("Завантажую…")}</div>` : d.error ? html`<div class="muted">${d.error}</div>`
      : d.image ? html`<img src=${d.image} alt="" />` : d.binary ? html`<div class="muted">${t("Це двійковий файл — його можна завантажити на ПК кнопкою в панелі Workspace.")}</div>`
      : /\.md$/i.test(fv.path) ? html`<div class="md-wrap"><${Markdown} text=${d.text} /></div>` : html`<pre>${d.text}</pre>`}</div></div>`;
}

// Reuse the actual chat input and send controls in the guided practice screen.
// The practice handler only mutates guide state. No agent ID, route or API can be used.
function ChatInput({target,value,placeholder,onInput,onSend,onPaste,maxLength,readonly=false}){
 return html`<textarea ref=${target} rows="1" value=${value} placeholder=${placeholder} aria-label=${placeholder}
    maxLength=${maxLength} readOnly=${readonly}
    onInput=${e=>onInput(e.target.value)} onKeyDown=${e=>{
      if (e.key==="Enter"&&!e.shiftKey&&!e.isComposing&&!e.repeat){e.preventDefault();onSend();}
    }} onPaste=${onPaste}></textarea>`;
}
function ChatSend({disabled,busy=false,onSend,label}){
 return html`<button class="send-btn" type="button" disabled=${disabled} aria-label=${label||t("Надіслати")} onClick=${onSend}>
  <${Icon} name=${busy?"loader-circle":"arrow-up"} size=${17} class=${busy?"spin":""} stroke=${2.2}/></button>`;
}
export function PracticeChatPage({guide}){
 const [started]=useState(()=>Date.now()/1000), box=useRef(null);
 const practice=LGuide("Демонстрація","Demo chat");
 useLayoutEffect(()=>{if(box.current)box.current.scrollTop=box.current.scrollHeight},[guide.message]);
 return html`<div class="chat-shell guide-practice"><div class="chat-wrap">
  <div class="topbar">
   <span class="guide-sample-icon"><${Icon} name="message-circle" size=${16}/></span>
   <div class="chat-titles grow">
    <div class="title ellipsis">${LGuide("Ідеї для проєкту","Project ideas")}</div>
    <div class="subtitle">${practice} · ${LGuide("без підключення","not connected")}</div>
   </div>
  </div>
  <div class="messages" ref=${box}><div class="messages-inner">
    <div class="day-sep"><span>${practice}</span></div>
    <div class="msg ai"><div class="bubble"><div class="md-wrap"><p>${LGuide("Зберімо ідеї для майбутнього проєкту.","Let’s collect ideas for the new project.")}</p></div></div></div>
    ${guide.message&&html`<${Message} m=${{id:"guide-draft",sender:"user",text:guide.message,ts:started}} practice=${true}/><div class="cinema-local-note">${LGuide("Показано лише у вікні. Нічого не надіслано.","Preview only. Nothing was sent.")}</div>`}
  </div></div>
  <div class="composer" data-guide="draft">
    <div class="border-glow"><span class="bg-edge" aria-hidden="true"></span><span class="bg-ring" aria-hidden="true"></span>
    <div class="prompt-tray border-glow-tray"><div class="prompt-card">
      <${ChatInput} value=${guide.draft} placeholder=${LGuide("Чернетка…","Draft…")} onInput=${()=>{}} onSend=${()=>{}} readonly=${true} />
      <div class="prompt-bar"><span class="guide-quiet"><${Icon} name="shield-check" size=${13}/> ${LGuide("Локальна демонстрація","Local demonstration")}</span><span class="grow"></span>
       <${ChatSend} label=${LGuide("Надсилання вимкнено","Sending disabled")} disabled=${true}/>
      </div>
    </div></div></div>
  </div>
 </div></div>`;
}

export function ChatPage({ id }) {
  const { state } = useStore();const {snapshot:moduleProfile}=useModules();
  const chat = (state.chats || []).find((c) => c.id === id);
  const models = (state.llm && state.llm.arena_models) || [];
  const [msgs, setMsgsRaw] = useState(() => msgCache.get(id) || null);
  const setMsgs = (v) => { msgCache.set(id, v); setMsgsRaw(v); };
  const [text, setText] = useState(() => {
    return localChatDraft(id);
  });
  const sendLock = useRef(false);
  const historyRequest = useRef({ revision: 0, live: true });
  const [historyError, setHistoryError] = useState(false);
  const up = useUploads(`/api/v5/chats/${id}/attach`);
  const { files, setFiles, uploading, upload } = up;
  const limits = useLimits();
  const fileInp = useRef(null);
  const [drag, setDrag] = useState(false);
  const [sending, setSending] = useState(false);
  const [atBottom, setAtBottom] = useState(true);
  const [quote, setQuote] = useState(null);
  const box = useRef(null), ta = useRef(null);
  const [live, reloadLive] = useLive(id);
  const aid = chat && chat.arena && chat.arena.chat_id;
  const [turn] = useTurn(id, aid);
  const isPrimary = !!(chat && chat.primary_side);
  const turns = useTurns(id, !!(chat && (chat.engine || {}).provider !== "arena" && !isPrimary && ((chat.engine || {}).provider || "arena-agent") === "arena-agent"));
  const engineP = ((live && live.engine) || (chat && chat.engine) || {}).provider || "arena-agent";
  const isArena = engineP === "arena-agent";
  const [panel, setPanel] = useState(() => { try { return localStorage.getItem("hub5:panel") !== "0"; } catch (e) { return true; } });
  const togglePanel = (v) => { setPanel(v); try { localStorage.setItem("hub5:panel", v ? "1" : "0"); } catch (e) { /* ignore */ } };
  const glow = useRef(null);
  useBorderGlow(glow);
  const jumpToPlan = () => { togglePanel(true); requestAnimationFrame(() => { const el = document.querySelector(".side-panel .wk-card"); if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); }); };
  // 6.0: розмова з іншою ШІ прямо з чату агента
  const [sideItems] = useSideChats(id);
  const [sideT, setSideT] = useState(null);           // {kind:"site"|"arena", provider|model, name, sid?}
  const sideCur = sideT && sideT.sid ? sideItems.find((x) => x.id === sideT.sid) : null;
  const openSide = (s) => setSideT({ kind: s.mode === "site" ? "site" : "arena", provider: s.provider, model: s.model_a, name: s.mode === "site" ? s.name_a || s.provider : s.name_a, org: s.org_a, sid: s.id });
  useEffect(() => { setSideT(null); }, [id]);
  const delivery = useDelivery(id);
  const ar = useArena(id, aid);
  const [fv, setFv] = useState(null);       // 6.5: відкритий файл з Workspace (замість стрічки чату)
  useEffect(() => { setFv(null); const f = (e) => { if (e.detail && e.detail.cid === id) setFv({ ...e.detail, key: Date.now() }); }; window.addEventListener("hub-ws-open", f); return () => window.removeEventListener("hub-ws-open", f); }, [id]);
  useAutosize(ta, text);
  const load = async () => {
    const context = historyRequest.current;
    if (!context.live) return;
    const revision = ++context.revision;
    try {
      const r = await GET(`/api/chats/${id}/messages?noseen=1&mark_read=1&limit=400`, { quiet: true, timeout: 12000 });
      if (!context.live || revision !== context.revision) return;
      if (!Array.isArray(r?.messages)) throw new Error("Invalid message list");
      setMsgs(r.messages); setHistoryError(false);
    } catch {
      // A failed read is not an empty chat. Keep the last good snapshot.
      if (context.live && revision === context.revision) setHistoryError(true);
    }
  };
  useEffect(() => {
    const current = historyRequest.current;
    current.live = true;
    load();
    return () => { current.live = false; current.revision++; };
  }, [id]);
  useEffect(() => { if (!quote) return; const f = (e) => { if (e.key === "Escape") { e.stopPropagation(); setQuote(null); } }; window.addEventListener("keydown", f, true); return () => window.removeEventListener("keydown", f, true); }, [quote]);
  useEffect(() => onEvent((d) => { if (d.kind === "chat" && (!d.data.chat || d.data.chat === id) && /message|deleted|updated|cleared/.test(d.data.event || "message")) load(); }), [id]);
  // InlineEditor is the structural persistence owner; no async string replay.
  const lvLen = (turn.live && turn.live.text || "").length + JSON.stringify((ar && ar.live && ar.live.parts) || []).length;
  useEffect(() => { const el = box.current; if (el && atBottom) requestAnimationFrame(() => { el.scrollTop = el.scrollHeight; }); }, [msgs, lvLen, (turn.steps || []).length, ar && (ar.messages || []).length, ar && ar.actions]);
  const onScroll = () => { const el = box.current; if (!el || !el.isConnected) return; setAtBottom(el.scrollHeight - el.scrollTop - el.clientHeight < 90); };
  const byId = useMemo(() => { const o = {}; (msgs || []).forEach((m) => { if (m && m.id != null) o[m.id] = m; }); return o; }, [msgs]);
  const jumpTo = (mid) => { const el = box.current && box.current.querySelector(`[data-mid="${mid}"]`); if (!el) return; el.scrollIntoView({ behavior: "smooth", block: "center" }); el.classList.add("flash"); setTimeout(() => el.classList.remove("flash"), 1400); };
  const startQuote = (m) => { setQuote(m); requestAnimationFrame(() => ta.current && ta.current.focus()); };
  if (!chat) return html`<div class="page"><${Empty} icon="message-square-dashed" title=${t("Чат не знайдено")} text=${t("Можливо, його видалили.")} /></div>`;
  const qs = (state.questions || []).filter((q) => q.hub_chat_id === chat.id || q.chat_id === chat.id || (aid && q.chat_id === aid));
  const arena = chat.arena || {};

  const send = async () => {
    const effective=await resolvedDraftForSend(ta,"chat:"+id,text);if(effective===null)return;
    const txt = effective.trim();
    if (sendLock.current || sending || uploading || overLimit) return;
    if (!txt && (sideT || isPrimary || !files.length)) return;
    if ((sideT || isPrimary) && files.length) {
      toast(t("Цей режим підтримує лише текст. Приберіть вкладення."), "warn");
      return;
    }
    sendLock.current = true;
    setSending(true);
    try {
      if (sideT) {
        if (sideCur) await POST(`/api/v5/side/${sideCur.id}/send`, { prompt: txt });
        else {
          const r = await POST(`/api/v5/chats/${id}/side`, sideT.kind === "site" ? { provider: sideT.provider, prompt: txt } : { mode: "direct", modality: "chat", model_a: sideT.model, prompt: txt });
          setSideT((current) => current === sideT ? { ...sideT, sid: r.item.id } : current);
        }
      } else if (isPrimary) {
        await POST(`/api/v5/chats/${id}/primary/send`, { prompt: txt });
      } else {
        await POST(`/api/chats/${id}/messages`, { text: txt || t("📎 Файли на перегляд"), sender: "user", reply_to: quote ? quote.id : null, attachments: files.map((f) => ({ name: f.name.replace(/^\d{2,3}_/, ""), path: f.path })) });
        setFiles((items) => items.filter((item) => !files.includes(item)));
        setQuote((current) => current === quote ? null : current);
      }
      setText((current) => {if(current!==effective)return current;saveChatDraft(id,"");return "";});
      setAtBottom(true);
      if (!sideT && !isPrimary) { await load(); refresh(); }
    } catch { /* Keep the user's draft; api already shows the error. */ }
    finally { sendLock.current = false; setSending(false); }
  };
  const linked = arena.chat_id;
  const limit = limitFor(limits, (live && live.engine) || chat.engine, chat.provider_opts);
  const overLimit = limit && text.length > limit;
  const chips = ComposerChips({ chat, live, reload: reloadLive });
  const working = !!(ar && ar.running) || arena.state === "generating" || !!(live && live.local && live.local.running) || !!(turn.live && turn.live.generating);
  const st = chat.health === "dead" ? ["bad", t("Мертвий чат")] : working ? ["ok live", t("Агент працює")]
    : chat.agent_seen_ago !== null && chat.agent_seen_ago < 600 ? ["ok", t("На звʼязку")] : linked ? ["info", t("Повʼязано з arena.ai")] : !isArena ? ["ok", t("Готовий")] : ["", t("Агент не підключений")];
  const menu = (e) => openMenu(e, [
    { icon: "pencil", label: t("Перейменувати"), onClick: async () => { const n = await promptBox(t("Перейменувати"), t("Назва"), chat.name); if (n) { await api("PATCH", `/api/chats/${id}`, { name: n }); refresh(); } } },
    { icon: "folder-open", label: t("Відкрити папку чату"), onClick: () => POST("/api/v5/open-path", { path: chat.folder }, { quiet: true }).catch(() => copy(chat.folder, t("Шлях скопійовано"))) },
    { icon: "link", label: t("Запрошення"), onClick: () => openModal(() => html`<${InviteModal} chat=${chat} />`) },
    "-",
    { icon: "eraser", label: t("Очистити історію"), onClick: async () => { if (await confirmBox(t("Очистити історію?"), t("Повідомлення буде видалено з програми."), t("Очистити"), true)) { await api("DELETE", `/api/chats/${id}/messages`); load(); } } },
    { icon: "trash-2", label: t("Видалити чат (і на сайтах)"), danger: true, onClick: () => openModal(() => html`<${Modal} title=${t("Видалити чат?")} icon="triangle-alert"
        foot=${html`<button class="btn ghost" onClick=${closeModal}>${t("Залишити")}</button><${FuseButton} danger label=${t("Видалити")} doneLabel=${t("Видалено")} undoLabel=${t("Скасувати · 4 с")}
          onCommit=${async () => { await api("DELETE", `/api/chats/${id}`); closeModal(); nav("/"); refresh(); }} />`}>
        <div class="dim">${t("«{name}» буде видалено в програмі, а також на arena.ai та інших сайтах, де він є. Кілька секунд після натискання ще можна скасувати.", { name: chat.name })}</div></${Modal}>`) },
  ], { align: "right" });
  const folderNames = (chat.folder_names || []).map((f) => f.name);
  // 6.5: зміна папок — лише з підтвердженням; агент отримує повідомлення про новий доступ або його скасування
  const setFolders = async (list, what) => {
    if (!(await confirmBox(what.title, what.text, what.ok))) return;
    const r = await POST(`/api/v5/chats/${id}/permissions`, { folders: list }); refresh(); load();
    toast(r.notice === "queued" ? t("Агент отримає повідомлення про це в черзі") : r.notice === "pending" ? t("Агент дізнається про це з вашим наступним повідомленням") : t("Збережено"), "ok");
  };
  const mainFolder = (chat.folders || [])[0];
  const folderMenu = (e) => openMenu(e, [{ header: t("Папки, до яких агент має доступ") },
    ...(state.selectable_folders || []).map((f) => {
      const on = (chat.folders || []).includes(f.category), main = f.category === mainFolder;
      return { icon: on ? "folder-open" : "folder", label: f.name, sub: main ? t("основна папка") + " · " + f.path : f.path, checked: on, disabled: main,
        onClick: () => setFolders(on ? chat.folders.filter((x) => x !== f.category) : [...(chat.folders || []), f.category],
          on ? { title: t("Забрати доступ до папки?"), text: t("Агент більше не зможе читати й змінювати «{n}». Він отримає про це повідомлення.", { n: f.name }), ok: t("Забрати доступ") }
             : { title: t("Дати доступ до папки?"), text: t("Агент зможе працювати з «{n}» ({p}). Він отримає про це повідомлення.", { n: f.name, p: f.path }), ok: t("Дати доступ") }) };
    }),
    "-", { icon: "folder-plus", label: t("Додати іншу папку з ПК…"), onClick: () => addFolderFlow((fid) => setFolders([...(chat.folders || []), fid], { title: t("Дати доступ до нової папки?"), text: t("Агент отримає повідомлення, що може нею користуватися."), ok: t("Дати доступ") })) }], { width: 360, above: true });
  const mirror = !!(aid && isArena && !isPrimary);
  const siteAsk = mirror && !sideT && ar && ar.actions && (ar.actions.options || []).length;          // 6.4: чат повʼязаний з arena.ai — хід агента як на сайті
  const feed = buildFeed(msgs, mirror ? ar || { messages: [] } : null, mirror && !!linked);
  const lastUsage = (() => { for (let i = (msgs || []).length - 1; i >= 0; i--) { const u = msgs[i] && msgs[i].usage; if (u && u.context) return u; } return null; })();
  const ctxWindow = lastUsage ? (lastUsage.context >= 1e6 ? (lastUsage.context / 1e6).toFixed(1).replace(".0", "") + "M" : Math.round(lastUsage.context / 1000) + "K") + " " + t("контекст") : "";
  const rows = [];
  let prevLabel = "";
  feed.forEach((e, i) => {
    const label = dayLabel(e.ts ? e.ts * 1000 : 0);
    if (label && label !== prevLabel) rows.push({ sep: label, key: "sep" + i });
    prevLabel = label || prevLabel;
    rows.push(e.m ? { m: e.m, key: e.k } : { turn: e.turn, live: e.live, starting: e.starting, replies: e.replies, key: e.k });
  });
  // 6.5: кроки розширення (як воно відкриває сайт і надсилає) — у стрічці одразу після вашого повідомлення
  if (isArena && !isPrimary && delivery && (delivery.steps || []).length && (!delivery.finished || !delivery.ok || Date.now() / 1000 - delivery.finished < 90)) {
    let at = -1; rows.forEach((r, i) => { if (r.m && r.m.sender === "user") at = i; });
    rows.splice(at + 1, 0, { ext: true, key: "ext-" + (delivery.id || delivery.started) });
  }
  const lastIsUser = msgs && msgs.length && msgs[msgs.length - 1].sender === "user";
  const agentParts = isArena && !isPrimary;
  const lastUserId = (() => { const u = (msgs || []).filter((m) => m.sender === "user").pop(); return u ? String(u.id) : "0"; })();
  const liveParts = turn.live && turn.live.parts;
  const showTurn = !agentParts && (working || (lastIsUser && (turn.steps || []).length));
  const pcSteps = (turn.steps || []).filter((x) => x.pc);
  const partsFor = (mid) => {
    const k = String(mid);
    const index = (msgs || []).findIndex((m) => String(m.id) === k);
    const following = (msgs || []).slice(index + 1);
    const nextUser = following.findIndex((m) => m.sender === "user");
    const replies = (nextUser < 0 ? following : following.slice(0, nextUser)).filter((m) => m.sender === "ai");
    const finalText = replies.length ? replies[replies.length - 1].text : "";
    if (k === lastUserId && liveParts && (working || liveParts.length)) return { parts: working ? liveParts : withoutFinalReply(liveParts, finalText), working, cur: true };
    const tt = turns[k]; return tt ? { parts: withoutFinalReply(tt.parts, finalText), working: false, cur: k === lastUserId } : null;
  };
  const queue = ((state.bridge && state.bridge.arena && aid && state.bridge.arena[aid]) || {}).queue || [];
  const hasUserMsg = (msgs || []).some((m) => m.sender === "user");
  const arenaPanel = isArena && (hasUserMsg || linked);
  const answerQ = async (q, txt) => { await POST(`/api/questions/${q.id}/answer`, { text: txt }); refresh(); };
  const extendQ = async (q, sec) => { await POST(`/api/questions/${q.id}/extend`, { seconds: sec }); refresh(); toast(t("Додано ще {n} хв", { n: Math.round(sec / 60) }), "ok"); };
  return html`<div class=${"chat-shell" + (panel && !isPrimary ? " with-panel" : "")}>
    <div class="chat-wrap" onDragOver=${(e) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); setDrag(true); } }}
      onDragLeave=${(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setDrag(false); }}
      onDrop=${(e) => { e.preventDefault(); setDrag(false); if (!e.dataTransfer.files?.length)return; if (!sideT && !isPrimary) filePathUnavailable(); else toast(t("Цей режим підтримує лише текст. Приберіть вкладення."), "warn"); }}>
    <div class="topbar">
      <span class=${"dot " + st[0]}></span>
      <div class="chat-titles grow">
        <div class="title ellipsis">${chat.name}</div>
        <div class="subtitle"><${BrandIcon} ...${engineBrand(chat.engine, models)} size=${13} /><span class="ellipsis">${engineName(chat.engine, models, chat.provider_opts)} · ${st[1]}${ctxWindow ? " · " + ctxWindow : ""}</span></div>
      </div>
      <${ChatRunControl} chat=${chat} onSaved=${refresh}/>
      ${chat.plan_progress && html`<div class="plan-pill" role="button" tabIndex="0" aria-label=${t("Показати план")} onClick=${jumpToPlan} onKeyDown=${(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); jumpToPlan(); } }}>
        <${Icon} name="list-checks" size=${13} /><span>${chat.plan_progress.done}/${chat.plan_progress.total}</span><span class="pp-bar"><i style=${{ width: (100 * chat.plan_progress.done) / chat.plan_progress.total + "%" }}></i></span></div>`}
      ${isArena&&html`<${ModelHint} id=${id}/>`}
      <button class="code-chip" onClick=${() => copy(chat.code, t("Код чату скопійовано"))}>${chat.code}</button>
      ${chat.wb_session && moduleProfile?.installMode==="legacy" ? html`<button class="btn sm ${chat.wb_pending ? "accent" : "ghost"}" title=${t("Дописати нові повідомлення в сесію WorkBuddy (WorkBuddy має бути закритий)")} onClick=${async () => {
        try {
          const r = await POST(`/api/wb/chats/${encodeURIComponent(chat.wb_session)}/writeback`, { chat: chat.id });
          toast(r.appended ? t("Записано у WorkBuddy: {n} повідомлень", { n: r.appended }) : (r.message || t("Нових повідомлень немає")), "ok");
          try { await load(); } catch (err) { /* оновлення стану синхронізації */ }
        } catch (e) { toast(String((e && e.detail) || (e && e.message) || e), "warn", 9000); }
      }}><${Icon} name="arrow-up-right" size=${14} />${t("У WorkBuddy")}${chat.wb_pending ? " (" + chat.wb_pending + ")" : ""}</button>` : null}
      ${isArena && linked ? html`<button class="icon-btn" aria-label=${t("Відкрити вкладку arena.ai")} title=${t("Відкрити цей чат на arena.ai")} onClick=${() => POST(`/api/chats/${id}/open`).then(() => toast(t("Відкриваю вкладку arena.ai"), "ok"))}><${Icon} name="external-link" size=${17} /></button>` : null}
      ${!panel && !isPrimary ? html`<button class="icon-btn" aria-label=${t("Показати панель роботи агента")} title=${t("Робота агента")} onClick=${() => togglePanel(true)}><${Icon} name="panel-right" size=${17} /></button>` : null}
      <button class="icon-btn" aria-label=${t("Ще…")} onClick=${menu}><${Icon} name="ellipsis" size=${17} /></button>
    </div>
    ${fv ? html`<${FileView} fv=${fv} onClose=${() => setFv(null)} />` : null}
    <div class="messages" ref=${box} onScroll=${onScroll} style=${fv ? { display: "none" } : null}>
      <div class="messages-inner">
        ${historyError && html`<div class="conn-warn" role="alert">
          ${msgs?.length ? t("Не вдалося оновити повідомлення. Показано попередню версію.") : t("Не вдалося завантажити повідомлення.")}
          <button class="btn sm" onClick=${load}>${t("Спробувати знову")}</button>
        </div>`}
        ${!historyError && msgs && !msgs.length && !linked && isArena && !isPrimary && html`<div class="invite-card"><div class="card pad glow">
          <div class="row" style="margin-bottom:12px"><${BrandIcon} provider="arena" size=${34} />
            <div><b style="font-size:16px">${t("Підключіть агента до цього чату")}</b><div class="muted" style="font-size:12.5px">${t("Агент працюватиме з вашими папками, а ви бачитимете все наживо")}</div></div></div>
          <ol class="steps-ol"><li>${t("Натисніть «Відкрити агента» — розширення відкриє arena.ai і вставить запрошення.")}</li>
            <li>${t("Або скопіюйте запрошення і вставте в новий чат arena.ai у режимі Agent.")}</li><li>${t("Агент підключиться сам, а його відповіді зʼявлятимуться тут.")}</li></ol>
          <div class="row" style="margin-top:14px"><button class="btn accent" onClick=${async () => { await POST(`/api/v5/chats/${id}/launch`); toast(t("Розширення відкриває arena.ai…"), "ok"); }}><${Icon} name="rocket" />${t("Відкрити агента")}</button>
            <button class="btn" onClick=${() => openModal(() => html`<${InviteModal} chat=${chat} />`)}><${Icon} name="copy" />${t("Запрошення")}</button></div></div></div>`}
        ${!historyError && msgs && !msgs.length && !isArena && !isPrimary && html`<div class="chat-empty"><${BrandIcon} ...${engineBrand(chat.engine, models)} size=${34} />
          <b>${engineName(chat.engine, models, chat.provider_opts)}</b><span>${chat.agent_mode === false ? t("Простий чат з моделлю — без доступу до ваших папок.") : t("Агент на ПК: працює з вибраними папками за рівнем доступу цього чату.")}</span></div>`}
        ${sideT ? (sideCur ? html`<${SideThread} s=${sideCur} onClose=${() => setSideT(null)} onDelete=${() => setSideT(null)} />`
          : html`<div class="side-thread"><div class="st-head"><button class="icon-btn sm" aria-label=${t("До агента")} onClick=${() => setSideT(null)}><${Icon} name="arrow-left" size=${15} /></button>
              <${BrandIcon} ...${sideT.kind === "site" ? { provider: sideT.provider } : sideT.org ? { org: sideT.org, name: sideT.name } : { provider: "arena" }} size=${18} />
              <div class="grow"><b>${sideT.name}</b><div class="muted" style="font-size:11.5px">${t("нова розмова · агент працює далі · збережеться в папці агента")}</div></div></div>
            <div class="chat-empty" style="padding-top:30px"><span>${t("Напишіть повідомлення — його отримає {n}, а не агент.", { n: sideT.name })}</span></div></div>`)
        : isPrimary ? html`<${PrimaryView} chat=${chat} />` : rows.map((r) => {
          if (r.sep) return html`<div class="day-sep" key=${r.key}><span>${r.sep}</span></div>`;
          if (r.ext) return html`<${ExtSteps} key=${r.key} d=${delivery} onRetry=${delivery && delivery.type === "new_agent" ? () => POST(`/api/v5/chats/${id}/launch`).then(() => toast(t("Розширення пробує ще раз…"), "ok")) : null} />`;
          if (!r.m) return html`<${AgentTurn} key=${r.key} message=${r.turn} live=${r.live} starting=${r.starting} replies=${r.replies} />`;
          const msg = html`<${Message} m=${r.m} chat=${chat} byId=${byId} onQuote=${startQuote} onJump=${jumpTo} models=${models} key=${r.key} />`;
          if (mirror || !agentParts || r.m.sender !== "user") return msg;
          const pp = partsFor(r.m.id);
          if (!pp && !(String(r.m.id) === lastUserId && working)) return msg;
          return html`${msg}<${Parts} key=${"p" + r.key} parts=${pp ? pp.parts : []} working=${pp ? pp.working : working} collapsed=${!(pp ? pp.working : working)} started=${r.m.ts} pc=${pp && pp.cur ? pcSteps : []} />`;
        })}
        ${sideT ? null : html`
        ${showTurn && !mirror ? html`<${TurnBlock} turn=${turn} working=${working} chat=${chat} />` : null}
        ${chat.progress && chat.progress.active && !working && !showTurn && !mirror ? html`<div class="typing-row"><span class="ring-loader" style="width:14px;height:14px"></span><span class="shiny">${chat.progress.text}</span></div>` : null}
        ${qs.length > 0 && html`<${QuestionCard} q=${qs[0]} total=${qs.length} onAnswer=${answerQ} onExtend=${extendQ} key=${qs[0].id} />`}`}
      </div>
    </div>
    ${!atBottom && html`<button class="scroll-down" aria-label=${t("До нових")} onClick=${() => { box.current.scrollTop = box.current.scrollHeight; }}><${Icon} name="arrow-down" size=${16} /></button>`}
    <div class="composer"><${CurrentCliRun} chatId=${id} provider=${chat.engine?.provider}/><${MessageQueue} items=${queue.map((x) => ({ id: x.id, text: (x.text || "").replace(/⟦hub[\s\S]*?⟦\/hub[^⟧]*⟧/g, "").trim() || t("📎 файли") }))} onRemove=${(x) => POST(`/api/ext2/queue/${aid}/${x.id}`, { delete: true }).then(refresh)} />
    ${!linked && isArena && !isPrimary && !sideT && !delivery && html`<div class="connect-banner">
      <span class="cb-ic"><${Icon} name="link" size=${16} /></span>
      <div class="cb-body"><b>${t("Чат не підключений до arena.ai")}</b><span>${t("Повідомлення не дійдуть, поки агент не підключиться")}</span></div>
      <button class="btn sm accent" onClick=${async () => { await POST(`/api/v5/chats/${id}/launch`); toast(t("Розширення відкриває arena.ai…"), "ok"); }}><${Icon} name="rocket" size=${14} />${t("Підключити")}</button>
    </div>`}
    ${siteAsk ? html`<${SiteActions} chat=${chat} actions=${ar.actions} />` : html`<div class=${cx("border-glow", working && "busy")} ref=${glow}><span class="bg-edge" aria-hidden="true"></span><span class="bg-ring" aria-hidden="true"></span><div class="prompt-tray border-glow-tray"><div class="prompt-card">
      ${drag && html`<div class="drop-overlay"><div class="row"><${Icon} name="cloud-upload" size=${20} />${t("Відпустіть — файли підуть агенту")}</div></div>`}
      ${(files.length > 0 || uploading > 0) && html`<div class="att-row">${files.map((f, i) => html`<${Att} a=${f} key=${f.path} onRemove=${() => setFiles(items=>items.filter(item=>item!==f))} />`)}
        ${uploading > 0 && html`<div class="att"><div class="ic"><span class="ring-loader" style="width:14px;height:14px"></span></div><span class="muted">${t("завантажую…")}</span></div>`}</div>`}
      ${quote && html`<div class="quote-preview"><span class="q-bar"></span>
        <span class="q-body"><span class="q-who">${t("Відповідь")} · ${quote.sender === "user" ? t("Ви") : agentLabel(quote.agent_name || chat.agent_name)}</span><span class="q-text">${cleanText(quote.text) || t("📎 вкладення")}</span></span>
        <span class="grow"></span><button class="att-x" aria-label=${t("Скасувати")} onClick=${() => setQuote(null)}><${Icon} name="x" size=${13} /></button></div>`}
      <${InlineEditor} target=${ta} scope=${"chat:"+id} value=${text} onChange=${setText} onSend=${send} disabledRefs=${!!sideT||isPrimary}
        placeholder=${sideT?t("Повідомлення для {n}…",{n:sideT.name}):working?t("Агент працює — повідомлення стане в чергу…"):t("Напишіть повідомлення…")}
        onAnonymousFiles=${(list,deliver)=>!sideT&&!isPrimary&&upload(list,deliver)}/> 
      <div class="prompt-bar">
        <button class="plus-btn" disabled=${!!sideT || isPrimary} aria-label=${t("Прикріпити файли")} onClick=${() => pickReferences(ta)}><${Icon} name="plus" size=${17} /></button>
        <input type="file" multiple hidden ref=${fileInp} onChange=${(e) => { upload([...e.target.files]); e.target.value = ""; }} />
        <span class="grow"></span>
        <${LenCount} n=${text.length} limit=${limit} />
        ${sideT ? null : chips.pill}
        ${mirror && ar && ar.running && !sideT ? html`<button class="icon-btn" aria-label=${t("Зупинити агента")} title=${t("Зупинити агента на arena.ai")} onClick=${() => POST(`/api/v5/chats/${id}/arena/stop`).then(() => toast(t("Зупиняю агента…"), "info"))}><${Icon} name="square" size=${15} /></button>` : null}
        <${ChatSend} disabled=${sending || uploading > 0 || overLimit || (!text.trim() && (sideT || isPrimary || !files.length))} busy=${sending} onSend=${send}/> 
      </div></div>
      ${isPrimary || sideT ? null : html`<div class="prompt-strip">
        ${!isPrimary&&chat.engine?.provider==="workbuddy"&&chat.agent_mode!==false&&chat.provider_opts?.cwd&&html`<${WorkspaceMemory} folder=${{name:folderNames[0]||String(chat.provider_opts.cwd).split(/[\\/]/).pop(),path:chat.provider_opts.cwd}} initial=${chat.provider_opts?.cli_overrides||{}} onApply=${async (patch,guard)=>{if(await patchConversation(id,patch,guard))await refresh()}}/>`}
        ${!isPrimary && chat.agent_mode !== false ? html`<button class=${cx("strip-btn", folderNames.length && "on")} onClick=${folderMenu}><${Icon} name=${folderNames.length ? "folder-open" : "folder"} size=${14} /><span>${folderNames.length ? folderNames[0] + (folderNames.length > 1 ? " +" + (folderNames.length - 1) : "") : t("Робоча папка")}</span><${Icon} name="chevron-up" size=${12} class="chev" /></button>` : null}
        <span class="grow"></span>
        ${lastUsage && html`<${ContextPill} u=${lastUsage} msgs=${msgs} />`}
      </div>`}
    </div></div>`}</div>
    </div>
    ${panel && !isPrimary && html`<${SidePanel} chat=${chat} live=${live} reload=${reloadLive} onClose=${() => togglePanel(false)} arena=${isArena}
      sideItems=${sideItems} openSide=${openSide} curSide=${sideCur && sideCur.id} generating=${working} />`}
  </div>`;
}
