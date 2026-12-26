// 5.5 — компоненти з Kokonut UI та React Bits, перенесені в Preact і підлаштовані під акцентний колір програми.
// ThoughtLine, LatticeLoader, AITextLoading, FuseButton, SwitchButton, GradientText, SplitText, ToolApproval,
// Sources (ai-citations), DiffReview (ai-diff-review), MessageQueue (ai-message-queue), StatusIsland.
import { html, useState, useEffect, useRef, useLayoutEffect, Icon, cx, copy } from "./lib.js";
import { t } from "./i18n.js";
import { ICONS } from "./icons.js";

const fmtDs = ds => ds < 600 ? t("{n} с", {n:(ds/10).toFixed(1)}) : t("{m} хв {s} с", {m:Math.floor(ds/600),s:Math.floor((ds%600)/10)});

// ── ThoughtLine (React Bits): «Думаю…» з блиском і таймером → «Думав 12 с», розгортається ──
export function translateThought(title) {
  const s = String(title || "");
  let m;
  if (/^thinking/i.test(s)) return t("Думаю…");
  if (/^thought$/i.test(s.trim())) return t("Міркування");
  if (/few seconds/i.test(s)) return t("Думав кілька секунд");
  if ((m = s.match(/(\d+)\s*minutes?\s*and\s*(\d+)\s*seconds?/i))) return t("Думав {m} хв {s} с", { m: m[1], s: m[2] });
  if ((m = s.match(/(\d+)\s*minutes?/i))) return t("Думав {m} хв", { m: m[1] });
  if ((m = s.match(/(\d+)\s*seconds?/i))) return t("Думав {s} с", { s: m[1] });
  return s;
}
export function ThoughtLine({ working, title, body, items, startTs, open: openInit }) {
  const [open, setOpen] = useState(!!openInit);
  const timer = useRef(null);
  useLayoutEffect(() => {
    if (!working) return undefined;
    const t0 = startTs ? startTs * 1000 : performance.timeOrigin + performance.now();
    const tick = () => { if (timer.current) timer.current.textContent = fmtDs(Math.max(0, Math.floor((Date.now() - t0) / 100))); };
    tick();
    const id = setInterval(tick, 100);
    return () => clearInterval(id);
  }, [working, startTs]);
  const has = !!(body || (items && items.length));
  const label = working ? (title && !/^thinking/i.test(title) ? translateThought(title) : t("Думаю…")) : translateThought(title || "Thought");
  return html`<div class=${cx("tl", working && "working", open && has && "open")}>
    <button class=${cx("tl-head", has && "can")} onClick=${() => has && setOpen(!open)}>
      <span class="tl-glyph"><${Icon} name="sparkles" size=${14} /></span>
      <span class=${cx("tl-label", working && "shiny-acc")}>${label}</span>
      ${working ? html`<span class="tl-timer" ref=${timer}></span>` : null}
      ${has ? html`<span class="tl-chev"><${Icon} name="chevron-down" size=${13} /></span>` : null}
    </button>
    ${has ? html`<div class="tl-trace"><div>
      ${items && items.length ? html`<div class="tl-steps">${items.map((x, i) => html`<div class="tl-step" key=${i}><span class="tl-mark">${working && i === items.length - 1 ? html`<i class="tl-pulse"></i>` : html`<${Icon} name="check" size=${11} />`}</span><span>${x}</span></div>`)}</div>` : null}
      ${body ? html`<div class="tl-body">${body}</div>` : null}
    </div></div>` : null}
  </div>`;
}

