import {patchConversation} from "../task-overrides.js";
// Робота агента в чаті: кроки й живий хід поточного запиту, план, тест зору, сховище, панель arena.ai (Battle · Side by Side · Direct)
import { html, useState, useEffect, useRef, useMemo, Icon, BrandIcon, GET, POST, api, onEvent, ago, clock, size, cx, toast, openMenu, store, Markdown, copy, confirmBox, refresh, useAutosize, WaveText, Switch } from "../lib.js";
import { t } from "../i18n.js";

export { ENGINES, engineName, engineBrand } from "../picker.js";
import { ModelPill, EngineBar, SITES, openArenaModelPicker } from "../picker.js";
import { ACCESS, accessMenu, accessKey } from "./home.js";
const arenaModels = () => (store.state && store.state.llm && store.state.llm.arena_models) || [];

// ── живий стан чату (план, сховище, тест) ──────────────────────────────────
export function useLive(cid) {
  const [live, setLive] = useState(null);
  const timer = useRef(null);
  const load = async () => { try { setLive(await GET(`/api/v5/chats/${cid}/live`, { quiet: true })); } catch (e) { /* ignore */ } };
  useEffect(() => {
    setLive(null); load();
    const off = onEvent((d) => {
      const k = d.kind, ev = d.data || {};
      if ((k === "chat" && (ev.chat === cid || !ev.chat)) || (k === "bridge" && /result|organize|storage/.test(ev.kind || ""))) {
        clearTimeout(timer.current); timer.current = setTimeout(load, 500);
      }
    });
    const iv = setInterval(() => { if (!document.hidden) load(); }, 10000);
    return () => { off(); clearInterval(iv); clearTimeout(timer.current); };
  }, [cid]);
  return [live, load];
}

// ── кроки поточного запиту + живий текст ───────────────────────────────────
export function useTurn(cid, arenaId) {
  const [turn, setTurn] = useState({ steps: [], live: {} });
  const timer = useRef(null);
  const load = async () => { try { setTurn(await GET(`/api/v5/chats/${cid}/turn`, { quiet: true })); } catch (e) { /* ignore */ } };
  useEffect(() => {
    setTurn({ steps: [], live: {} }); load();
    const soon = (ms = 350) => { clearTimeout(timer.current); timer.current = setTimeout(load, ms); };
    const off = onEvent((d) => {
      const k = d.kind, ev = d.data || {};
      if (k === "live" && (ev.chat === cid || (arenaId && ev.arena_id === arenaId))) {
        setTurn((x) => ({ ...x, live: { ...ev }, steps: ev.steps ? mergeSteps(x.steps, ev.steps) : x.steps }));
        return;
      }
      if (k === "activity" && ev.key === cid) soon(200);
      else if (k === "chat" && ev.chat === cid && (ev.event === "message" || ev.event === "steps")) soon(250);
      else if (k === "steps") soon(600);
    });
    const iv = setInterval(() => { if (!document.hidden) load(); }, 8000);
    return () => { off(); clearInterval(iv); clearTimeout(timer.current); };
  }, [cid, arenaId]);
  return [turn, load];
}
function mergeSteps(old, site) {
  const pc = (old || []).filter((s) => s.pc || s.kind === "progress" || s.kind === "ask");
  const now = Date.now() / 1000;
  const prevSite = (old || []).filter((s) => !s.pc && s.kind !== "progress" && s.kind !== "ask");
  const merged = site.map((s, i) => ({ ...s, ts: s.ts || (prevSite[i] && prevSite[i].ts) || now }));
  return [...merged, ...pc].sort((a, b) => (a.ts || 0) - (b.ts || 0));
}

const KIND_IC = { think: "brain", run: "square-terminal", read: "file-text", write: "file-pen", search: "search", tool: "wrench", ask: "message-circle-question",
  final: "circle-check", error: "circle-alert", progress: "activity" };
function Step({ s }) {
  const [open, setOpen] = useState(false);
  return html`<div class=${cx("step", s.pc && "pc", s.status)} onClick=${() => s.detail && setOpen(!open)} style=${s.detail ? { cursor: "pointer" } : null}>
    <span class="step-ic">${s.status === "doing" ? html`<${Icon} name="loader-circle" size=${13} class="spin" />` : html`<${Icon} name=${KIND_IC[s.kind] || "wrench"} size=${13} />`}</span>
    <div class="step-t"><div class="ttl">${s.title} ${s.pc ? html`<span class="badge pc">${t("ПК")}</span>` : null}${s.status === "stuck" ? html` <span class="badge warn">${t("завис")}</span>` : null}</div>
      ${open && s.detail ? html`<div class="det">${s.detail}</div>` : null}</div>
    ${s.ts ? html`<time>${clock(s.ts)}</time>` : null}</div>`;
}
export function TurnBlock({ turn, working, chat }) {
  const [closed, setClosed] = useState(false);
  const steps = turn.steps || [];
  const lv = turn.live || {};
  const listRef = useRef(null);
  useEffect(() => { const el = listRef.current; if (el) el.scrollTop = el.scrollHeight; }, [steps.length]);
  const pcN = steps.filter((s) => s.pc).length;
  const showLive = working && (lv.text || lv.thinking);
  if (!steps.length && !working) return null;
  const lastStep = steps[steps.length - 1];
  return html`<div class="col" style="gap:10px">
    ${steps.length > 0 && html`<div class=${cx("turn", closed && "closed")}>
      <div class="turn-head" onClick=${() => setClosed(!closed)}>
        ${working ? html`<span class="ring-loader" style="width:14px;height:14px"></span>` : html`<${Icon} name="circle-check" size=${15} style="color:var(--ok)" />`}
        ${working ? html`<${WaveText} text=${lastStep && closed ? lastStep.title : t("Працюю")} />` : html`<span>${t("Кроки цього запиту")}</span>`}
        <span class="muted">· ${steps.length}${pcN ? ` · ${t("на ПК")}: ${pcN}` : ""}</span>
        <${Icon} name="chevron-down" size=${15} class="chev" /></div>
      <div class="turn-body"><div><div class="steps-list" ref=${listRef}>${steps.map((s, i) => html`<${Step} s=${s} key=${i + ":" + s.title} />`)}</div></div></div>
    </div>`}
    ${showLive ? html`<div class="msg ai live-msg"><div class="bubble">
        ${lv.thinking ? html`<div class="thinking">${lv.thinking.slice(-1200)}</div>` : null}
        ${lv.text ? html`<div class="md-wrap"><${Markdown} text=${lv.text} live /></div>` : html`<${WaveText} text=${lv.phase || t("Думаю…")} class="muted" />`}</div></div>`
      : working && !steps.length ? html`<div class="typing-row"><span class="ring-loader" style="width:14px;height:14px"></span><span class="shiny">${chat && chat.arena && chat.arena.state === "generating" ? t("Агент працює на arena.ai…") : t("Думаю…")}</span></div>` : null}
  </div>`;
}

