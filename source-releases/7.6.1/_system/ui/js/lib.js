// AI Sync Hub 5 — спільні утиліти інтерфейсу
import { h, render, Fragment } from "../vendor/preact.module.js";
import { useState, useEffect, useRef, useMemo, useCallback, useLayoutEffect } from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import { ICONS } from "./icons.js";
import { BRANDS, brandKey } from "./brands.js";
import { t, dateLocale } from "./i18n.js";
import { ARENA_LOGO } from "./arena_icons.js";
import { applyTheme, requestTheme, synchronizeTheme, normalizeTheme, nextThemeToggle } from "./theme.js";
export {nextThemeToggle};
export { applyTheme };

export const html = htm.bind(h);
export { h, render, Fragment, useState, useEffect, useRef, useMemo, useCallback, useLayoutEffect };

// ── ключ доступу ──────────────────────────────────────────────────────────
function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* ignore */ } }
export const prefs = {
  get(k, d) { const v = lsGet("hub5:" + k); if (v === null) return d; try { return JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { lsSet("hub5:" + k, JSON.stringify(v)); },
};
// 5.4: тема програми (фон) і акцентний колір — окремо. За замовчуванням: проста біла тема + голубий акцент
export const ACCENTS = [
  { id: "blue", name: "Голубий", color: "#2563eb" },
  { id: "sky", name: "Небесний", color: "#0284c7" },
  { id: "violet", name: "Фіолетовий", color: "#7c3aed" },
  { id: "green", name: "Зелений", color: "#16a34a" },
  { id: "teal", name: "Бірюзовий", color: "#0d9488" },
  { id: "orange", name: "Помаранчевий", color: "#ea580c" },
  { id: "pink", name: "Рожевий", color: "#db2777" },
  { id: "red", name: "Червоний", color: "#dc2626" },
  { id: "lagoon", name: "Лагуна", color: "linear-gradient(110deg,#184bdb,#0aaeb0)" },
  { id: "tangerine", name: "Мандарин", color: "linear-gradient(110deg,#cd2554,#f8950d)" },
  { id: "polar", name: "Полярне сяйво", color: "linear-gradient(110deg,#6331d9,#2075ed,#04b99b)" },
  { id: "orchard", name: "Зелений сад", color: "linear-gradient(110deg,#007863,#87c10f)" },
  { id: "peony", name: "Півонія", color: "linear-gradient(110deg,#8820ab,#ec3878)" },
  { id: "mono", name: "Графітовий", color: "#18181b" },
];
export const THEMES = [
  { id: "light", name: "Біла", bg: "#ffffff", side: "#f4f4f5", ink: "#e4e4e7" },
  { id: "warm", name: "Тепла", bg: "#fbfaf7", side: "#f0ede6", ink: "#e6e1d6" },
  { id: "graphite", name: "Графіт", bg: "#222327", side: "#17181b", ink: "#3a3b40" },
  { id: "dark", name: "Темна", bg: "#141416", side: "#0b0b0c", ink: "#2a2a2e" },
  { id: "system", name: "Як у системі", bg: "linear-gradient(135deg,#ffffff 50%,#141416 50%)", side: "#d4d4d8", ink: "#a1a1aa" },
];
const ACCENT_NAMES = ACCENTS.map((a) => a.id);
const LEGACY = { ocean: "blue", emerald: "green", sunset: "orange", rose: "pink", aurora: "violet" };
let autoPick = null;
export function applyAccent(value) {
  value = LEGACY[value] || value || "blue";
  let accent = value;
  if (value === "auto") {
    if (!autoPick) { try { autoPick = sessionStorage.getItem("hub5:auto-accent"); } catch (e) { /* ignore */ } }
    if (!autoPick || !ACCENT_NAMES.includes(autoPick)) {
      autoPick = ACCENT_NAMES[Math.floor(Math.random() * (ACCENT_NAMES.length - 1))];
      try { sessionStorage.setItem("hub5:auto-accent", autoPick); } catch (e) { /* ignore */ }
    }
    accent = autoPick;
  }
  if (!ACCENT_NAMES.includes(accent)) { accent = "blue"; value = "blue"; }
  if (document.documentElement.dataset.accent !== accent) {
    document.documentElement.dataset.accent = accent;
    window.dispatchEvent(new Event("hub-accent"));
  }
  return value;
}

export { startFx } from "./effects.js";

const qs = new URLSearchParams(location.search);
export const KEY = qs.get("k") || lsGet("hub5:key") || "";
if (qs.get("k")) { lsSet("hub5:key", qs.get("k")); history.replaceState(null, "", location.pathname + (qs.get("settingsWindow")==="1"?"?settingsWindow=1":"") + location.hash); }

export async function api(method, path, body, opts = {}) {
  const headers = { "X-Hub-Key": KEY };
  let payload;
  if (body instanceof FormData) payload = body;
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  // Opt in only for reads that have a safe manual retry. Never retry a write.
  const controller = opts.timeout ? new AbortController() : null;
  const timeout = controller && setTimeout(() => controller.abort(), opts.timeout);
  let data = null, r, txt;
  try {
    r = await fetch(path, { method, headers, body: payload, cache: "no-store", keepalive: opts.keepalive===true && method==="POST" && path==="/api/wb/cli/terminal" && body?.op==="close", signal: controller?.signal });
    txt = await r.text();
  } catch (e) {
    if (!opts.quiet) toast(t("Немає звʼязку з хабом"), "bad");
    throw e;
  } finally { if (controller) clearTimeout(timeout); }
  try { data = txt ? JSON.parse(txt) : {}; } catch (e) { data = { detail: txt }; }
  if (!r.ok) {
    let msg = data && data.detail;
    if (msg && typeof msg === "object") msg = msg.error || JSON.stringify(msg);
    if (typeof msg === "string") msg = t(msg);
    const e = new Error(msg || `HTTP ${r.status}`);
    e.status = r.status;
    if (!opts.quiet) toast(msg || t("Помилка {code}", { code: r.status }), "bad");
    throw e;
  }
  return data;
}
export const GET = (p, o) => api("GET", p, undefined, o);
export const POST = (p, b, o) => api("POST", p, b ?? {}, o);

// A single queue for Settings and the sidebar. A rejected write is shown by
// api(), never committed to localStorage, and cannot stall later selections.
let settingsQueue = Promise.resolve();
export function saveSetting(key, value, onSaved) {
  settingsQueue = settingsQueue.then(async () => {
    try {
      await POST("/api/v5/settings", { [key]: value });
      onSaved?.();
      await refresh();
      return true;
    } catch { return false; }
  });
  return settingsQueue;
}

export function chooseTheme(mode){
  requestTheme(mode, value=>saveSetting("theme",value),value=>prefs.set("theme54",value));
}
export function acceptThemeFromConfig(mode,opts){
  if(synchronizeTheme(mode,opts))prefs.set("theme54",normalizeTheme(mode));
}

// ── глобальний стан ───────────────────────────────────────────────────────
const subs = new Set();
export const store = { state: null, loading: true, error: "", events: [] };
export function useStore() {
  const [, set] = useState(0);
  // A fast first refresh can finish before passive effects, leaving the boot screen stuck.
  // Subscribe during commit; only Set.add happens synchronously, never network work.
  useLayoutEffect(() => {
    const onChange = () => set((x) => x + 1);
    subs.add(onChange);
    return () => subs.delete(onChange);
  }, []);
  return store;
}
function notify() { subs.forEach((f) => { try { f(); } catch (e) { /* ignore */ } }); }
let refreshTimer = null, refreshing = null, queued = null;
export function refresh() {
  // Concurrent callers wait for the follow-up snapshot, not the older in-flight GET.
  if (refreshing) {
    if (!queued) queued = refreshing.then(() => { queued = null; return refresh(); });
    return queued;
  }
  refreshing = (async () => {
    try {
      const next = await GET("/api/v5/ui/state", { quiet: true, timeout: 12000 });
      if (!next || !Array.isArray(next.chats)) throw new Error(t("Не вдалося завантажити сторінку"));
      store.state = next;
      store.error = "";
    } catch (e) { store.error = e.status === 401 ? "auth" : (e.message || "offline"); }
    finally { store.loading = false; refreshing = null; notify(); }
  })();
  return refreshing;
}
let lastRefresh = 0;
export function refreshSoon(ms = 250) {
  if (refreshTimer) return;                      // уже заплановано — нова подія приєднається до того ж оновлення
  const wait = Math.max(ms, 700 - (Date.now() - lastRefresh));
  refreshTimer = setTimeout(() => { refreshTimer = null; lastRefresh = Date.now(); refresh(); }, wait);
}

const evListeners = new Set();
const QUIET = new Set(["diag", "live", "steps", "change", "ui", "storage"]);
export function onEvent(fn) { evListeners.add(fn); return () => evListeners.delete(fn); }
// EventSource cannot send X-Hub-Key. A fetch stream keeps credentials out of URLs.
let stopEvents = null;
function dispatchEventData(data) {
  let d; try { d = JSON.parse(data); } catch (e) { return; }
  if (!d || typeof d.kind !== "string") return;
  store.events.unshift(d); store.events = store.events.slice(0, 200);
  evListeners.forEach((f) => { try { f(d); } catch (e) { /* ignore */ } });
  // 7.0: повний стан програми перечитуємо лише тоді, коли справді змінився список (чати, команда, питання, дозволи).
  // Живий хід агента, кроки, журнал, файли — йдуть окремими подіями до тих, хто їх показує; без перемальовування всього вікна.
  if (QUIET.has(d.kind)) return;
  if (d.kind === "bridge" && !/^(linked|health|queue|delivery|organize)$/.test((d.data && d.data.kind) || "")) return;
  if (d.kind === "log" && !/approval|chats|crew/.test((d.data && d.data.kind) || "")) return;
  refreshSoon(d.kind === "log" ? 800 : 350);
}

export function startEvents() {
  if (stopEvents) return stopEvents;
  let stopped = false, denied = false, active = null, retry = 0, delay = 2000;
  const visible = () => !stopped && !document.hidden && !!KEY && !denied;
  const pause = () => {
    clearTimeout(retry); retry = 0;
    if (active) active.abort();
    active = null;
  };
  const connect = async () => {
    if (!visible() || active || retry) return;
    const controller = active = new AbortController();
    let reader, idle;
    const keepAlive = () => {
      clearTimeout(idle);
      idle = setTimeout(() => controller.abort(), 45000);
    };
    try {
      keepAlive();
      const response = await fetch("/api/v5/events", {
        headers: { "X-Hub-Key": KEY, Accept: "text/event-stream" },
        signal: controller.signal, cache: "no-store", redirect: "error", referrerPolicy: "no-referrer",
      });
      if (controller !== active) return;
      if (response.status === 401 || response.status === 403) { denied = true; return; }
      if (!response.ok || !response.body || !response.headers.get("content-type")?.startsWith("text/event-stream")) return;
      reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (active === controller && visible()) {
        const chunk = await reader.read();
        if (chunk.done || active !== controller || controller.signal.aborted) break;
        keepAlive();
        delay = 2000;
        buffer += decoder.decode(chunk.value, { stream: true });
        const frames = buffer.split(/\r?\n\r?\n/);
        buffer = frames.pop();
        if (buffer.length > 4 * 1024 * 1024) break;
        for (const frame of frames) {
          const lines = frame.split(/\r?\n/).filter((line) => line.startsWith("data:"));
          if (lines.length) dispatchEventData(lines.map((line) => line.slice(5).replace(/^ /, "")).join("\n"));
        }
      }
    } catch { /* Network loss and visibility changes are handled by the same cleanup. */ }
    finally {
      clearTimeout(idle);
      if (reader) { try { await reader.cancel(); } catch { /* already closed */ } }
      if (active === controller) {
        active = null;
        if (visible()) {
          retry = setTimeout(() => { retry = 0; connect(); }, delay);
          delay = Math.min(delay * 2, 20000);
        }
      }
    }
  };
  const resume = () => {
    if (!visible()) { pause(); return; }
    if (!active && !retry) { refreshSoon(0); connect(); }
  };
  document.addEventListener("visibilitychange", resume);
  window.addEventListener("pagehide", pause);
  window.addEventListener("pageshow", resume);
  const fallback = setInterval(() => { if (visible()) refresh(); }, 30000);
  stopEvents = () => {
    if (stopped) return;
    stopped = true;
    pause(); clearInterval(fallback);
    document.removeEventListener("visibilitychange", resume);
    window.removeEventListener("pagehide", pause);
    window.removeEventListener("pageshow", resume);
    stopEvents = null;
  };
  connect();
  return stopEvents;
}

// ── іконки ────────────────────────────────────────────────────────────────
export function Icon({ name, size = 16, stroke = 1.9, class: cls = "", style }) {
  const inner = ICONS[name] || ICONS["circle-dot"] || "";
  return html`<svg data-hub-icon=${name} aria-hidden="true" focusable="false" class=${"icon " + cls} style=${style} width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width=${stroke} stroke-linecap="round" stroke-linejoin="round" dangerouslySetInnerHTML=${{ __html: inner }}></svg>`;
}

// справжні логотипи сервісів ШІ (якщо логотипа немає — плитка з літерою)
export function BrandIcon({ org, name, size = 18, provider }) {
  if(provider==="workbuddy"||provider==="codebuddy")return html`<${Icon} name="square-terminal" size=${size} class="brand-ic"/>`;
  const key = provider === "arena" ? "" : brandKey(provider === "aistudio" ? "gemini" : provider === "google" ? "googleg" : org || provider, name);
  const svg = key && BRANDS[key];
  if (svg) return html`<span class="brand-ic" style=${{ width: size + "px", height: size + "px" }} dangerouslySetInnerHTML=${{ __html: svg }}></span>`;
  if (provider === "arena" || /^max$/i.test(String(name || "")) || org === "boss-bandit")
    return html`<span class="brand-ic arena" style=${{ width: size + "px", height: size + "px" }} dangerouslySetInnerHTML=${{ __html: ARENA_LOGO }}></span>`;
  return html`<${Icon} name=${!name||provider==="manual"?"message-circle":"box"} size=${size} class="brand-ic neutral-brand"/>`;
}

// ── форматування ──────────────────────────────────────────────────────────
export function ago(ts) {
  if (!ts) return "—";
  const t0 = typeof ts === "number" ? ts * (ts < 2e10 ? 1000 : 1) : Date.parse(String(ts).replace(" ", "T"));
  const s = Math.max(0, (Date.now() - t0) / 1000);
  if (s < 45) return t("щойно");
  if (s < 3600) return t("{n} хв тому", { n: Math.round(s / 60) });
  if (s < 86400) return t("{n} год тому", { n: Math.round(s / 3600) });
  return t("{n} д тому", { n: Math.round(s / 86400) });
}
export function clock(ts) {
  if (!ts) return "";
  const d = typeof ts === "number" ? new Date(ts * (ts < 2e10 ? 1000 : 1)) : new Date(String(ts).replace(" ", "T"));
  return d.toLocaleTimeString(dateLocale(), { hour: "2-digit", minute: "2-digit" });
}
export function dayTime(ts) {
  if (!ts) return "";
  const d = typeof ts === "number" ? new Date(ts * (ts < 2e10 ? 1000 : 1)) : new Date(String(ts).replace(" ", "T"));
  const today = new Date();
  if (d.toDateString() === today.toDateString()) return clock(ts);
  return d.toLocaleDateString(dateLocale(), { day: "2-digit", month: "short" });
}
export function size(n) {
  n = Number(n || 0);
  const u = [t("Б"), t("КБ"), t("МБ"), t("ГБ")]; let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n >= 10 || i === 0 ? Math.round(n) : n.toFixed(1)} ${u[i]}`;
}
export function plural(n, one, few, many) {
  const a = Math.abs(n) % 100, b = a % 10;
  return `${n} ${t(a > 10 && a < 20 ? many : b === 1 ? one : b >= 2 && b <= 4 ? few : many)}`;
}
export function greeting() {
  const hr = new Date().getHours();
  return t(hr < 5 ? "Доброї ночі" : hr < 12 ? "Доброго ранку" : hr < 18 ? "Доброго дня" : "Доброго вечора");
}
/** Агент може назвати себе будь-як — чужі бренди в інтерфейсі не показуємо. */
const FOREIGN_AGENTS = /^(chatgpt|gpt-?\d*|openai|assistant|ai|ші|ии|ии-?агент)$/i;
export function agentLabel(name) {
  const s = String(name || "").trim();
  if (!s || FOREIGN_AGENTS.test(s)) return t("Агент");
  return s;
}
export const cx = (...a) => a.filter(Boolean).join(" ");
export async function copy(text, msg) {
  try { await navigator.clipboard.writeText(text); } catch (e) {
    const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select();
    try { document.execCommand("copy"); } catch (e2) { /* ignore */ } ta.remove();
  }
  toast(msg || t("Скопійовано"), "ok");
}
const PALETTE = ["#6d5dfc", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444", "#ec4899", "#8b5cf6", "#14b8a6", "#f97316", "#3b82f6"];
export function colorFor(s) { let h = 0; for (const c of String(s || "")) h = (h * 31 + c.charCodeAt(0)) >>> 0; return PALETTE[h % PALETTE.length]; }

// ── markdown (безпечний, без сторонніх бібліотек) ─────────────────────────
function esc(s) { return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }
function inline(s) {
  s = esc(s);
  s = s.replace(/`([^`]+)`/g, (_, c) => `<code>${c}</code>`);
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>").replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
  // 5.5 (Kokonut ai-citations): короткі посилання-цитати й голі адреси — акуратні «чипи» з логотипом сайту й підказкою
  const host = (u) => { try { return new URL(u.replace(/&amp;/g, "&")).hostname.replace(/^www\./, ""); } catch (e) { return ""; } };
  const chip = (u, title) => { const h = host(u); return h ? `<a class="cite" href="${u}" target="_blank" rel="noopener" data-title="${title ? title + " · " : ""}${h}"><img src="https://www.google.com/s2/favicons?sz=32&domain=${h}" alt="">${h.split(".").slice(-2, -1)[0] || h}</a>` : `<a href="${u}" target="_blank" rel="noopener">${u}</a>`; };
  s = s.replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, (_, txt, u) => (/^\[?\d{1,3}\]?$/.test(txt.trim()) || txt.trim() === u ? chip(u, "") : `<a href="${u}" target="_blank" rel="noopener">${txt}</a>`));
  s = s.replace(/(^|[\s>(])(https?:\/\/[^\s<)]+)/g, (_, pre, u) => pre + chip(u.replace(/[.,;:]+$/, ""), ""));
  return s;
}
export function markdown(src) {
  src = String(src || "").replace(/⟦hub[\s\S]*?⟦\/hub[^⟧]*⟧/g, "").replace(/\r\n/g, "\n");
  const lines = src.split("\n"); const out = []; let i = 0; let list = null;
  const closeList = () => { if (list) { out.push(`</${list}>`); list = null; } };
  while (i < lines.length) {
    const ln = lines[i];
    const fence = ln.match(/^```\s*([\w+-]*)/);
    if (fence) {
      closeList(); const lang = fence[1] || t("код"); const buf = []; i++;
      while (i < lines.length && !/^```/.test(lines[i])) { buf.push(lines[i]); i++; }
      i++;
      out.push(`<pre><div class="code-head"><span>${esc(lang)}</span><button class="btn ghost sm" data-copy="1">${esc(t("Копіювати"))}</button></div><code>${esc(buf.join("\n"))}</code></pre>`);
      continue;
    }
    let m;
    if ((m = ln.match(/^(#{1,3})\s+(.*)/))) { closeList(); out.push(`<h${m[1].length}>${inline(m[2])}</h${m[1].length}>`); i++; continue; }
    if ((m = ln.match(/^\s*[-*•]\s+(.*)/))) { if (list !== "ul") { closeList(); out.push("<ul>"); list = "ul"; } out.push(`<li>${inline(m[1])}</li>`); i++; continue; }
    if ((m = ln.match(/^\s*\d+[.)]\s+(.*)/))) { if (list !== "ol") { closeList(); out.push("<ol>"); list = "ol"; } out.push(`<li>${inline(m[1])}</li>`); i++; continue; }
    if ((m = ln.match(/^>\s?(.*)/))) { closeList(); out.push(`<blockquote>${inline(m[1])}</blockquote>`); i++; continue; }
    if (/^\|.*\|\s*$/.test(ln) && i + 1 < lines.length && /^\|[\s:-|]+\|\s*$/.test(lines[i + 1])) {
      closeList(); const row = (r) => r.trim().slice(1, -1).split("|").map((c) => c.trim());
      let t = "<table><tr>" + row(ln).map((c) => `<th>${inline(c)}</th>`).join("") + "</tr>"; i += 2;
      while (i < lines.length && /^\|.*\|\s*$/.test(lines[i])) { t += "<tr>" + row(lines[i]).map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>"; i++; }
      out.push(t + "</table>"); continue;
    }
    if (!ln.trim()) { closeList(); i++; continue; }
    closeList();
    const para = [ln]; i++;
    while (i < lines.length && lines[i].trim() && !/^(```|#{1,3}\s|\s*[-*•]\s|\s*\d+[.)]\s|>)/.test(lines[i])) { para.push(lines[i]); i++; }
    out.push(`<p>${para.map(inline).join("<br>")}</p>`);
  }
  closeList();
  return out.join("");
}
export function Markdown({ text, live }) {
  const ref = useRef(null);
  const onClick = (e) => {
    const b = e.target.closest("[data-copy]");
    if (b) { const code = b.closest("pre").querySelector("code"); copy(code.innerText); }
  };
  return html`<div class=${cx("md", live && "md-live")} ref=${ref} onClick=${onClick} dangerouslySetInnerHTML=${{ __html: markdown(text) }}></div>`;
}

// ── тости ─────────────────────────────────────────────────────────────────
const toastSubs = new Set();
export const toasts = [];
const emitToasts = () => toastSubs.forEach((f) => f());
// 5.9: тост спершу «відʼїжджає» (анімація), а тоді зникає зі списку
export function dismissToast(id) {
  const t = toasts.find((x) => x.id === id);
  if (!t || t.leaving) return;
  t.leaving = true; emitToasts();
  setTimeout(() => { const i = toasts.indexOf(t); if (i >= 0) { toasts.splice(i, 1); emitToasts(); } }, 320);
}
// toast("текст") або toast({ title, text, icon, onClick }, kind, ms)
export function toast(text, kind = "info", ms = 4200) {
  const o = text && typeof text === "object" && !Array.isArray(text) && text.text !== undefined ? text : { text };
  const t = { id: Math.random().toString(36).slice(2), kind, ms, ...o };
  toasts.push(t); emitToasts();
  if (toasts.filter((x) => !x.leaving).length > 4) dismissToast(toasts.find((x) => !x.leaving).id);
  t.timer = setTimeout(() => dismissToast(t.id), ms);
}
export function useToasts() {
  const [, set] = useState(0);
  useEffect(() => { const f = () => set((x) => x + 1); toastSubs.add(f); return () => toastSubs.delete(f); }, []);
  return toasts;
}

// ── модалки та меню ───────────────────────────────────────────────────────
let modalSetter = null, modalDismiss = null, modalSource = null;
function clearModal(restore) {
  const dismiss = modalDismiss, source = modalSource;
  modalDismiss = modalSource = null;
  dismiss?.();
  if (restore && source?.isConnected) requestAnimationFrame(() => {
    if (!modalSource && source.isConnected && document.activeElement === document.body) source.focus();
  });
}
export function openModal(render, onDismiss) {
  if (!modalSetter) { onDismiss?.(); return; }
  clearModal(false);
  modalSource = document.activeElement;
  modalDismiss = onDismiss;
  modalSetter(() => render);
}
export function closeModal() {
  clearModal(true);
  modalSetter?.(null);
}
export function ModalHost() {
  const [m, setM] = useState(null);
  useLayoutEffect(() => {
    modalSetter = setM;
    const k = (e) => { if (e.key === "Escape" && !e.defaultPrevented) closeModal(); };
    window.addEventListener("keydown", k);
    window.addEventListener("hashchange", closeModal);
    return () => {
      modalSetter = null;
      clearModal(false);
      window.removeEventListener("keydown", k);
      window.removeEventListener("hashchange", closeModal);
    };
  }, []);
  if (!m) return null;
  return html`<div class="overlay" onMouseDown=${(e) => { if (e.target === e.currentTarget) closeModal(); }}>${m()}</div>`;
}
export function Modal({ title, icon, children, foot, wide }) {
  return html`<div class=${cx("modal", wide && "wide")}>
    <div class="modal-head">${icon && html`<${Icon} name=${icon} size=${18} />`}<h3 class="grow">${title}</h3>
      <button class="btn ghost sm icon-only" aria-label=${t("Закрити")} onClick=${closeModal}><${Icon} name="x" /></button></div>
    <div class="modal-body">${children}</div>
    ${foot && html`<div class="modal-foot">${foot}</div>`}
  </div>`;
}
export function confirmBox(title, text, okLabel, danger = false) {
  return new Promise((res) => {
    openModal(() => html`<${Modal} title=${title} icon=${danger ? "triangle-alert" : "circle-help"}
      foot=${html`<button class="btn" onClick=${() => { closeModal(); }}>${t("Скасувати")}</button>
        <button class=${cx("btn", danger ? "danger solid" : "primary")} onClick=${() => { res(true); closeModal(); }}>${okLabel || t("Так")}</button>`}>
      <div class="dim">${text}</div></${Modal}>`, () => res(false));
  });
}
export function promptBox(title, label, value = "", placeholder = "") {
  return new Promise((res) => {
    let v = value;
    const done = (ok) => { res(ok ? v : null); closeModal(); };
    openModal(() => html`<${Modal} title=${title} icon="pencil"
      foot=${html`<button class="btn" onClick=${() => done(false)}>${t("Скасувати")}</button><button class="btn primary" onClick=${() => done(true)}>${t("Зберегти")}</button>`}>
      <div class="field"><label>${label}</label><input class="input" autofocus value=${value} placeholder=${placeholder}
        onInput=${(e) => { v = e.target.value; }} onKeyDown=${(e) => { if (e.key === "Enter" && !e.isComposing) done(true); }} /></div></${Modal}>`, () => res(null));
  });
}

// ── меню й списки вибору (гарні, з пошуком, логотипами, перемикачами) ──────
// MenuHost і PopHost мають спільні правила розміщення, фокуса й навігації.
// Прив'язка до нижнього краю зберігає відступ над кнопкою при пошуку.
function useFloatingList(state, box, setState) {
  const dismiss = () => {
    setState(null);
    if (state?.anchor?.isConnected) state.anchor.focus({ preventScroll: true });
  };
  useLayoutEffect(() => {
    const el = box.current;
    if (!el || !state) return;
    const { anchor, r, opts } = state;
    const edge = el.querySelector(".arena-menu") ? 10 : 12, gap = 8;
    const up = r.top - gap - edge, down = innerHeight - r.bottom - gap - edge;
    const preferred = opts.above ? up : down;
    // A collapsed family is short at mount. Reserve space for the first
    // choices so expanding it near the top won't hide them behind the edge.
    const hasFamilies = el.querySelector(".picker-side .fam:not(.open)");
    const needed = Math.max(el.offsetHeight, hasFamilies ? 320 : 0);
    const arena=el.querySelector(".arena-menu");
    // Keep a scrolling multi-select menu anchored over its button.
    const above = opts.above && opts.preferAboveMin && up>=Math.min(opts.preferAboveMin,needed)
      ? true : preferred >= needed - (arena ? 3 : 0) ? !!opts.above : up > down;
    const room = Math.max(1, Math.min(above ? up : down, opts.maxHeight || Infinity));
    const right = opts.align === "right";
    el.style.setProperty("--list-room", Math.floor(room) + "px");
    el.style.setProperty("--origin", (right ? "right " : "left ") + (above ? "bottom" : "top"));
    el.style.setProperty("--enter-y", above ? "3px" : "-3px");
    el.dataset.placement = above ? "above" : "below";
    const x = right ? r.right - el.offsetWidth : r.left;
    el.style.left = Math.max(edge, Math.min(x, innerWidth - el.offsetWidth - edge)) + "px";
    el.style.top = above ? "auto" : r.bottom + gap + "px";
    el.style.bottom = above ? innerHeight - r.top + gap + "px" : "auto";
    if (anchor) {
      anchor.setAttribute("aria-controls", el.id);
      anchor.setAttribute("aria-haspopup", el.getAttribute("role"));
    }
    const first = el.querySelector(".menu-search input, .dr-search input") ||
      el.querySelector(".menu-item.checked:not(.off), button.on:not(:disabled)") ||
      el.querySelector(".menu-item:not(.off), button:not(:disabled)") || el;
    first.focus({ preventScroll: true });
    const selected = el.querySelector(".fam.open .fam-model.on, .st-list button.am-item.on:not(:disabled)");
    if (first !== el) (selected || first).scrollIntoView({ block: "nearest", inline: "nearest" });

    const outside = (event) => {
      if (!el.contains(event.target) && !anchor?.contains(event.target)) setState(null);
    };
    const close = () => setState(null);
    const escape = (event) => {
      if (event.key !== "Escape" || event.isComposing) return;
      event.preventDefault(); event.stopPropagation(); dismiss();
    };
    window.addEventListener("mousedown", outside);
    window.addEventListener("focusin", outside);
    window.addEventListener("blur", close);
    window.addEventListener("resize", close);
    window.addEventListener("keydown", escape, true);
    return () => {
      anchor?.removeAttribute("aria-controls");
      window.removeEventListener("mousedown", outside);
      window.removeEventListener("focusin", outside);
      window.removeEventListener("blur", close);
      window.removeEventListener("resize", close);
      window.removeEventListener("keydown", escape, true);
    };
  }, [state?.key]);
  return dismiss;
}

function listKeys(e) {
  if (e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return;
  const el = e.currentTarget, target = e.target;
  const search = target.matches(".menu-search input, .dr-search input");
  if (target.matches("textarea, input, [contenteditable]") && !search) return;
  if ((e.key === "Enter" || e.key === " ") && target.matches(".menu-item:not(.off)")) {
    // І миша, і клавіатура проходять через ту саму перевірку та зміну перемикача.
    e.preventDefault(); target.click(); return;
  }
  if (search && e.key === "Enter") {
    e.preventDefault();
    el.querySelector(".menu-item:not(.off), .max-row, .fam.open .fam-model, .st-list button.am-item:not(:disabled)")?.click();
    return;
  }
  if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && target.matches(".ps-chip, .dr-tabs button")) {
    const group = target.closest(".st-cats, .ps-chips, .dr-tabs");
    const chips = [...(group?.querySelectorAll("button:not(:disabled)") || [])];
    if (!chips.length) return;
    e.preventDefault();
    const step = e.key === "ArrowRight" ? 1 : -1;
    const chip = chips[(chips.indexOf(target) + step + chips.length) % chips.length];
    chip.focus({ preventScroll: true });
    chip.scrollIntoView({ block: "nearest", inline: "nearest" });
    return;
  }
  const edge = e.key === "Home" || e.key === "End";
  if ((search && edge) || (!edge && e.key !== "ArrowDown" && e.key !== "ArrowUp")) return;
  const rows = [...el.querySelectorAll(
    ".menu-item:not(.off), button.pk-item, button.am-item:not(:disabled), .max-row, .fam-head, .fam.open .fam-model, .st-row button.ps-chip:not(:disabled)"
  )].filter((row) => !(search && target.value.trim() && row.matches(".fam-head")));
  if (!rows.length) return;
  e.preventDefault();
  if (search && !target.value.trim() && !edge) {
    const checked = rows.find((row) => row.matches(".checked, .on"));
    if (checked) {
      checked.focus({ preventScroll: true });
      checked.scrollIntoView({ block: "nearest", inline: "nearest" });
      return;
    }
  }
  const i = rows.indexOf(target.closest(".menu-item") || target);
  const next = e.key === "Home" ? 0 : e.key === "End" ? rows.length - 1 :
    e.key === "ArrowDown" ? (i + 1) % rows.length : (i <= 0 ? rows.length - 1 : i - 1);
  const row = rows[next];
  row.focus({ preventScroll: true });
  row.scrollIntoView({ block: "nearest", inline: "nearest" });
}

let menuSetter = null, menuAnchor = null;
export function openMenu(e, items, opts = {}) {
  e.preventDefault && e.preventDefault(); e.stopPropagation && e.stopPropagation();
  const el = e.currentTarget && e.currentTarget.getBoundingClientRect && e.type !== "contextmenu" ? e.currentTarget : null;
  if (el && menuAnchor === el) { closeMenu(); return; }
  closePop();
  const r = el ? el.getBoundingClientRect() : { left: e.clientX, bottom: e.clientY, right: e.clientX, top: e.clientY };
  menuSetter && menuSetter({ r, anchor: el, items: items.filter(Boolean), opts, key: Math.random() });
}
export function closeMenu() { menuSetter && menuSetter(null); }
function MenuItem({ it, close, bump }) {
  if (it === "-") return html`<div class="menu-sep"></div>`;
  if (it.header) return html`<div class="menu-head">${it.header}${it.headerHint ? html`<span>${it.headerHint}</span>` : null}</div>`;
  const lead = it.node || (it.brand ? html`<${BrandIcon} ...${it.brand} size=${18} />` : it.icon ? html`<${Icon} name=${it.icon} size=${16} />` : null);
  const click = () => {
    if (it.disabled) return;
    if (it.toggle === undefined && !it.keep) close();
    else { if (it.toggle !== undefined) it.toggle = !it.toggle; else it.checked = !it.checked; bump(); }   // меню лишається відкритим — оновлюємо галочку
    it.onClick && it.onClick();
  };
  const role = it.toggle !== undefined || it.checkbox ? "menuitemcheckbox" : it.radio ? "menuitemradio" : "menuitem";
  return html`<div role=${role} aria-disabled=${!!it.disabled} aria-checked=${role === "menuitem" ? null : !!(it.toggle ?? it.checked)}
      tabIndex="-1" class=${cx("menu-item", it.danger && "danger", it.disabled && "off", it.checked && "checked", it.tone && "tone-" + it.tone)}
      onClick=${click}>
    ${lead && html`<span class="mi-lead">${lead}</span>`}
    <span class="grow mi-text"><span class="mi-label">${it.label}</span>${it.sub ? html`<span class="mi-sub" title=${it.sub}>${it.sub}</span>` : null}</span>
    ${(it.badges || []).map((b) => html`<span class="mi-badge">${b}</span>`)}
    ${it.hint ? html`<span class="mi-hint">${it.hint}</span>` : null}
    ${it.action ? html`<button class="mi-act" title=${it.action.title || ""} aria-label=${it.action.title || ""} onClick=${(e) => { e.stopPropagation(); close(); it.action.onClick(); }}><${Icon} name=${it.action.icon || "x"} size=${13} /></button>` : null}
    ${it.toggle !== undefined ? html`<span class=${cx("switch sm", it.toggle && "on")}></span>` : it.radio ? html`<span class=${cx("mi-radio", it.checked && "on")}></span>` : it.checked ? html`<${Icon} name="check" size=${15} class="mi-check" />` : null}
  </div>`;
}
export function MenuHost() {
  const [m, updateM] = useState(null);
  const setM = (v) => { if (menuAnchor) menuAnchor.setAttribute('aria-expanded', 'false'); menuAnchor = v?.anchor || null; if (menuAnchor) menuAnchor.setAttribute('aria-expanded', 'true'); updateM(v); };
  const [q, setQ] = useState("");
  const [, setN] = useState(0);
  const box = useRef(null);
  menuSetter = (v) => { setQ(""); setM(v); };
  const dismiss = useFloatingList(m, box, setM);
  if (!m) return null;
  const tq = q.trim().toLowerCase();
  let items = m.items;
  if (tq) items = items.filter((it) => it !== "-" && !it.header && (String(it.label) + " " + (it.sub || "") + " " + (it.hint || "")).toLowerCase().includes(tq));
  const detailed = m.items.some((it) => it.sub || it.toggle !== undefined || it.radio);
  return html`<div key=${m.key} id="hub-menu" role="menu" aria-label=${m.opts.title || m.anchor?.textContent.trim() || t("Вибір")}
      class=${cx("menu", m.opts.wide && "wide", detailed && "detailed", m.opts.cls)} ref=${box} style=${{ width: m.opts.width ? m.opts.width + "px" : null }}
      onMouseDown=${(e) => e.stopPropagation()} onKeyDown=${listKeys} tabIndex="-1">
    ${m.opts.title && html`<div class="menu-title">${m.opts.title}</div>`}
    ${m.opts.search && html`<div class="menu-search"><${Icon} name="search" size=${15} /><input aria-label=${m.opts.search} placeholder=${m.opts.search} value=${q} onInput=${(e) => { setQ(e.target.value); }} /></div>`}
    <div class="menu-list">
      ${items.map((it, i) => html`<${MenuItem} key=${i} it=${it} version=${it?.checked??it?.toggle} close=${dismiss} bump=${() => setN((x) => x + 1)} />`)}
      ${!items.length && html`<div class="menu-empty">${t("Нічого не знайдено")}</div>`}
    </div>
    ${m.opts.foot && html`<div class="menu-foot">${m.opts.foot}</div>`}
  </div>`;
}
// ── поповер для складних виборів (модель + налаштування сайту) ─────────────
let popSetter = null, popAnchor = null;
export function openPop(e, render, opts = {}) {
  e && e.stopPropagation && e.stopPropagation();
  const el = e && e.currentTarget && e.currentTarget.getBoundingClientRect ? e.currentTarget : null;
  if (el && popAnchor === el) { closePop(); return; }
  closeMenu();
  const r = el ? el.getBoundingClientRect() : { left: innerWidth / 2, right: innerWidth / 2, top: innerHeight / 2, bottom: innerHeight / 2 };
  popSetter && popSetter({ r, anchor: el, render, opts, key: Math.random() });
}
export function closePop() { popSetter && popSetter(null); }
export function PopHost() {
  const [p, updateP] = useState(null);
  const setP = (v) => { if (popAnchor) popAnchor.setAttribute('aria-expanded', 'false'); popAnchor = v?.anchor || null; if (popAnchor) popAnchor.setAttribute('aria-expanded', 'true'); updateP(v); };
  const [, bump] = useState(0);
  const box = useRef(null);
  popSetter = setP;
  const dismiss = useFloatingList(p, box, setP);
  if (!p) return null;
  return html`<div key=${p.key} id="hub-picker" role="dialog" aria-label=${p.anchor?.getAttribute("aria-label") || p.anchor?.textContent.trim() || t("Вибір")}
      class=${cx("pop", p.opts.cls)} ref=${box} onKeyDown=${listKeys} tabIndex="-1" onMouseDown=${(e) => e.stopPropagation()}>
    ${p.render({ close: dismiss, refresh: () => bump((x) => x + 1) })}
  </div>`;
}

// гарний список замість <select>
export function Select({ value, options, onChange, placeholder, icon, search, width }) {
  const cur = options.find((o) => o.value === value);
  const open = (e) => openMenu(e, options.map((o) => ({ label: o.label, sub: o.sub, icon: o.icon, brand: o.brand, node: o.node, disabled: o.disabled,
    checked: o.value === value, onClick: () => onChange(o.value) })), { search: search ? t("Пошук…") : null, width });
  return html`<button type="button" class="select-btn" onClick=${open}>
    ${cur && cur.brand ? html`<${BrandIcon} ...${cur.brand} size=${16} />` : (icon || (cur && cur.icon)) ? html`<${Icon} name=${(cur && cur.icon) || icon} size=${15} />` : null}
    <span class="grow ellipsis">${cur ? cur.label : placeholder || "—"}</span><${Icon} name="chevrons-up-down" size=${14} class="muted" /></button>`;
}

// ── дрібні компоненти ─────────────────────────────────────────────────────
export function Switch({ on, onChange, sm, label }) {
  return html`<button type="button" aria-label=${label || undefined} class=${cx("switch", sm && "sm", on && "on")} onClick=${(e) => { e.stopPropagation(); onChange(!on); }} role="switch" aria-checked=${on}></button>`;
}
// індикатор завантаження: тонке кільце акцентного кольору + «хвиля» по літерах підпису (kokonutui ai-loading)
export function WaveText({ text, class: cls = "" }) {
  return html`<span class=${"wave-text " + cls}>${String(text || "").split("").map((ch, i) => html`<span style=${{ animationDelay: i * 0.05 + "s" }}>${ch}</span>`)}</span>`;
}
export function Loader({ size = 18, label }) {
  return html`<div class="loader-wrap"><span class="ring-loader" style=${{ width: size + "px", height: size + "px" }}></span>${label ? html`<${WaveText} text=${label} />` : null}</div>`;
}
export function Empty({ icon = "inbox", title, text, children }) {
  return html`<div class="empty"><div class="em-icon"><${Icon} name=${icon} size=${24} /></div>
    <div style="font-weight:600;color:var(--text)">${title}</div>${text && html`<div style="max-width:420px">${text}</div>`}${children}</div>`;
}
// Автозбільшення поля вводу.
// Раніше: height="auto" + жорсткий ліміт 240px, хоча CSS задає max-height:220px.
// Через цю розбіжність JS вважав поле вищим, ніж воно є → CSS обрізав → з'являвся
// зайвий повзунок і порожнє місце знизу. Тепер ліміт береться з самого CSS,
// скидання йде через 0px (надійніше за auto), а повзунок ховається, поки текст влізає.
export function useAutosize(ref, value, maxOverride) {
  const fit = () => {
    const el = ref.current;
    if (!el) return;
    const cs = getComputedStyle(el);
    const cap = maxOverride || parseFloat(cs.maxHeight) || 220;
    const min = parseFloat(cs.minHeight) || 26;
    const border = (parseFloat(cs.borderTopWidth) || 0) + (parseFloat(cs.borderBottomWidth) || 0);
    el.style.height = "0px";
    const want = el.scrollHeight + border;
    el.style.height = Math.min(Math.max(want, min), cap) + "px";
    el.style.overflowY = want > cap ? "auto" : "hidden";
  };
  useLayoutEffect(fit, [value]);
  useEffect(() => {            // поле могло домалюватись після першого проходу або змінити ширину (приховане вікно, панель)
    fit();
    const el = ref.current; if (!el || !window.ResizeObserver) return;
    let w = el.clientWidth;
    const ro = new ResizeObserver(() => { if (el.clientWidth !== w) { w = el.clientWidth; fit(); } });
    ro.observe(el); return () => ro.disconnect();
  }, []);
  return fit;
}
export const nav = (path) => {
  if(path==="/settings" && !new URLSearchParams(location.search).has("settingsWindow") && /QtWebEngine/i.test(navigator.userAgent)){
    POST("/api/v5/desktop-action/settings", {}, {quiet:true}).catch(()=>{location.hash="#/settings"});return;
  }
  location.hash = "#" + path;
};
export function useRoute() {
  const [r, set] = useState(location.hash.replace(/^#/, "") || "/");
  useEffect(() => { const f = () => set(location.hash.replace(/^#/, "") || "/"); window.addEventListener("hashchange", f); return () => window.removeEventListener("hashchange", f); }, []);
  return r;
}

// One animation per actual scroll container. A trackpad, horizontal wheel,
// editable field, zoom chord, or reduced-motion client keeps native behavior.
// No proxy scrollbar: all keyboard, touch and focus scrolling remains native.
function softenWheel() {
  const reduced=matchMedia("(prefers-reduced-motion: reduce)");
  const tracks=new Map();
  const stop=()=>{for(const a of tracks.values())cancelAnimationFrame(a.frame);tracks.clear()};
  const native=()=>reduced.matches||document.hidden||document.documentElement.classList.contains("hub-still");
  const ease=(node,a,now)=>{
    const current=node.scrollTop;
    if(!node.isConnected||native()||Math.abs(a.last-current)>1){tracks.delete(node);return}
    const d=a.end-current;
    const delta=Math.max(1,Math.min(48,now-a.time));
    a.time=now;
    const step=d*(1-Math.exp(-delta/50));
    node.scrollTop=Math.abs(d)<1.25||Math.abs(step)<.67?a.end:current+step;
    a.last=node.scrollTop;
    if(Math.abs(a.end-a.last)<.6||a.last===current){tracks.delete(node);return}
    a.frame=requestAnimationFrame(t=>ease(node,a,t));
  };
  const wheel=e=>{
    if(!e.cancelable||e.defaultPrevented||native()||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey||e.deltaX||!e.deltaY||
       (e.deltaMode===0&&(!Number.isInteger(e.deltaY)||Math.abs(e.deltaY)<48))||
       e.target.closest?.("textarea,input,select,[contenteditable=true],.CodeMirror")){stop();return}
    for(const node of e.composedPath()){
      if(!(node instanceof HTMLElement)||node.scrollHeight<=node.clientHeight)continue;
      const style=getComputedStyle(node);
      if(!/auto|scroll/.test(style.overflowY))continue;
      const old=tracks.get(node), current=node.scrollTop,max=node.scrollHeight-node.clientHeight;
      const delta=e.deltaY*(e.deltaMode===1?17:e.deltaMode===2?node.clientHeight:1);
      if((delta<0&&current<.5)||(delta>0&&current>max-.5)){
        if(style.overscrollBehaviorY!=="auto")return;
        continue;
      }
      const now=performance.now();
      const a=old||{last:current,end:current,time:now,frame:0};
      if(delta*(a.end-current)<0||Math.abs(a.last-current)>1)a.end=current;
      a.end=Math.max(0,Math.min(max,a.end+delta));
      e.preventDefault();
      if(!old){tracks.set(node,a);a.frame=requestAnimationFrame(t=>ease(node,a,t))}
      return;
    }
  };
  window.addEventListener("wheel",wheel,{passive:false});
  for(const type of ["pointerdown","keydown","blur","hashchange"])window.addEventListener(type,stop,true);
  document.addEventListener("visibilitychange",stop);
  reduced.addEventListener("change",stop);
}
softenWheel();