// ── LatticeLoader (React Bits): сітка 3×3, що «бігає» по колу ──────────────
const ORBIT = [0, 1, 2, 7, null, 3, 6, 5, 4];
export function LatticeLoader({ label, status = "working", size = 5, gap = 2, timer = false }) {
  const ref = useRef(null);
  useLayoutEffect(() => {
    if (!timer || status !== "working") return undefined;
    const t0 = Date.now();
    const id = setInterval(() => { if (ref.current) ref.current.textContent = fmtDs(Math.floor((Date.now() - t0) / 100)); }, 100);
    return () => clearInterval(id);
  }, [status, timer]);
  const d = 96 * 1.2;
  return html`<span class=${"lattice " + status} style=${{ "--ll-cell": size + "px", "--ll-gap": gap + "px", "--ll-cycle": Math.round(8 * d) + "ms" }}>
    <span class="ll-grid">${ORBIT.map((u, i) => html`<i key=${i} class=${u == null ? "hole" : ""} style=${u == null ? null : { animationDelay: Math.round(u * d) + "ms" }}></i>`)}</span>
    ${label ? html`<span class="ll-label">${label}</span>` : null}${timer ? html`<span class="ll-timer" ref=${ref}></span>` : null}
  </span>`;
}

// ── AI Text Loading (Kokonut): слова змінюються, літери проявляються й «дихають» хвилею ──
export function AITextLoading({ texts, interval = 1600, class: cls = "" }) {
  const list = texts && texts.length ? texts : [t("Думаю…")];
  const [i, setI] = useState(0);
  useEffect(() => { if (list.length < 2) return undefined; const id = setInterval(() => setI((x) => (x + 1) % list.length), interval); return () => clearInterval(id); }, [list.length, interval]);
  const word = list[i % list.length];
  // Rotating Home hints are readable sentences. Avoid a layer, layout
  // measurement and infinite stagger for every glyph in each new line.
  if (cls === "hint-cycle") return html`<span class="hint-cycle" key=${word}>${word}</span>`;
  return html`<span class=${"ai-tl " + cls} key=${word}>${String(word).split("").map((ch, k) => html`<span style=${{ animationDelay: `${k * 0.018}s, ${k * 0.07}s` }}>${ch === " " ? " " : ch}</span>`)}</span>`;
}

// ── FuseButton (React Bits): дія з «запалом» — кілька секунд можна скасувати ──
export function FuseButton({ label, doneLabel, undoLabel, icon = "trash-2", onCommit, window: win = 4000, danger, sm }) {
  const [phase, setPhase] = useState("idle");
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  const arm = () => {
    if (phase !== "idle") return;
    setPhase("armed");
    timer.current = setTimeout(async () => { setPhase("done"); try { await onCommit(); } finally { setTimeout(() => setPhase("idle"), 1600); } }, win);
  };
  const undo = () => { clearTimeout(timer.current); setPhase("idle"); };
  return html`<span class=${cx("fuse", phase, danger && "danger", sm && "sm")} style=${{ "--fuse-ms": win + "ms" }}>
    <svg class="fuse-rim" preserveAspectRatio="none"><rect x="1" y="1" rx="9" ry="9" pathLength="1" /></svg>
    ${phase === "idle" ? html`<button class="fuse-face" onClick=${arm}><${Icon} name=${icon} size=${14} />${label}</button>`
      : phase === "armed" ? html`<button class="fuse-face" onClick=${undo}><${Icon} name="undo-2" size=${14} />${undoLabel || t("Скасувати")}</button>`
      : html`<span class="fuse-face"><${Icon} name="check" size=${14} />${doneLabel || t("Готово")}</span>`}
  </span>`;
}

// Static action glyphs use the same qualified Lucide dictionary as Icon.
// Existing wrapper classes, dimensions and shared app motion rules are retained.
const motions = new Set(["house", "users-round", "sparkles", "settings", "sun", "moon", "globe", "plus", "arrow-up", "sliders-horizontal", "square-pen", "folder", "shield-check"]);
export function ActionIcon({ name, size=18, class: cls="", stroke=1.85 }) {
  if (!motions.has(name)) return html`<${Icon} name=${name} size=${size} class=${cls} stroke=${stroke}/>`;
  const glyph="<g class=\"p0\">"+ICONS[name]+"</g>";
  return html`<svg class=${cx("icon mi","mi-"+name,cls)} viewBox="0 0 24 24" width=${size} height=${size}
    aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width=${stroke}
    stroke-linecap="round" stroke-linejoin="round" dangerouslySetInnerHTML=${{__html:glyph}}></svg>`;
}
export function SwitchButton({ dark, onToggle, label }) {
  const action = label || (dark ? t("Увімкнути світлу тему") : t("Увімкнути темну тему"));
  return html`<button type="button" class=${cx("sw-btn", dark && "dark")} aria-label=${action} title=${action} onClick=${onToggle}>
    <span class="orbit-day" aria-hidden="true"><i></i></span></button>`;
}

