// 5.5 — хід агента arena.ai у програмі, як на сайті: міркування («Думав 45 с»), команди («Bash ✓ 1.6 с»),
// пошук («Шукав в інтернеті»), файли й текст між ними — компактно, кожен пункт розгортається.
// Завершені ходи згортаються в один рядок; завантаження — внизу, а не зверху.
import { html, useState, useEffect, useRef, Icon, GET, POST, onEvent, Markdown, cx, copy, BrandIcon, store, toast, useAutosize } from "../lib.js";
import { t, getLang } from "../i18n.js";
import { ThoughtLine, LatticeLoader, AITextLoading, Sources } from "../kit.js";

export function withoutFinalReply(parts, finalText) {
  const list = parts || [];
  const normalize = (s) => String(s || "").replace(/\s+/g, " ").trim();
  if (!normalize(finalText)) return list;
  let start = list.length;
  while (start && list[start - 1].t === "text") start--;
  return start < list.length && normalize(list.slice(start).map((p) => p.md || "").join("\n\n")) === normalize(finalText) ? list.slice(0, start) : list;
}

export function useTurns(cid, enabled) {
  const [turns, setTurns] = useState({});
  const timer = useRef(null);
  const load = async () => { try { const r = await GET(`/api/v5/chats/${cid}/turns`, { quiet: true }); setTurns(r.turns || {}); } catch (e) { /* ignore */ } };
  useEffect(() => {
    if (!enabled) return undefined;
    setTurns({}); load();
    const off = onEvent((d) => { if (d.kind === "live" && d.data && d.data.chat === cid && !d.data.generating) { clearTimeout(timer.current); timer.current = setTimeout(load, 800); } });
    return () => { off(); clearTimeout(timer.current); };
  }, [cid, enabled]);
  return turns;
}

const TOOL_IC = { bash: "square-terminal", shell: "square-terminal", read: "file-text", write: "file-pen", edit: "file-pen", search: "search", grep: "file-search", glob: "folder-search", fetch: "globe", web: "globe", python: "square-code" };
function toolIcon(p) { const k = String(p.tool || p.title || "").toLowerCase(); for (const [n, ic] of Object.entries(TOOL_IC)) if (k.includes(n)) return ic; return "wrench"; }
function niceTitle(p) {
  const s = String(p.title || "");
  if (/^searched the web/i.test(s)) return t("Шукав в інтернеті");
  if (/^searching the web/i.test(s)) return t("Шукає в інтернеті…");
  if (/^ran commands?\s*(\d+)?/i.test(s)) { const n = (s.match(/(\d+)/) || [])[1]; return n ? t("Виконав команди · {n}", { n }) : t("Виконав команду"); }
  if (/^used /i.test(s) && p.tool) return p.tool;
  return s.replace(/\s*\d+(\.\d+)?\s?(ms|s|m)$/, "");
}
function durUa(d) { if (getLang() === "en") return String(d || ""); return String(d || "").replace(/(\d)\s?ms$/, "$1 мс").replace(/(\d)\s?s$/, "$1 с").replace(/(\d)\s?m$/, "$1 хв"); }

export function mergeTimeline(parts, pcSteps) {
  const site = (parts || []).map((p, i) => ({ ...p, _source: "arena", _index: i }));
  const pc = (pcSteps || []).map((p, i) => ({ ...p, t: "pc", _source: "pc", _index: i }));
  return [...site, ...pc].sort((a, b) => {
    const at = Number(a.ts) || 0, bt = Number(b.ts) || 0;
    if (!at && bt) return -1; // legacy Arena turns without timestamps stay before newer PC steps
    if (at && !bt) return 1;
    if (at !== bt) return at - bt;
    if (a._source !== b._source) return a._source === "arena" ? -1 : 1;
    return a._index - b._index;
  });
}

function PcPart({ s }) {
  const [open, setOpen] = useState(false);
  const has = !!s.detail;
  return html`<div class=${cx("pt-pc-item", open && "open")}>
    <button class=${cx("pt-line", "pc", has && "can")} aria-expanded=${has ? open : undefined} onClick=${() => has && setOpen(!open)}>
      <span class="pt-ic"><${Icon} name="laptop" size=${14} /></span><span class="pt-title">${s.title}</span>
      <span class="badge pc">${t("ПК")}</span>${s.status === "error" ? html`<${Icon} name="circle-x" size=${13} class="bad" />` : html`<${Icon} name="check" size=${13} class="pt-ok" />`}
      ${has ? html`<${Icon} name="chevron-down" size=${13} class="pt-chev" />` : null}
    </button>
    ${has && open ? html`<pre class="pt-pc-detail">${s.detail}</pre>` : null}
  </div>`;
}