// ── план ────────────────────────────────────────────────────────────────
function Ring({ pct, size: sz = 46 }) {
  const r = (sz - 6) / 2, c = 2 * Math.PI * r;
  return html`<svg class="wk-ring" width=${sz} height=${sz} viewBox=${`0 0 ${sz} ${sz}`}><circle cx=${sz / 2} cy=${sz / 2} r=${r} class="bg" />
    <circle cx=${sz / 2} cy=${sz / 2} r=${r} class="fg" style=${{ strokeDasharray: c, strokeDashoffset: c * (1 - pct / 100) }} /><text x="50%" y="54%" text-anchor="middle" dominant-baseline="middle">${Math.round(pct)}%</text></svg>`;
}
const ST_IC = { done: "circle-check", doing: "loader-circle", skip: "circle-x", fail: "circle-alert", todo: "circle-dot" };
export function PlanCard({ plan, planMode }) {
  const steps = (plan && plan.steps) || [];
  if (!steps.length) return html`<div class="wk-card"><div class="wk-h"><${Icon} name="list-checks" size=${15} />${t("План")}</div>
    <div class="wk-empty">${t("Агент ще не склав плану. Якщо задача велика, він розпише кроки — тут буде видно прогрес у відсотках і поточний етап.")}</div></div>`;
  const done = steps.filter((s) => s.status === "done" || s.status === "skip").length;
  const cur = steps.findIndex((s) => s.status === "doing");
  return html`<div class="wk-card"><div class="wk-plan-top"><${Ring} pct=${(100 * done) / steps.length} />
      <div class="grow" style="min-width:0"><div class="wk-h" style="margin:0">${t("План")} <span class="muted">${done}/${steps.length}</span></div>
        <div class="wk-cur ellipsis">${cur >= 0 ? html`<b>${cur + 1}.</b> ${steps[cur].title}` : done === steps.length ? t("Усі кроки виконано") : t("Чекає наступного кроку")}</div></div></div>
    <div class="wk-plan">${steps.map((s, i) => html`<div class=${"wk-pi " + s.status} key=${i}>
      <span class="wk-pic"><${Icon} name=${ST_IC[s.status] || "circle-dot"} size=${15} class=${s.status === "doing" ? "spin-slow" : ""} /></span>
      <div class="grow" style="min-width:0"><div class="wk-pt">${i + 1}. ${s.title}</div>${s.note ? html`<div class="wk-pn">${s.note}</div>` : null}</div></div>`)}</div></div>`;
}

// ── сховище агента ──────────────────────────────────────────────────────
function flat(node, prefix = "") {
  const out = [];
  for (const [name, n] of Object.entries((node && node.entries) || {})) { const p = prefix ? `${prefix}/${name}` : name; if (n.type === "dir") out.push(...flat(n, p)); else out.push({ path: p, size: +n.size || 0 }); }
  return out;
}
const FILE_IC = (name) => {
  const e = String(name).split(".").pop().toLowerCase();
  if (/^(png|jpe?g|gif|webp|bmp|svg|ico)$/.test(e)) return ["image", "img"];
  if (/^(mp4|mov|webm|mkv|avi)$/.test(e)) return ["file-video", "vid"];
  if (/^(mp3|wav|ogg|flac|m4a)$/.test(e)) return ["file-audio", "aud"];
  if (/^(zip|rar|7z|tar|gz)$/.test(e)) return ["file-archive", "zip"];
  if (/^(json|ya?ml|toml|ini|env)$/.test(e)) return ["file-json", "cfg"];
  if (/^(md|txt|rst|log)$/.test(e)) return ["file-text", "txt"];
  if (/^(py|js|ts|jsx|tsx|html|css|java|cs|cpp|c|rs|go|sh|ps1|bat|php|rb)$/.test(e)) return ["file-code", "code"];
  if (/^(pdf)$/.test(e)) return ["file-text", "pdf"];
  if (/^(xlsx?|csv)$/.test(e)) return ["sheet", "xls"];
  return ["file", "etc"];
};
// 6.5: Workspace агента — як панель на arena.ai: розмір і кількість файлів, дерево, клік по файлу відкриває його на місці чату
const hsize = (b) => (b < 1024 ? b + " B" : b < 1048576 ? (b / 1024).toFixed(1) + " KB" : (b / 1048576).toFixed(1) + " MB");
export function StorageCard({ live, cid, reload, generating }) {
  const st = (live && live.storage) || {};
  const [open, setOpen] = useState(new Set());
  const [sel, setSel] = useState(new Set());
  const [busy, setBusy] = useState("");
  const [showHidden, setShowHidden] = useState(false);
  if (!st.arena_id) return null;
  const thumbs = st.thumbs || {};
  const all = flat(st.root);
  const toggle = (p) => { const n = new Set(open); n.has(p) ? n.delete(p) : n.add(p); setOpen(n); };
  const pick = (paths, on) => { const n = new Set(sel); paths.forEach((p) => (on ? n.add(p) : n.delete(p))); setSel(n); };
  const download = async (paths) => {
    setBusy("down");
    try { const r = await POST(`/api/v5/chats/${cid}/storage/download`, paths ? { paths } : { all: true }); toast(r.truncated ? t("У черзі перші {n} файлів — решту виберіть окремо", { n: r.count }) : t("Завантажую {n} файлів на ПК…", { n: r.count }), r.truncated ? "warn" : "ok"); setSel(new Set()); }
    finally { setBusy(""); }
  };
  const lb = st.limit_bytes || 128 * 1024 * 1024, lf = st.limit_files || 10000;
  const pb = Math.min(100, (100 * (st.size || 0)) / lb);
  const kfmt = (n) => (n >= 1000 ? (n / 1000).toFixed(n % 1000 ? 1 : 0).replace(/\.0$/, "") + "K" : String(n));
  const hidden = (name) => name.startsWith(".");
  const openFile = (path, n) => window.dispatchEvent(new CustomEvent("hub-ws-open", { detail: { cid, path, size: n.size } }));
  const tree = (node, prefix, depth, onlyHidden) => Object.entries(node.entries || {}).filter(([name]) => (depth > 0 || (onlyHidden ? hidden(name) : !hidden(name))))
    .sort(([a, x], [b, y]) => ((y.type === "dir") - (x.type === "dir")) || a.localeCompare(b)).map(([name, n]) => {
    const p = prefix ? `${prefix}/${name}` : name;
    const pad = { paddingLeft: 6 + depth * 16 + "px" };
    if (n.type === "dir") {
      const kids = flat(n, p).map((f) => f.path); const on = kids.length && kids.every((k) => sel.has(k));
      return html`<div key=${p}><div class=${cx("ws-row dir", open.has(p) && "open")} style=${pad}>
          <input type="checkbox" checked=${on} onChange=${(e) => pick(kids, e.target.checked)} />
          <span class="ws-name" onClick=${() => toggle(p)}><${Icon} name="chevron-right" size=${12} class="ws-chev" /><span class="ws-ic dir"><${Icon} name=${open.has(p) ? "folder-open" : "folder"} size=${15} /></span><span class="ellipsis">${name}</span></span>
          <span class="ws-meta">${kids.length}</span></div>${open.has(p) ? tree(n, p, depth + 1) : null}</div>`;
    }
    const [ic, kind] = FILE_IC(name);
    const th = n.hash && thumbs[n.hash];
    return html`<div class="ws-row file" style=${pad} key=${p}><input type="checkbox" checked=${sel.has(p)} onChange=${(e) => pick([p], e.target.checked)} />
      <span class="ws-name" onClick=${() => openFile(p, n)} title=${t("Відкрити")}>${th ? html`<img class="ws-thumb" src=${th} alt="" loading="lazy" />` : html`<span class=${"ws-ic " + kind}><${Icon} name=${ic} size=${14} /></span>`}<span class="ellipsis">${name}</span></span>
      <span class="ws-meta">${size(n.size)}</span></div>`;
  });
  const hiddenN = Object.keys((st.root && st.root.entries) || {}).filter(hidden).length;
  return html`<div class="wk-card ws-card"><div class="wk-h"><${Icon} name="hard-drive" size=${15} />Workspace
      ${generating ? html`<span class="ws-live"><i></i>${t("наживо")}</span>` : null}<span class="grow"></span>
      <button class="icon-btn sm" aria-label=${t("Оновити")} onClick=${async () => { await POST(`/api/v5/chats/${cid}/storage/refresh`); setTimeout(reload, 2500); }}><${Icon} name="refresh-cw" size=${13} /></button>
      <button class="icon-btn sm" aria-label=${t("Усе на ПК")} title=${t("Завантажити все на ПК")} disabled=${!all.length || busy} onClick=${() => download(null)}><${Icon} name="download" size=${13} /></button>
      <button class="icon-btn sm" aria-label=${t("Відкрити папку на ПК")} onClick=${() => POST(`/api/v5/chats/${cid}/storage/open`)}><${Icon} name="folder-open" size=${13} /></button></div>
    <div class="ws-quota1"><span>${hsize(st.size || 0)} / ${hsize(lb)}</span><span>${kfmt(st.files || 0)} / ${kfmt(lf)} files</span></div>
    <span class="ws-bar"><i style=${{ width: Math.max(pb, st.size ? 1 : 0) + "%" }} class=${pb > 85 ? "warn" : ""}></i></span>
    ${sel.size ? html`<div class="row" style="margin:8px 0 4px"><button class="btn sm accent" disabled=${busy} onClick=${() => download([...sel])}><${Icon} name="download" size=${13} />${t("Вибране на ПК")} (${sel.size})</button></div>` : null}
    ${all.length ? html`<div class="ws-tree">${tree(st.root, "", 0, false)}
        ${hiddenN ? html`<button class="ws-hidden" onClick=${() => setShowHidden(!showHidden)}><${Icon} name="chevron-right" size=${12} class=${cx("ws-chev", showHidden && "open")} />Hidden files</button>` : null}
        ${showHidden ? tree(st.root, "", 0, true) : null}</div>`
      : html`<div class="wk-empty" style="margin-top:6px">${st.root ? t("Поки порожньо.") : t("Відкрийте чат на arena.ai — розширення прочитає файли.")}</div>`}
  </div>`;
}
function findNode(root, path) { let n = root; for (const part of String(path).split("/")) { n = n && n.entries && n.entries[part]; } return n; }