// ── GradientText / SplitText (React Bits) ────────────────────────────────────
export function GradientText({ children, class: cls = "" }) {
  return html`<span class=${"grad-anim " + cls}>${children}</span>`;
}
export function SplitText({ text, by = "chars", delay = 30, class: cls = "" }) {
  const parts = by === "words" ? String(text).split(/(\s+)/) : String(text).split("");
  return html`<span class=${"split " + cls} aria-label=${text}>${parts.map((p, i) => html`<span aria-hidden="true" style=${{ animationDelay: i * delay + "ms" }}>${p === " " ? " " : p}</span>`)}</span>`;
}

// ── AI Tool Approval (Kokonut): агент просить дозвіл ─────────────────────────
const RISKY = /\b(rm|del|rmdir|format|shutdown|reg |taskkill|curl|wget|pip|npm|powershell|Remove-Item|mv|move)\b/i;
export function ToolApproval({ a, onDecide, compact }) {
  const [busy, setBusy] = useState("");
  const [always, setAlways] = useState(false);
  const risky = RISKY.test(a.text || "");
  const go = async (ok) => { setBusy(ok ? "ok" : "no"); try { await onDecide(a, ok, ok && always ? 15 : 0); } finally { setBusy(""); } };
  const kind = a.kind === "run" || /run|command|shell/i.test(a.kind || "") ? ["square-terminal", t("Команда на ПК")] : /write|file/i.test(a.kind || "") ? ["file-pen", t("Зміна файлу")] : ["shield-alert", a.kind || t("Дія")];
  return html`<div class=${cx("tapp", compact && "compact")}>
    <div class="tapp-head"><span class="tapp-ic"><${Icon} name=${kind[0]} size=${15} /></span>
      <div class="grow" style="min-width:0"><div class="tapp-title">${t("Агент хоче виконати")}</div><div class="tapp-sub">${kind[1]}${a.detail ? " · " + a.detail : ""}</div></div>
      ${risky ? html`<span class="tapp-risk">${t("ризиковано")}</span>` : null}</div>
    <pre class="tapp-code">${a.text}</pre>
    <div class="tapp-foot">
      <label class="tapp-always"><input type="checkbox" checked=${always} onChange=${(e) => setAlways(e.target.checked)} />${t("Дозволяти все 15 хв")}</label>
      <span class="grow"></span>
      <button class="btn ghost sm" disabled=${!!busy} onClick=${() => go(false)}>${busy === "no" ? html`<span class="ring-loader" style="width:12px;height:12px"></span>` : null}${t("Відхилити")}</button>
      <button class="btn primary sm" disabled=${!!busy} onClick=${() => go(true)}>${busy === "ok" ? html`<span class="ring-loader" style="width:12px;height:12px"></span>` : html`<${Icon} name="check" size=${13} />`}${t("Дозволити")}</button>
    </div></div>`;
}