function ToolPart({ p, doing }) {
  const [open, setOpen] = useState(false);
  const has = !!p.body || (p.sections && p.sections.length) || (p.items && p.items.length);
  const search = p.t === "search";
  return html`<div class=${cx("pt-tool", open && "open")}>
    <button class=${cx("pt-line", has && "can")} aria-expanded=${has ? open : undefined} onClick=${() => has && setOpen(!open)}>
      <span class="pt-ic">${doing ? html`<${LatticeLoader} size=${3} gap=${1} />` : html`<${Icon} name=${search ? "globe" : toolIcon(p)} size=${14} />`}</span>
      <span class=${cx("pt-title", doing && "shiny-acc")}>${search ? "" : html`<span class="pt-used">${t("виконав")}</span> `}${niceTitle(p)}</span>
      ${!doing && !search ? html`<${Icon} name=${p.status === "error" ? "circle-x" : "check"} size=${13} class=${p.status === "error" ? "bad" : "pt-ok"} />` : null}
      ${p.dur ? html`<span class="pt-dur">${durUa(p.dur)}</span>` : null}
      ${has ? html`<${Icon} name="chevron-down" size=${13} class="pt-chev" />` : null}
    </button>
    ${has ? html`<div class="pt-more"><div>
      ${p.body ? html`<pre>${p.body}</pre>` : null}
      ${search ? html`<div class="pt-search">${(p.items || []).map((q) => html`<div class="pt-q"><${Icon} name="search" size=${12} /><span>${q.replace(/^Searched for\s*/i, "")}</span></div>`)}</div>`
        : (p.sections || []).map((x) => html`<div class="pt-sec"><div class="pt-sec-h"><span>${x.label === "command" ? t("командний рядок") : x.label === "stdout" ? t("вивід") : x.label === "stderr" ? t("помилки") : x.label}</span>
            <button class="icon-btn sm" aria-label=${t("Копіювати")} onClick=${() => copy(x.text)}><${Icon} name="copy" size=${12} /></button></div><pre>${x.text}</pre></div>`)}
    </div></div>` : null}
  </div>`;
}

export function Parts({ parts, working, collapsed: col0, started, pc }) {
  const [collapsed, setCollapsed] = useState(col0);
  useEffect(() => { setCollapsed(col0); }, [col0]);
  const list = parts || [];
  const pcSteps = pc || [];
  const timeline = mergeTimeline(list, pcSteps);
  const steps = timeline.filter((p) => p.t !== "text").length;
  if (!timeline.length && !working) return null;
  if (collapsed) {
    const thinkTitle = list.filter((p) => p.t === "think").length;
    return html`<button class="parts-sum" onClick=${() => setCollapsed(false)}>
      <${Icon} name="sparkles" size=${14} /><span>${t("Робота агента")}</span><span class="muted">· ${t("{n} кроків", { n: steps })}${thinkTitle ? " · " + t("міркувань: {n}", { n: thinkTitle }) : ""}</span>
      <${Icon} name="chevron-down" size=${13} class="muted" /></button>`;
  }
  const hasDoing = !!(working && timeline.some((event) => event.status === "doing"));
  return html`<div class="parts">
    ${col0 ? html`<button class="parts-sum open" onClick=${() => setCollapsed(true)}><${Icon} name="chevron-up" size=${13} /><span>${t("Згорнути роботу агента")}</span></button>` : null}
    ${timeline.map((event, i) => {
      const doing = working && event.status === "doing";
      if (event._source === "pc") return html`<${PcPart} key=${"pc" + event._index} s=${event} />`;
      const p = event;
      if (p.t === "think") return html`<${ThoughtLine} key=${"a" + i} working=${doing} title=${p.title} body=${p.body} startTs=${doing ? started : null} />`;
      if (p.t === "text") return html`<div class="pt-text md-wrap" key=${"a" + i}><${Markdown} text=${p.md} live=${doing} /><${Sources} md=${p.md} /></div>`;
      if (p.t === "file") return html`<div class="pt-file" key=${"a" + i}><span class="pt-ic"><${Icon} name="file-pen" size=${14} /></span><span class="ellipsis">${p.title}</span><span class="muted">${p.sub}</span></div>`;
      if (p.t === "artifact") return html`<div class="pt-art" key=${"a" + i}><span class="pt-art-ic"><${Icon} name="file-text" size=${16} /></span><div class="grow" style="min-width:0"><div class="ellipsis" style="font-weight:560">${p.title}</div><div class="muted" style="font-size:11.5px">${p.sub || t("файл агента на arena.ai")}</div></div></div>`;
      return html`<${ToolPart} key=${"a" + i} p=${p} doing=${doing} />`;
    })}
    ${working && !hasDoing ? html`<div class="pt-working"><${LatticeLoader} timer label=${html`<${AITextLoading} texts=${[t("Працюю"), t("Думаю"), t("Перевіряю"), t("Майже готово")]} interval=${2600} />`} /></div>` : null}
  </div>`;
}