// 6.5: конектори arena.ai — список з оригінальними значками; підключені вмикаються/вимикаються повзунком (як на сайті),
// а «+» біля непідключеного відкриває саме його підключення на arena.ai.
const GS = (n) => `https://www.gstatic.com/images/branding/product/2x/${n}_2020q4_48dp.png`;
const CN_ICON = { google_drive: GS("drive"), google_docs: GS("docs"), google_sheets: GS("sheets"), google_slides: GS("slides"), google_calendar: GS("calendar"), gmail: GS("gmail") };
const CN_DOMAIN = { github: "github.com", notion: "notion.so", linear: "linear.app", dropbox: "dropbox.com", vercel: "vercel.com", supabase: "supabase.com", slack: "slack.com",
  figma: "figma.com", jira: "atlassian.com", stripe: "stripe.com", hugging_face: "huggingface.co", cloudflare: "cloudflare.com", sentry: "sentry.io", asana: "asana.com", box: "box.com", canva: "canva.com" };
const cnSlug = (x) => String(x.slug || x.name || "").toLowerCase().replace(/[\s-]+/g, "_");
function CnIcon({ x }) {
  const cands = [x.icon_url, CN_ICON[cnSlug(x)], CN_DOMAIN[cnSlug(x)] ? `https://www.google.com/s2/favicons?domain=${CN_DOMAIN[cnSlug(x)]}&sz=64` : ""].filter(Boolean);
  const [i, setI] = useState(0);
  return html`<span class="cn-ic">${cands[i] ? html`<img src=${cands[i]} alt="" onError=${() => setI(i + 1)} />` : html`<${Icon} name=${x.custom ? (x.kind === "pc" ? "monitor" : "package") : "plug"} size=${14} />`}</span>`;
}
export function ConnectorsCard({ chat }) {
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState("");
  const load = async () => { try { setD(await GET(`/api/v5/chats/${chat.id}/connectors`, { quiet: true })); } catch (e) { /* ignore */ } };
  const refreshSite = () => POST("/api/v5/connectors/refresh", { chat: chat.id }, { quiet: true }).catch(() => {});
  useEffect(() => {
    load(); refreshSite();
    const off = onEvent((x) => { if (x.kind === "bridge" && x.data && x.data.kind === "connectors") load(); }); return off;
  }, [chat.id]);
  if (!d) return null;
  const site = [...(d.github ? [{ slug: "github", name: "GitHub", status: d.github === "installed" ? "connected" : d.github, icon_url: d.github_icon, enabled: null }] : []), ...(d.arena || []).filter((x) => cnSlug(x) !== "github")];
  const isOn = (x) => x.status === "connected" || x.status === "installed";
  const list = [...site.filter(isOn), ...site.filter((x) => !isOn(x))];
  const connect = async (x) => { setBusy(x.slug); try { await POST(`/api/v5/chats/${chat.id}/connectors/open-site`, { slug: x.slug, name: x.name }); toast(t("Відкриваю підключення «{n}» на arena.ai…", { n: x.name }), "ok"); } finally { setBusy(""); } };
  const toggle = async (x, v) => { setBusy(x.slug); try { const r = await POST(`/api/v5/chats/${chat.id}/connectors/toggle`, { slug: x.slug, name: x.name, on: v }); if (r.ok === false) toast(r.error || t("Не вдалося перемкнути на сайті"), "warn"); else load(); } finally { setBusy(""); } };
  return html`<div class="wk-card"><div class="wk-h"><${Icon} name="plug" size=${15} />${t("Конектори")}<span class="grow"></span>
      <button class="icon-btn sm" aria-label=${t("Оновити")} onClick=${() => { refreshSite(); setTimeout(load, 3500); }}><${Icon} name="refresh-cw" size=${13} /></button></div>
    ${list.map((x) => html`<div class=${cx("cn-row", isOn(x) && "on")} key=${x.slug}><${CnIcon} x=${x} />
        <span class="grow ellipsis cn-name">${x.name}</span>
        ${isOn(x) ? (x.enabled === null || x.enabled === undefined ? html`<span class="badge soft">${t("підключено")}</span>` : html`<${Switch} on=${!!x.enabled} onChange=${(v) => busy !== x.slug && toggle(x, v)} />`)
          : html`<button class="icon-btn sm cn-add" disabled=${busy === x.slug} aria-label=${t("Підключити на arena.ai")} title=${t("Підключити на arena.ai")} onClick=${() => connect(x)}><${Icon} name=${busy === x.slug ? "loader-circle" : "plus"} size=${14} class=${busy === x.slug ? "spin" : ""} /></button>`}</div>`)}
    ${!list.length ? html`<div class="wk-empty">${t("Розширення ще не прочитало конектори з arena.ai.")}</div>` : null}
  </div>`;
}