// ── AI Citations (Kokonut): джерела під відповіддю ───────────────────────────
export function linksOf(md) {
  const out = []; const seen = new Set();
  for (const m of String(md || "").matchAll(/\[([^\]]{1,160})\]\((https?:[^)\s]+)\)|(https?:\/\/[^\s)<>\]]+)/g)) {
    const url = (m[2] || m[3] || "").replace(/[.,;:]+$/, "");
    let host = ""; try { host = new URL(url).hostname.replace(/^www\./, ""); } catch (e) { continue; }
    if (seen.has(url) || /localhost|127\.0\.0\.1|lhr\.life|trycloudflare|extendsclass/.test(host)) continue;
    seen.add(url); out.push({ url, host, title: m[1] || host });
  }
  return out.slice(0, 24);
}
export function Sources({ md }) {
  const [open, setOpen] = useState(false);
  const list = linksOf(md);
  if (list.length < 2) return null;
  const hosts = [...new Set(list.map((x) => x.host))];
  return html`<div class=${cx("srcs", open && "open")}>
    <button class="srcs-btn" onClick=${() => setOpen(!open)}>
      <span class="srcs-favs">${hosts.slice(0, 4).map((h) => html`<img src=${"https://www.google.com/s2/favicons?sz=32&domain=" + h} alt="" loading="lazy" />`)}</span>
      ${t("{n} джерел", { n: list.length })}<${Icon} name="chevron-down" size=${13} class="srcs-chev" /></button>
    <div class="srcs-list"><div>${list.map((s, i) => html`<a class="src" href=${s.url} target="_blank" rel="noopener" key=${s.url}>
      <span class="src-n">${i + 1}</span><img src=${"https://www.google.com/s2/favicons?sz=32&domain=" + s.host} alt="" loading="lazy" />
      <span class="src-t">${s.title}</span><span class="src-h">${s.host}</span><${Icon} name="arrow-up-right" size=${13} class="src-go" /></a>`)}</div></div>
  </div>`;
}

// ── AI Diff Review (Kokonut): зміни файлу блоками з номерами рядків ──────────
export function DiffReview({ text, title }) {
  const lines = String(text || "").split("\n");
  const hunks = []; let h = null; let a = 0, b = 0;
  for (const ln of lines) {
    const m = ln.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)/);
    if (m) { h = { head: ln, ctx: (m[3] || "").trim(), rows: [] }; hunks.push(h); a = +m[1]; b = +m[2]; continue; }
    if (!h || /^(---|\+\+\+)/.test(ln)) continue;
    if (ln.startsWith("+")) h.rows.push({ k: "add", t: ln.slice(1), b: b++ });
    else if (ln.startsWith("-")) h.rows.push({ k: "del", t: ln.slice(1), a: a++ });
    else h.rows.push({ k: "ctx", t: ln.slice(1), a: a++, b: b++ });
  }
  const add = hunks.reduce((n, x) => n + x.rows.filter((r) => r.k === "add").length, 0);
  const del = hunks.reduce((n, x) => n + x.rows.filter((r) => r.k === "del").length, 0);
  const [closed, setClosed] = useState({});
  return html`<div class="dr">
    <div class="dr-head"><${Icon} name="file-diff" size=${15} /><span class="grow ellipsis mono">${title || ""}</span>
      <span class="dr-stat"><b class="p">+${add}</b> <b class="m">−${del}</b></span>
      <span class="dr-bar">${Array.from({ length: 5 }, (_, i) => html`<i class=${i < Math.round((5 * add) / Math.max(1, add + del)) ? "p" : "m"}></i>`)}</span>
      <button class="icon-btn sm" aria-label=${t("Копіювати")} onClick=${() => copy(text)}><${Icon} name="copy" size=${13} /></button></div>
    ${hunks.map((x, i) => html`<div class="dr-hunk" key=${i}>
      <div class="dr-hh" onClick=${() => setClosed({ ...closed, [i]: !closed[i] })}><${Icon} name=${closed[i] ? "chevron-right" : "chevron-down"} size=${13} /><span class="mono">${x.head.replace(/@@(.*)@@.*/, "@@$1@@")}</span><span class="muted ellipsis">${x.ctx}</span></div>
      ${closed[i] ? null : html`<div class="dr-rows">${x.rows.map((r, k) => html`<div class=${"dr-row " + r.k} key=${k}><span class="dr-n">${r.a ?? ""}</span><span class="dr-n">${r.b ?? ""}</span><span class="dr-s">${r.k === "add" ? "+" : r.k === "del" ? "−" : ""}</span><span class="dr-t">${r.t || " "}</span></div>`)}</div>`}
    </div>`)}
    ${!hunks.length ? html`<div class="muted" style="padding:16px">${t("Змін у тексті немає (або файл не текстовий).")}</div>` : null}
  </div>`;
}