// ── Battle / Side by Side / Direct як основний чат ─────────────────────────
function Answer({ s, p, side, win, revealed }) {
  const name = side === "a" ? s.name_a || (revealed || {}).a || t("Модель A") : s.name_b || (revealed || {}).b || t("Модель B");
  const org = side === "a" ? s.org_a : s.org_b;
  const reasoning = p.reasoning;
  return html`<div class=${cx("pv-ans", win && "win")}>
    <div class="pv-ans-head">${org || (revealed || {})[side] ? html`<${BrandIcon} org=${org} name=${name} size=${16} />` : html`<span class="pv-anon">${side.toUpperCase()}</span>`}
      <span class="grow ellipsis">${name}</span>${p.status === "streaming" ? html`<${LatticeLoader} size=${3} gap=${1} />` : p.status === "error" ? html`<span class="badge bad">${t("помилка")}</span>` : null}
      ${p.text ? html`<button class="icon-btn sm" aria-label=${t("Копіювати")} onClick=${() => copy(p.text)}><${Icon} name="copy" size=${12} /></button>` : null}</div>
    ${reasoning ? html`<${ThoughtLine} working=${p.status === "streaming" && !p.text} title=${p.status === "streaming" && !p.text ? "Thinking" : "Thought"} body=${reasoning} />` : null}
    ${p.text ? html`<div class="md-wrap"><${Markdown} text=${p.text} live=${p.status === "streaming"} /></div>` : p.error ? html`<div style="color:var(--bad);font-size:13px">${p.error}</div>` : !(p.media || []).length ? html`<${AITextLoading} texts=${[t("Думаю…"), t("Пишу…")]} class="muted" />` : null}
    ${(p.media || []).length ? html`<div class="sv-media">${p.media.map((u) => /\.(mp4|webm|mov)(\?|$)/i.test(u) || s.modality === "video" ? html`<video src=${u} controls loop muted playsinline></video>` : html`<a href=${u} target="_blank" rel="noopener"><img src=${u} loading="lazy" /></a>`)}</div>` : null}
    ${p.text ? html`<${Sources} md=${p.text} />` : null}
  </div>`;
}
export function PrimaryView({ chat }) {
  const [s, setS] = useState(null);
  const load = async () => { try { const r = await GET(`/api/v5/chats/${chat.id}/primary`, { quiet: true }); setS(r.item); } catch (e) { /* ignore */ } };
  useEffect(() => { load(); return onEvent((d) => { if (d.kind === "side" && d.data && d.data.sid === chat.primary_side && d.data.item) setS(d.data.item); }); }, [chat.id]);
  if (!s) return html`<div style="display:grid;place-items:center;padding:60px 0"><${LatticeLoader} label=${t("Завантажую…")} /></div>`;
  const last = s.turns[s.turns.length - 1];
  const streaming = last && ((last.a && last.a.status === "streaming") || (last.b && last.b.status === "streaming"));
  const vote = (v) => POST(`/api/v5/side/${s.id}/vote`, { value: v });
  return html`<div class="pv">${s.turns.map((tn) => html`<div class="pv-turn" key=${tn.n}>
      <div class="msg user"><div class="bubble"><div class="user-text">${tn.prompt}</div></div></div>
      <div class=${cx("pv-answers", tn.b && "two")}>
        <${Answer} s=${s} p=${tn.a} side="a" win=${s.vote === "model_a" && tn === last} revealed=${s.revealed} />
        ${tn.b && html`<${Answer} s=${s} p=${tn.b} side="b" win=${s.vote === "model_b" && tn === last} revealed=${s.revealed} />`}</div></div>`)}
    ${s.mode !== "direct" && last && !streaming ? html`<div class="pv-vote"><div class="muted" style="font-size:12.5px">${s.vote ? t("Ваш голос враховано") : t("Яка відповідь краща?")}</div>
      <div class="vote-bar">${[["model_a", "← A"], ["tie", t("Нічия")], ["both_bad", t("Обидві погані")], ["model_b", "B →"]].map(([v, l]) => html`<button class=${cx(s.vote === v && "on")} onClick=${() => vote(v)}>${l}</button>`)}</div></div>` : null}
  </div>`;
}