// ── смуга під полем вводу чату: модель, доступ цього чату, опції ──────────
export function ComposerChips({ chat, live, reload }) {
  const e = (live && live.engine) || chat.engine || { provider: "arena-agent" };
  const p = e.provider || "arena-agent";
  const setFlag = async (b) => { await POST(`/api/v5/chats/${chat.id}/flags`, b); reload(); };
  const setSet = async (b) => { await POST(`/api/v5/chats/${chat.id}/settings`, b); refresh(); reload(); };
  const linked = chat.arena && chat.arena.chat_id;
  const isAgent = p === "arena-agent";
  const agentMode = chat.agent_mode !== false;
  const agentic = isAgent || (SITES.includes(p) && agentMode);
  const plan = !!(live && live.plan_mode);
  const access = accessKey(chat.access || (store.state && store.state.access_mode) || "safe");
  const AC = ACCESS[access];
  const n = (agentic && plan ? 1 : 0) + (SITES.includes(p) && agentMode ? 1 : 0);
  const opts = (ev) => openMenu(ev, [
    { header: t("Опції чату") },
    ...(SITES.includes(p) ? [{ icon: "bot", label: t("Агент режим"), sub: t("працює з папками й ПК; без нього — простий чат"), toggle: agentMode, onClick: () => setSet({ agent_mode: !agentMode }) }] : []),
    ...(agentic ? [{ icon: "list-checks", label: t("За планом"), sub: t("агент спершу складе план"), toggle: plan, onClick: () => setFlag({ plan_mode: !plan }) }] : []),
    ...(!agentic ? [{ icon: "info", label: t("Простий чат"), sub: t("без папок і без доступу до ПК"), disabled: true }] : []),
  ], { width: 320, above: true });
  const value = { engine: e, opts: chat.provider_opts || {} };
  const onModel = async (v,guard) => {
   if(v.cli_overrides_patch){if(await patchConversation(chat.id,v.cli_overrides_patch,guard)){refresh();reload()}return}
   if(location.hash.replace(/^#/,"")!=="/chat/"+chat.id)return;
   if(JSON.stringify(v.engine)!==JSON.stringify(value.engine))await setFlag({ engine: v.engine });
   if(location.hash.replace(/^#/,"")!=="/chat/"+chat.id)return;
   const opts={...(v.opts||{})};delete opts.cli_overrides;await setSet({provider_opts:opts})
 };
  const locked = (linked && isAgent) || p === "arena" || !!chat.primary_side;
  return { pill: html`<${EngineBar} value=${value} onChange=${onModel} disabled=${locked} above />`,
    strip: html`
      <button class=${cx("strip-btn", "tone-" + AC.tone)} disabled=${!agentic} style=${agentic ? null : { opacity: .45 }} onClick=${(ev) => accessMenu(ev, access, (k) => setSet({ access: k }), true)}>
        <${Icon} name=${AC.icon} size=${14} /><span>${t(AC.title)}</span><${Icon} name="chevron-up" size=${12} class="chev" /></button>` };
}

// ── панель arena.ai: цей чат на сайті + додаткові чати (Battle · Side by Side · Direct) ──
const MODES = [
  { id: "battle", icon: "swords", title: "Battle", sub: "2 анонімні моделі — оберіть кращу" },
  { id: "side-by-side", icon: "columns-2", title: "Side by Side", sub: "2 моделі на ваш вибір" },
  { id: "direct", icon: "message-circle", title: "Direct", sub: "1 модель — звичайний чат" },
];
const MODALITY = [
  { id: "chat", out: "text", icon: "message-square-text", label: "Текст" },
  { id: "search", out: "search", icon: "search", label: "Пошук" },
  { id: "image", out: "image", icon: "image", label: "Зображення" },
  { id: "video", out: "video", icon: "video", label: "Відео" },
  { id: "webdev", out: "web", icon: "code-xml", label: "Вебкод" },
];
function modelsFor(modality) {
  const out = (MODALITY.find((m) => m.id === modality) || MODALITY[0]).out;
  return arenaModels().filter((m) => (m.outs && m.outs.length ? m.outs.includes(out) : out === "text" ? !m.image_out : out === "image" ? m.image_out : false))
    .sort((a, b) => (a.rank ?? 9999) - (b.rank ?? 9999));
}
function pickModel(ev, modality, value, onPick) { openArenaModelPicker(ev, modality, value, onPick); }
function ModelButton({ label, value, modality, onPick }) {
  const m = arenaModels().find((x) => x.id === value);
  return html`<button class="model-btn" onClick=${(e) => pickModel(e, modality, value, onPick)}>
    ${m ? html`<${BrandIcon} org=${m.org} name=${m.name} size=${22} />` : html`<span class="brand-ic arena" style="width:22px;height:22px"><${Icon} name="plus" size=${13} /></span>`}
    <span class="grow" style="min-width:0"><span class="ml">${label}</span><div class="ellipsis" style="font-weight:600;font-size:13px">${m ? m.name : t("Вибрати модель")}</div></span>
    <${Icon} name="chevrons-up-down" size=${14} class="muted" /></button>`;
}

function ArenaChatCard({ chat }) {
  const view = (store.state && store.state.bridge && store.state.bridge.arena) || {};
  const aid = chat.arena && chat.arena.chat_id;
  const r = aid ? view[aid] : null;
  if (!aid) return null;
  const h = !r ? ["", t("ще не бачили")] : r.health === "dead" ? ["bad", t("мертвий")] : r.health === "recovering" ? ["warn live", t("відновлюється")] : r.state === "generating" ? ["ok live", t("працює")] : ["ok", t("чекає")];
  const q = (r && r.queue) || [];
  return html`<div class="wk-card"><div class="wk-h"><${BrandIcon} provider="arena" size=${16} />${t("Цей чат на arena.ai")}<span class="grow"></span><span class=${"dot " + h[0]}></span><span class="muted" style="font-weight:500;font-size:12px">${h[1]}</span></div>
    <div class="row wrap" style="gap:6px">
      <button class="btn sm" onClick=${() => POST(`/api/chats/${chat.id}/open`).then(() => toast(t("Відкриваю вкладку arena.ai"), "ok"))}><${Icon} name="external-link" size=${13} />${t("Вкладка")}</button>
      <button class="btn sm" onClick=${() => POST("/api/ext2/queue", { arena_id: aid, text: "Продовжуй роботу з того місця, де зупинився. Якщо не памʼятаєш, що далі, — виконай `python3 hub.py next`.", source: "hub", mirror: false }).then(() => toast(t("«Продовжуй» у черзі"), "ok"))}><${Icon} name="play" size=${13} />${t("Продовжуй")}</button>
      <button class="btn sm ghost" onClick=${() => POST(`/api/v5/chats/${chat.id}/health`, { health: chat.health === "dead" ? "alive" : "dead" }).then(refresh)}><${Icon} name=${chat.health === "dead" ? "heart-pulse" : "skull"} size=${13} />${chat.health === "dead" ? t("Оживити") : t("Мертвий")}</button></div>
    ${q.length > 0 && html`<div style="margin-top:8px">${q.map((x, i) => html`<div class="queue-row" key=${x.id}><span class="badge">${i + 1}</span><span class="grow ellipsis">${(x.text || "").replace(/⟦hub[\s\S]*?⟦\/hub[^⟧]*⟧/g, "").trim() || t("📎 файли")}</span>
      <button class="icon-btn sm" aria-label=${t("Прибрати")} onClick=${() => POST(`/api/ext2/queue/${aid}/${x.id}`, { delete: true }).then(refresh)}><${Icon} name="x" size=${13} /></button></div>`)}</div>`}</div>`;
}

function SideAnswer({ s, p, side, win }) {
  const name = side === "a" ? s.name_a || (s.revealed || {}).a || t("Модель A") : s.name_b || (s.revealed || {}).b || t("Модель B");
  const org = side === "a" ? s.org_a : s.org_b;
  const [showR, setShowR] = useState(false);
  return html`<div class=${cx("sv-ans", win && "win")}>
    <div class="sv-ans-head">${org || (s.revealed || {})[side] ? html`<${BrandIcon} org=${org} name=${name} size=${15} />` : html`<span class="brand-ic letter" style="width:15px;height:15px;font-size:9px;background:var(--a1)">${side.toUpperCase()}</span>`}
      <span class="grow ellipsis">${name}</span>${p.status === "streaming" ? html`<span class="typing"><i></i><i></i><i></i></span>` : p.status === "error" ? html`<span class="badge bad">${t("помилка")}</span>` : null}
      ${p.text ? html`<button class="icon-btn sm" aria-label=${t("Копіювати")} onClick=${() => copy(p.text)}><${Icon} name="copy" size=${12} /></button>` : null}</div>
    ${p.reasoning ? html`<div class="muted" style="font-size:11.5px;cursor:pointer;margin-bottom:4px" onClick=${() => setShowR(!showR)}><${Icon} name="brain" size=${12} /> ${t("міркування")} ${showR ? "▾" : "▸"}</div>${showR ? html`<div class="thinking">${p.reasoning}</div>` : null}` : null}
    ${p.text ? html`<${Markdown} text=${p.text} live=${p.status === "streaming"} />` : p.error ? html`<div style="color:var(--bad);font-size:12.5px">${p.error}</div>` : !p.media.length ? html`<div class="skeleton" style="height:44px"></div>` : null}
    ${p.media && p.media.length ? html`<div class="sv-media">${p.media.map((u) => /\.(mp4|webm|mov)(\?|$)/i.test(u) || s.modality === "video" ? html`<video src=${u} controls loop muted playsinline></video>` : html`<a href=${u} target="_blank" rel="noopener"><img src=${u} loading="lazy" /></a>`)}</div>` : null}
    ${p.files && p.files.length ? html`<div class="muted" style="font-size:11px;margin-top:4px"><${Icon} name="hard-drive" size=${11} /> ${t("збережено в папку чату")}: ${p.files.length}</div>` : null}
  </div>`;
}
function SideView({ s, onBack }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const box = useRef(null), ta = useRef(null);
  useAutosize(ta, text, 140);
  useEffect(() => { const el = box.current && box.current.closest(".sp-body"); if (el) el.scrollTop = el.scrollHeight; }, [s.turns.length, JSON.stringify(s.turns.slice(-1).map((x) => [x.a && x.a.text.length, x.b && x.b.text.length]))]);
  const last = s.turns[s.turns.length - 1];
  const streaming = last && ((last.a && last.a.status === "streaming") || (last.b && last.b.status === "streaming"));
  const send = async () => { if (!text.trim() || busy) return; setBusy(true); try { await POST(`/api/v5/side/${s.id}/send`, { prompt: text }); setText(""); } finally { setBusy(false); } };
  const vote = (v) => POST(`/api/v5/side/${s.id}/vote`, { value: v });
  const menu = (e) => openMenu(e, [
    { icon: "folder-open", label: t("Відкрити папку на ПК"), onClick: () => POST(`/api/v5/side/${s.id}/open`) },
    { icon: s.archived ? "archive-restore" : "archive", label: s.archived ? t("Повернути з архіву") : t("Архівувати"), onClick: () => POST(`/api/v5/side/${s.id}/archive`, { on: !s.archived }) },
    "-",
    { icon: "trash-2", label: t("Видалити (і на сайті)"), danger: true, onClick: async () => { if (await confirmBox(t("Видалити чат?"), t("Чат буде видалено і в програмі, і на arena.ai."), t("Видалити"), true)) { await api("DELETE", `/api/v5/side/${s.id}`); onBack(); } } },
  ], { align: "right" });
  const M = MODES.find((m) => m.id === s.mode) || MODES[2];
  return html`<div class="side-view" ref=${box}>
    <div class="row"><button class="icon-btn sm" aria-label=${t("Назад")} onClick=${onBack}><${Icon} name="arrow-left" size=${15} /></button>
      <span class="badge soft"><${Icon} name=${M.icon} size=${12} />${M.title}</span><b class="grow ellipsis" style="font-size:13px">${s.title}</b>
      <button class="icon-btn sm" aria-label=${t("Ще…")} onClick=${menu}><${Icon} name="ellipsis" size=${15} /></button></div>
    ${s.turns.map((tn) => html`<div class="sv-turn" key=${tn.n}>
      <div class="sv-prompt">${tn.prompt}</div>
      <div class=${cx("sv-answers", tn.b && "two")}>
        <${SideAnswer} s=${s} p=${tn.a} side="a" win=${s.vote === "model_a" && tn === last} />
        ${tn.b && html`<${SideAnswer} s=${s} p=${tn.b} side="b" win=${s.vote === "model_b" && tn === last} />`}</div></div>`)}
    ${s.mode !== "direct" && last && !streaming && html`<div class="col" style="gap:6px"><div class="muted" style="font-size:12px">${s.vote ? t("Ваш голос враховано") : t("Яка відповідь краща?")}</div>
      <div class="vote-bar">${[["model_a", "← A"], ["tie", t("Нічия")], ["both_bad", t("Обидві погані")], ["model_b", "B →"]].map(([v, l]) => html`<button class=${cx(s.vote === v && "on")} onClick=${() => vote(v)}>${l}</button>`)}</div></div>`}
    <div class="sp-compose" style="padding:6px 0 0;border:0"><textarea ref=${ta} rows="1" value=${text} placeholder=${t("Продовжити цей чат…")} onInput=${(e) => setText(e.target.value)}
      onKeyDown=${(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}></textarea>
      <button class="send-btn" disabled=${!text.trim() || busy || streaming} onClick=${send} aria-label=${t("Надіслати")}><${Icon} name="arrow-up" size=${17} stroke=${2.3} /></button></div>
  </div>`;
}

export function ArenaTab({ chat }) {
  const [items, setItems] = useState(null);
  const [open, setOpen] = useState(null);
  const [mode, setMode] = useState(() => { try { return localStorage.getItem("hub5:sideMode") || "direct"; } catch (e) { return "direct"; } });
  const [modality, setModality] = useState("chat");
  const [ma, setMa] = useState("");
  const [mb, setMb] = useState("");
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const [showArch, setShowArch] = useState(false);
  const ta = useRef(null);
  useAutosize(ta, prompt, 160);
  const load = async () => { try { const r = await GET(`/api/v5/chats/${chat.id}/side`, { quiet: true }); setItems(r.items || []); } catch (e) { setItems([]); } };
  useEffect(() => { load(); setOpen(null); }, [chat.id]);
  useEffect(() => onEvent((d) => {
    if (d.kind !== "side" || (d.data || {}).chat !== chat.id) return;
    const ev = d.data;
    if (ev.kind === "deleted") { setItems((x) => (x || []).filter((s) => s.id !== ev.sid)); return; }
    if (ev.item) setItems((x) => { const l = [...(x || [])]; const i = l.findIndex((s) => s.id === ev.sid); if (i >= 0) l[i] = ev.item; else l.unshift(ev.item); return l; });
  }), [chat.id]);
  const avail = MODALITY.filter((m) => modelsFor(m.id).length);
  const setM = (m) => { setMode(m); try { localStorage.setItem("hub5:sideMode", m); } catch (e) { /* ignore */ } };
  const start = async () => {
    if (!prompt.trim() || busy) return;
    if (mode !== "battle" && !ma) return toast(t("Виберіть модель"), "warn");
    if (mode === "side-by-side" && !mb) return toast(t("Виберіть другу модель"), "warn");
    setBusy(true);
    try { const r = await POST(`/api/v5/chats/${chat.id}/side`, { mode, modality, model_a: ma, model_b: mb, prompt }); setPrompt(""); setItems((x) => [r.item, ...(x || [])]); setOpen(r.item.id); }
    finally { setBusy(false); }
  };
  const cur = open && (items || []).find((s) => s.id === open);
  if (cur) return html`<${SideView} s=${cur} onBack=${() => setOpen(null)} />`;
  const active = (items || []).filter((s) => !s.archived), arch = (items || []).filter((s) => s.archived);
  const row = (s) => { const M = MODES.find((m) => m.id === s.mode) || MODES[2]; const lt = s.turns[s.turns.length - 1]; const live = lt && ((lt.a && lt.a.status === "streaming") || (lt.b && lt.b.status === "streaming"));
    return html`<div class="side-row" key=${s.id} onClick=${() => setOpen(s.id)}><span class="sr-ic">${s.mode === "direct" && s.model_a ? html`<${BrandIcon} org=${s.org_a} name=${s.name_a} size=${18} />` : html`<${Icon} name=${M.icon} size=${15} />`}</span>
      <div class="grow" style="min-width:0"><div class="ellipsis" style="font-weight:600;font-size:13px">${s.title}</div><div class="muted ellipsis" style="font-size:11.5px">${M.title}${s.name_a ? " · " + s.name_a : ""}${s.name_b ? " vs " + s.name_b : ""}${s.by === "agent" ? " · " + t("запитав агент") : ""}</div></div>
      ${live ? html`<span class="typing"><i></i><i></i><i></i></span>` : html`<span class="muted" style="font-size:11px">${ago(s.updated_ts)}</span>`}</div>`; };
  return html`<div class="col" style="gap:12px">
    <${ArenaChatCard} chat=${chat} />
    <div class="wk-card"><div class="wk-h"><${Icon} name="circle-plus" size=${15} />${t("Додатковий чат arena.ai")}</div>
      <div class="mode-cards">${MODES.map((m) => html`<button class=${cx("mode-card", mode === m.id && "on")} onClick=${() => setM(m.id)}>
        <span class="mc-ic"><${Icon} name=${m.icon} size=${17} /></span><b>${m.title}</b></button>`)}</div>
      <div class="muted" style="font-size:12px;margin-top:7px">${t((MODES.find((x) => x.id === mode) || MODES[2]).sub)}</div>
      <div class="modality-row" style="margin-top:10px">${(avail.length ? avail : MODALITY.slice(0, 1)).map((m) => html`<button class=${cx(modality === m.id && "on")} onClick=${() => { setModality(m.id); setMa(""); setMb(""); }}><${Icon} name=${m.icon} size=${13} />${t(m.label)}</button>`)}</div>
      ${mode !== "battle" && html`<div class="col" style="gap:6px;margin-top:10px">
        <${ModelButton} label=${mode === "direct" ? t("Модель") : t("Модель A")} value=${ma} modality=${modality} onPick=${setMa} />
        ${mode === "side-by-side" && html`<${ModelButton} label=${t("Модель B")} value=${mb} modality=${modality} onPick=${setMb} />`}</div>`}
      <div class="sp-compose" style="padding:10px 0 0;border:0"><textarea ref=${ta} rows="2" value=${prompt} placeholder=${modality === "image" ? t("Опишіть зображення…") : modality === "video" ? t("Опишіть відео…") : t("Ваш запит…")}
        onInput=${(e) => setPrompt(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); start(); } }}></textarea>
        <button class="send-btn" disabled=${!prompt.trim() || busy} onClick=${start} aria-label=${t("Почати")}><${Icon} name=${busy ? "loader-circle" : "arrow-up"} class=${busy ? "spin" : ""} size=${17} stroke=${2.3} /></button></div>
      <div class="muted" style="font-size:11.5px;margin-top:6px">${t("Відповіді, зображення й відео зберігаються в папку чату («арена/»). Агент теж може сам питати моделі.")}</div></div>
    ${items === null ? html`<div class="skeleton" style="height:60px"></div>` : null}
    ${active.length > 0 && html`<div class="side-list">${active.map(row)}</div>`}
    ${arch.length > 0 && html`<button class="btn ghost sm" onClick=${() => setShowArch(!showArch)}><${Icon} name="archive" size=${13} />${t("Архів")} (${arch.length})<${Icon} name=${showArch ? "chevron-up" : "chevron-down"} size=${13} /></button>
      ${showArch && html`<div class="side-list">${arch.map(row)}</div>`}`}
  </div>`;
}

// ── 6.0: розмови з іншими ШІ прямо з чату агента ─────────────────────────────
export function useSideChats(cid) {
  const [items, setItems] = useState([]);
  const load = async () => { try { const r = await GET(`/api/v5/chats/${cid}/side`, { quiet: true }); setItems(r.items || []); } catch (e) { setItems([]); } };
  useEffect(() => { load(); }, [cid]);
  useEffect(() => onEvent((d) => {
    if (d.kind !== "side" || (d.data || {}).chat !== cid) return;
    const ev = d.data;
    if (ev.kind === "deleted") { setItems((x) => x.filter((s) => s.id !== ev.sid)); return; }
    if (ev.item) setItems((x) => { const l = [...x]; const i = l.findIndex((s) => s.id === ev.sid); if (i >= 0) l[i] = ev.item; else l.unshift(ev.item); return l; });
  }), [cid]);
  return [items, load];
}
const SIDE_SITES = [["deepseek", "DeepSeek"], ["qwen", "Qwen"], ["zai", "Z.ai · GLM"], ["aistudio", "Google AI Studio"], ["google", "Google AI Mode"]];
export const sideLabel = (s) => s.mode === "site" ? (SIDE_SITES.find((x) => x[0] === s.provider) || [0, s.provider])[1] + (s.model_a && s.model_a !== s.name_a ? "" : "")
  : s.mode === "direct" ? (s.name_a || "arena.ai") : s.mode === "battle" ? "Battle" : `${s.name_a || "A"} vs ${s.name_b || "B"}`;
const sideBrand = (s) => s.mode === "site" ? { provider: s.provider } : s.mode === "direct" && s.org_a ? { org: s.org_a, name: s.name_a } : { provider: "arena" };
// кнопка ліворуч від «Agent · arena.ai»: з ким говорить поле вводу — з агентом чи з іншою ШІ
export function SideTargetPill({ target, setTarget, items, openSide }) {
  const pick = (e) => {
    const anchor = e.currentTarget;
    openMenu(e, [
      { header: t("Кому писати") },
      { brand: { provider: "arena" }, label: t("Агент цього чату"), sub: t("основна робота"), radio: true, checked: !target, onClick: () => setTarget(null) },
      "-",
      { header: t("Поговорити з іншою ШІ"), headerHint: t("агент працює далі") },
      { brand: { provider: "arena" }, label: "arena.ai · Direct", sub: t("будь-яка модель arena.ai"), onClick: () => setTimeout(() => openArenaModelPicker({ currentTarget: anchor, preventDefault() {}, stopPropagation() {} }, "chat", "", (id) => {
          const m = arenaModels().find((x) => x.id === id); setTarget({ kind: "arena", model: id, name: m ? m.name : id, org: m && m.org }); }), 30) },
      ...SIDE_SITES.map(([id, name]) => ({ brand: { provider: id }, label: name, radio: true, checked: target && target.kind === "site" && target.provider === id && !target.sid,
        onClick: () => setTarget({ kind: "site", provider: id, name }) })),
      ...(items.length ? ["-", { header: t("Продовжити розмову") }, ...items.slice(0, 6).map((s) => ({ brand: sideBrand(s), label: s.title, sub: sideLabel(s),
        radio: true, checked: target && target.sid === s.id, onClick: () => openSide(s) }))] : []),
    ], { width: 320, above: true, cls: "side-menu" });
  };
  const brand = !target ? { provider: "arena" } : target.kind === "site" ? { provider: target.provider } : target.org ? { org: target.org, name: target.name } : { provider: "arena" };
  return html`<button class=${cx("side-pill", target && "on")} onClick=${pick} title=${t("Кому писати")}>
    ${target ? html`<${BrandIcon} ...${brand} size=${15} /><span class="ellipsis">${target.name || t("Інша ШІ")}</span>` : html`<${Icon} name="messages-square" size=${15} /><span>${t("Агент")}</span>`}
    <${Icon} name="chevron-down" size=${13} class="chev" /></button>`;
}
// розмова з іншою ШІ — показується замість стрічки агента, поки вибрана
export function SideThread({ s, onClose, onDelete }) {
  const box = useRef(null);
  const last = s.turns[s.turns.length - 1];
  useEffect(() => { const el = box.current && box.current.closest(".messages"); if (el) el.scrollTop = el.scrollHeight; }, [s.turns.length, last && last.a && last.a.text.length]);
  const menu = (e) => openMenu(e, [
    { icon: "folder-open", label: t("Відкрити папку на ПК"), onClick: () => POST(`/api/v5/side/${s.id}/open`) },
    "-",
    { icon: "trash-2", label: t("Видалити (і на сайті)"), danger: true, onClick: async () => { if (await confirmBox(t("Видалити розмову?"), t("Розмову буде видалено і в програмі, і на сайті ШІ. Файли в папці агента лишаться."), t("Видалити"), true)) { await api("DELETE", `/api/v5/side/${s.id}`); onDelete && onDelete(); } } },
  ], { align: "right" });
  return html`<div class="side-thread" ref=${box}>
    <div class="st-head"><button class="icon-btn sm" aria-label=${t("До агента")} onClick=${onClose}><${Icon} name="arrow-left" size=${15} /></button>
      <${BrandIcon} ...${sideBrand(s)} size=${18} /><div class="grow" style="min-width:0"><b class="ellipsis" style="display:block">${sideLabel(s)}</b><span class="muted ellipsis" style="display:block;font-size:11.5px">${t("окрема розмова · агент працює далі · зберігається в папці агента")}</span></div>
      <button class="icon-btn sm" aria-label=${t("Ще…")} onClick=${menu}><${Icon} name="ellipsis" size=${15} /></button></div>
    ${s.turns.map((tn) => html`<div class="st-turn" key=${tn.n}>
      <div class="msg user"><div class="bubble"><div class="user-text">${tn.prompt}</div></div></div>
      ${[["a", tn.a], ["b", tn.b]].filter(([, p]) => p).map(([k, p]) => html`<div class="msg ai" key=${k}><div class="bubble">
        ${p.status === "streaming" && !p.text ? html`<div class="typing-row"><span class="ring-loader" style="width:14px;height:14px"></span><span class="shiny">${p.phase || t("Думаю…")}</span></div>`
          : p.error ? html`<div class="provider-error"><${Icon} name="circle-alert" size=${16} /><div>${p.error}</div></div>` : html`<div class="md-wrap"><${Markdown} text=${p.text} live=${p.status === "streaming"} /></div>`}</div>
        <div class="msg-foot"><span class="who-tag"><${BrandIcon} ...${sideBrand(s)} size=${13} />${k === "b" ? s.name_b || "B" : sideLabel(s)}</span></div></div>`)}
    </div>`)}
  </div>`;
}
export function SideChatsCard({ items, openSide, cur }) {
  if (!items.length) return null;
  return html`<div class="wk-card"><div class="wk-h"><${Icon} name="messages-square" size=${15} />${t("Розмови з іншими ШІ")}<span class="grow"></span><span class="muted" style="font-size:12px">${items.length}</span></div>
    ${items.slice(0, 12).map((s) => { const lt = s.turns[s.turns.length - 1]; const busy = lt && ((lt.a && lt.a.status === "streaming") || (lt.b && lt.b.status === "streaming"));
      return html`<button class=${cx("side-row", cur === s.id && "on")} key=${s.id} onClick=${() => openSide(s)}><span class="sr-ic"><${BrandIcon} ...${sideBrand(s)} size=${17} /></span>
        <span class="grow" style="min-width:0;text-align:left"><span class="ellipsis" style="display:block;font-weight:580;font-size:13px">${s.title}</span><span class="muted ellipsis" style="display:block;font-size:11.5px">${sideLabel(s)} · ${s.turns.length} ${t("повід.")}</span></span>
        ${busy ? html`<span class="typing"><i></i><i></i><i></i></span>` : html`<span class="muted" style="font-size:11px">${ago(s.updated_ts)}</span>`}</button>`; })}</div>`;
}

// ── 6.0: хід доставки повідомлення агенту — одна «жива» картка під повідомленням ──
export function useDelivery(cid) {
  const [d, setD] = useState(null);
  useEffect(() => { let active = true; setD(null); GET(`/api/v5/chats/${cid}/delivery`, { quiet: true }).then((r) => { if (active) setD(r.delivery || null); }).catch(() => {}); return () => { active = false; }; }, [cid]);
  useEffect(() => onEvent((x) => { if (x.kind === "bridge" && x.data && x.data.kind === "delivery" && x.data.chat === cid) setD(x.data.delivery); }), [cid]);
  return d;
}
export function DeliveryCard({ d }) {
  const [open, setOpen] = useState(false);
  useTickLocal(1000, d && !d.finished);
  if (!d || !d.steps || !d.steps.length) return null;
  const done = !!d.finished, okk = d.ok;
  const last = d.steps[d.steps.length - 1];
  const secs = Math.max(0, Math.round((done ? d.finished : Date.now() / 1000) - d.started));
  return html`<div class=${cx("delivery", done && "done", done && !okk && "bad")}>
    <button class="dl-head" onClick=${() => setOpen(!open)}>
      ${!done ? html`<span class="ring-loader" style="width:14px;height:14px"></span>` : okk ? html`<${Icon} name="circle-check" size=${15} class="ok" />` : html`<${Icon} name="circle-alert" size=${15} class="bad" />`}
      <span class=${cx("grow ellipsis", !done && "shiny")}>${done ? (okk ? (d.type === "new_agent" ? t("Агента запрошено") : t("Повідомлення доставлено агенту")) : last.text) : last.text}</span>
      <span class="muted dl-t">${secs} ${t("с")}</span><${Icon} name="chevron-down" size=${14} class=${cx("chev", open && "open")} /></button>
    ${open || !done ? html`<div class="dl-steps">${d.steps.map((x, i) => html`<div class=${"dl-step " + x.state} key=${i}>
      <span class="dl-dot">${x.state === "doing" ? html`<span class="ring-loader" style="width:11px;height:11px"></span>` : x.state === "error" || x.state === "interrupted" ? html`<${Icon} name="x" size=${11} />` : html`<${Icon} name="check" size=${11} />`}</span>
      <span class="grow">${x.text}</span><time>${clock(x.ts)}</time></div>`)}</div>` : null}
  </div>`;
}
function useTickLocal(ms, on) { const [, s] = useState(0); useEffect(() => { if (!on) return; const i = setInterval(() => s((x) => x + 1), ms); return () => clearInterval(i); }, [on]); }

function TransfersCard({ cid }) {
  const [items, setItems] = useState([]);
  const [expanded, setExpanded] = useState(false);
  const load = async () => { try { const r = await GET(`/api/v5/chats/${cid}/transfers`, { quiet: true }); setItems(r.items || []); } catch (e) { /* retry on next transfer event */ } };
  useEffect(() => {
    setItems([]); load();
    return onEvent((ev) => {
      if (ev.kind !== "transfer" || !ev.data || ev.data.chat !== cid || !ev.data.item) return;
      const item = ev.data.item;
      setItems((prev) => [item, ...prev.filter((x) => x.id !== item.id)].sort((a, b) => (b.updated || 0) - (a.updated || 0)));
    });
  }, [cid]);
  const shown = expanded ? items : items.slice(0, 8);
  const status = (s) => s === "done" ? ["ok", t("Готово")] : s === "partial" ? ["warn", t("Частково")] : s === "failed" ? ["bad", t("Помилка")] : s === "cancelled" ? ["muted", t("Скасовано")] : s === "queued" ? ["muted", t("У черзі")] : ["acc", t("У процесі")];
  const pct = (x) => x.total > 0 ? Math.min(100, Math.round(100 * (x.done || 0) / x.total)) : x.total_files > 0 ? Math.min(100, Math.round(100 * (x.done_files || 0) / x.total_files)) : x.status === "done" ? 100 : 0;
  const progress = (x) => x.total > 0 ? `${size(x.done || 0)} / ${size(x.total)}` : x.total_files ? `${x.done_files || 0} / ${x.total_files} ${t("файлів")}` : "";
  return html`<div class="wk-card transfer-card">
    <div class="wk-h"><${Icon} name="arrow-down-up" size=${15} />${t("Завантаження й передачі")}<span class="grow"></span><span class="muted" style="font-size:11px">${items.length}</span></div>
    ${!items.length ? html`<div class="wk-empty">${t("Ще немає переданих файлів")}</div>` : html`<div class="transfer-list" style=${{ display: "flex", flexDirection: "column", gap: "8px" }}>
      ${shown.map((x) => { const [tone, label] = status(x.status); const p = pct(x); return html`<div class="transfer-item" key=${x.id} style=${{ paddingBottom: "7px", borderBottom: "1px solid var(--border)" }}>
        <div class="transfer-head" style=${{ display: "flex", alignItems: "center", gap: "7px" }}><span class=${"feed-ic " + (x.direction === "download" ? "ok" : "acc")}><${Icon} name=${x.direction === "download" ? "download" : "upload"} size=${12} /></span>
          <div class="grow" style="min-width:0"><div class="ellipsis" title=${x.name}>${x.name}</div><div class="muted ellipsis" style="font-size:11px">${x.current ? t("Файл: {name}", { name: x.current }) : (x.detail || progress(x))}</div></div>
          <span class=${"badge " + tone}>${label}</span></div>
        ${x.status === "running" || x.status === "queued" ? html`<span class="ws-bar transfer-bar"><i style=${{ width: p + "%" }}></i></span>` : null}
        ${x.error ? html`<div class="muted" style="font-size:11px;color:var(--bad);margin-left:28px">${x.error}</div>` : null}
      </div>`; })}
      ${items.length > 8 ? html`<button class="btn sm ghost" onClick=${() => setExpanded(!expanded)}>${expanded ? t("Згорнути") : t("Показати всі ({n})", { n: items.length })}</button>` : null}
    </div>`}
  </div>`;
}

// права панель чату (6.0: без вкладок) — передавання файлів, файли агента, план, конектори, додаткові чати
export function SidePanel({ chat, live, reload, onClose, arena, sideItems, openSide, curSide, generating }) {
  return html`<aside class="side-panel">
    <div class="sp-head"><div class="sp-title"><${Icon} name="layout-panel-left" size=${15} />${t("Робота агента")}</div>
      <button class="icon-btn sm" aria-label=${t("Сховати панель")} onClick=${onClose}><${Icon} name="panel-right-close" size=${15} /></button></div>
    <div class="sp-body">
      <${PlanCard} plan=${live && live.plan} planMode=${live && live.plan_mode} />
      ${arena ? html`<${StorageCard} live=${live} cid=${chat.id} reload=${reload} generating=${generating} />` : null}
      ${arena ? html`<${ConnectorsCard} chat=${chat} />` : null}
      ${live && live.local && live.local.running ? html`<button class="btn sm" onClick=${() => POST(`/api/v5/chats/${chat.id}/local/stop`)}><${Icon} name="circle-stop" size=${13} />${t("Зупинити агента")}</button>` : null}
      ${live && live.local && live.local.error ? html`<div class="wk-note bad">${live.local.error}</div>` : null}
    </div></aside>`;
}