// ── AI Message Queue (Kokonut): повідомлення, що чекають, поки агент звільниться ──
export function MessageQueue({ items, onRemove }) {
  if (!items || !items.length) return null;
  return html`<div class="mq">
    <div class="mq-head"><${Icon} name="layers" size=${13} />${t("У черзі — піде, щойно агент звільниться")}<span class="grow"></span><span class="mq-n">${items.length}</span></div>
    ${items.map((x, i) => html`<div class="mq-row" key=${x.id || i}><span class="mq-i">${i === 0 ? html`<${Icon} name="corner-down-right" size=${12} />` : i + 1}</span>
      <span class="grow ellipsis">${x.text}</span>${onRemove ? html`<button class="icon-btn sm" aria-label=${t("Прибрати")} onClick=${() => onRemove(x)}><${Icon} name="x" size=${12} /></button>` : null}</div>`)}
  </div>`;
}

// ── Status Island (Kokonut): «острівець» угорі з усім, що зараз працює ──────
export function StatusIsland({ tasks, onOpen }) {
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  useEffect(() => { if (!open) return undefined; const f = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false); }; window.addEventListener("mousedown", f); return () => window.removeEventListener("mousedown", f); }, [open]);
  if (!tasks.length) return null;
  const run = tasks.filter((x) => x.status === "running");
  const first = run[0] || tasks[0];
  return html`<div class=${cx("island", open && "open")} ref=${box}>
    ${open ? html`<div class="island-card">
        <div class="island-top"><b>${t("Зараз працює")}</b><span class="grow"></span><span class="muted">${run.length}/${tasks.length}</span></div>
        ${tasks.map((x) => html`<button class="island-row" key=${x.id} onClick=${() => { setOpen(false); onOpen(x); }}>
          <span class="island-st">${x.status === "running" ? html`<span class="ring-loader" style="width:13px;height:13px"></span>` : x.status === "error" ? html`<${Icon} name="circle-x" size=${15} class="bad" />` : x.status === "ask" ? html`<${Icon} name="message-circle-question" size=${15} class="acc" />` : html`<${Icon} name="circle-check" size=${15} class="ok" />`}</span>
          <span class="grow" style="min-width:0"><span class="ellipsis" style="display:block">${x.title}</span><span class="island-sub ellipsis">${x.sub || ""}</span></span>
          ${x.pct != null ? html`<span class="island-pct">${x.pct}%</span>` : null}</button>`)}
      </div>`
      : html`<button class="island-pill" onClick=${() => setOpen(true)}>
        ${run.length ? html`<span class="ring-loader light" style="width:14px;height:14px"></span>` : html`<${Icon} name="message-circle-question" size=${15} />`}
        <span class="ellipsis">${first.title}</span>${tasks.length > 1 ? html`<span class="island-n">+${tasks.length - 1}</span>` : null}</button>`}
  </div>`;
}


// ReUI MIT • KeenThemes sources at keenthemes/reui, commit 34c839ca20c5.
// Badge / ButtonGroup / Skeleton ported from JSX + utility CSS to Preact HTM.
// Same slot, size, radius, direction and containment contract; no remote JS.
/*
MIT License

Copyright (c) 2025 Keenthemes Inc

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
*/
export function ReBadge({class: cls="", variant="secondary", size="default", radius="default", children}) {
  return html`<span data-slot="badge" data-variant=${variant} data-size=${size} data-radius=${radius}
      class=${cx("re-badge",cls)}>${children}</span>`;
}
export function ReButtonGroup({class: cls="", orientation="horizontal", label, children}) {
  return html`<div role="group" data-slot="button-group" data-orientation=${orientation} aria-label=${label}
       class=${cx("cn-button-group",cls)}>${children}</div>`;
}
export function ReSkeleton({class: cls=""}) {
  return html`<div aria-hidden="true" data-slot="skeleton" class=${cx("cn-skeleton animate-pulse",cls)} />`;
}
