// AI Sync Hub 5 — локалізація інтерфейсу (uk / en) і локальне визначення мови пристрою.
// Ключем у словнику є український текст — так його видно прямо в коді, а пропущений
// переклад ніколи не ламає інтерфейс (просто показується оригінал).
import { useEffect, useState } from "../vendor/hooks.module.js";
import { DICT } from "./lang.js";

const LS_MODE = "hub5:lang";

const read = (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } };
const write = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* ignore */ } };

export const LANGS = [
  { id: "auto", name: "Авто", hint: "За країною або регіоном пристрою" },
  { id: "uk", name: "Українська" },
  { id: "en", name: "English" },
];
export const LANG_NAME = { uk: "Українська", en: "English" };

export function normalizeLang(v) {
  const s = String(v || "").trim().toLowerCase();
  if (s.startsWith("uk")) return "uk";
  if (s.startsWith("en")) return "en";
  return "";
}

let current = "uk";
const subs = new Set();

function readMode() {
  const v = read(LS_MODE);
  if (!v) {const h=document?.documentElement?.dataset?.geoMode;return h==="uk"||h==="en"?h:"auto";}
  let m = v;
  try { const p = JSON.parse(v); if (typeof p === "string") m = p; } catch (e) { /* старий формат */ }
  // Legacy explicit preference: only migrate the language setting.
  if (m === "ru") { write(LS_MODE, "uk"); return "uk"; }
  return ["auto", "uk", "en"].includes(m) ? m : "auto";
}
let mode = readMode();
let explicit = read(LS_MODE) !== null;   // користувач вибрав мову сам

function autoLanguage() {
  const n = typeof document!=="undefined"?document.documentElement.dataset:{};
  const nav = globalThis.navigator || {};
  if (n.geoLookup==="ok" && ["uk","en"].includes(n.geoSuggestion))
    return { lang:n.geoSuggestion, source:"country", lookup:n.geoLookup, native:n.geoNative==="on" };
  if (["uk","en"].includes(n.geoDevice))
    return { lang:n.geoDevice, source:n.geoSource||"region", lookup:n.geoLookup||"none", native:n.geoNative==="on" };
  // Browser-only mode: no external requests. Locale fallback if Windows region
  // isn't available. A region from the primary locale is stronger than language.
  const tag=String(nav.language||nav.languages?.[0]||"").toLowerCase().split("-");
  const lang=tag.slice(1).includes("ua")||tag[0]==="uk" ? "uk" : "en";
  return {lang,source:"locale",lookup:"none",native:false};
}

export function resolveLang(m = mode) {
  if (m === "uk" || m === "en") return m;
  return autoLanguage().lang;
}

const notify = () => subs.forEach((f) => { try { f(); } catch (e) { /* ignore */ } });

export function getLang() { return current; }
export function getLangMode() { return mode; }
export function getDetected() { return autoLanguage(); }

export function applyLang(m, opts = {}) {
  if (m) mode = m === "ru" ? "uk" : ["auto", "uk", "en"].includes(m) ? m : "auto";
  if (opts.save !== false) { write(LS_MODE, mode); explicit = true; }
  current = resolveLang();
  try {
    document.documentElement.lang = current;
    document.documentElement.dataset.lang = current;
  } catch (e) { /* ignore */ }
  notify();
  return current;
}

/** Мова з налаштувань хаба — застосовуємо, лише якщо користувач не вибрав свою. */
export function applyConfigLang(m) {
  if (!m || explicit) return false;
  applyLang(m, { save: false });
  return true;
}

export function hasExplicitLang() { return explicit; }

/** No JS networking: auto uses the native consented hint or the offline device locale. */
export function detectLanguage() {
  if (mode === "auto" && current !== resolveLang()) applyLang(null, { save: false });
}
if(typeof window!=="undefined")window.addEventListener("hub-region-hint",()=>{
  if(!explicit&&["auto","uk","en"].includes(document.documentElement.dataset.geoMode)) mode=document.documentElement.dataset.geoMode;
  applyLang(null,{save:false});
});

export function setLanguage(m) { applyLang(m); }

// ── переклад ──────────────────────────────────────────────────────────────
export function t(key, vars) {
  const e = DICT[key];
  // українська — це сам ключ, тому для неї словник може бути порожній
  let s = !e ? key : current === "uk" ? (e.uk || key) : (e[current] || e.en || key);
  if (vars) s = String(s).replace(/\{(\w+)\}/g, (m, k) => (vars[k] === undefined || vars[k] === null ? m : String(vars[k])));
  return s;
}

/** Локалізований множинний вибір: tPlural(3, "агент", "агенти", "агентів"). */
export function tPlural(n, one, few, many) {
  if (current === "en") return String(n) + " " + t(Math.abs(n) === 1 ? one : many);
  const a = Math.abs(n) % 100, b = a % 10;
  const key = a > 10 && a < 20 ? many : b === 1 ? one : b >= 2 && b <= 4 ? few : many;
  return `${n} ${t(key)}`;
}

export function dateLocale() {
  return current === "en" ? "en-GB" : "uk-UA";
}

export function useLang() {
  const [, set] = useState(0);
  useEffect(() => { const f = () => set((x) => x + 1); subs.add(f); return () => subs.delete(f); }, []);
  return current;
}

// стартове визначення — синхронно, щоб не було миготіння чужою мовою
applyLang(null, { save: false });
