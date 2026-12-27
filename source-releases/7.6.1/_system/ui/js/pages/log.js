// Журнал і зміни: що агенти змінили у файлах (сьогодні й раніше), журнал дій (найсвіжіше внизу — гортаєте вгору до старих), черга команд ПК
import { html, useState, useEffect, useRef, useMemo, useStore, Icon, GET, POST, onEvent, cx, Empty, ago, clock, size, openModal, Modal, Select, copy } from "../lib.js";
import { t } from "../i18n.js";
import { DiffReview } from "../kit.js";

const KINDS = () => [["", t("Усе")], ["shell", t("Команди")], ["file", t("Файли")], ["chats", t("Чати")], ["crew", t("Команда")], ["bridge", t("Розширення")], ["approval", t("Дозволи")], ["security", t("Безпека")], ["system", t("Система")]];   // 6.3
const ST = () => ({ ok: ["ok", t("ок")], warn: ["warn", t("увага")], error: ["bad", t("помилка")], denied: ["bad", t("відмова")], pending: ["info", t("очікує")] });
const CK = { created: ["file-plus", "створено"], modified: ["file-diff", "змінено"], deleted: ["file-x", "видалено"] };

function DiffModal({ ch }) {
  const [d, setD] = useState(null);
  useEffect(() => { GET(`/api/v5/changes/diff/${ch.id}`).then(setD).catch(() => setD({ diff: "", before: "" })); }, []);
  const lines = d && d.diff ? d.diff.split("\n") : [];
  return html`<${Modal} title=${ch.rel} icon=${CK[ch.kind][0]} wide foot=${html`<button class="btn" onClick=${() => POST("/api/v5/open-path", { path: ch.kind === "deleted" ? ch.root : ch.path }, { quiet: true }).catch(() => copy(ch.path))}><${Icon} name="folder-open" />${t("Відкрити")}</button>`}>
    <div class="row wrap"><span class=${"badge " + (ch.kind === "deleted" ? "bad" : ch.kind === "created" ? "ok" : "info")}>${t(CK[ch.kind][1])}</span>
      <span class="muted">${ch.actor || t("невідомо")}</span><span class="muted">· ${clock(ch.ts)}</span>${ch.size != null ? html`<span class="muted">· ${size(ch.size)}</span>` : null}
      ${ch.added || ch.removed ? html`<span class="chg-num"><span class="p">+${ch.added}</span> <span class="m">−${ch.removed}</span></span>` : null}</div>
    ${d === null ? html`<div class="skeleton" style="height:200px"></div>`
      : lines.length ? html`<${DiffReview} text=${d.diff} title=${ch.rel} />`
      : d.before ? html`<div class="muted" style="font-size:12.5px">${t("Вміст файлу перед видаленням:")}</div><div class="diff">${d.before.split("\n").map((l) => html`<div class="del">${l}</div>`)}</div>`
      : html`<div class="muted">${ch.kind === "created" ? t("Новий файл (не текстовий або завеликий для перегляду).") : t("Вміст до зміни невідомий — програма почне показувати різницю з наступної зміни цього файлу.")}</div>`}
  </${Modal}>`;
}

function Changes() {
  const [data, setData] = useState(null);
  const [day, setDay] = useState("");
  const [q, setQ] = useState("");
  const [kind, setKind] = useState("");
  const load = () => GET(`/api/v5/changes${day ? "?day=" + day : ""}`, { quiet: true }).then(setData).catch(() => setData({ items: [], days: [] }));
  useEffect(() => { load(); }, [day]);
  useEffect(() => onEvent((d) => { if (d.kind === "change" && !day) load(); }), [day]);
  const items = (data && data.items) || [];
  const tq = q.trim().toLowerCase();
  const list = items.filter((x) => (!kind || x.kind === kind) && (!tq || (x.rel + " " + x.actor).toLowerCase().includes(tq)));
  const groups = useMemo(() => { const m = new Map(); for (const x of [...list].reverse()) { const g = x.folder || t("інше"); if (!m.has(g)) m.set(g, []); m.get(g).push(x); } return m; }, [data, tq, kind]);
  const cnt = (k) => items.filter((x) => x.kind === k).length;
  return html`<div>
    <div class="mini-stats stagger">
      ${[["created", "file-plus", "Створено", "ok"], ["modified", "file-diff", "Змінено", "info"], ["deleted", "file-x", "Видалено", "bad"]].map(([k, ic, l, c]) => html`<div class=${cx("card mini-stat glow hover", kind === k && "on")} onClick=${() => setKind(kind === k ? "" : k)}>
        <div class="l"><${Icon} name=${ic} size=${14} style=${{ color: `var(--${c})` }} />${t(l)}</div><div class="v">${cnt(k)}</div></div>`)}
      <div class="card mini-stat"><div class="l"><${Icon} name="folder-tree" size=${14} />${t("Папок під наглядом")}</div><div class="v">${(data && data.roots || []).length}</div></div>
    </div>
    <div class="row" style="margin-bottom:12px;gap:10px;flex-wrap:wrap">
      <div style="width:200px"><${Select} value=${day} onChange=${setDay} icon="calendar" options=${[{ value: "", label: t("Сьогодні") }, ...((data && data.days) || []).slice(1).map((d) => ({ value: d, label: d }))]} /></div>
      <div class="search grow"><${Icon} name="search" /><input class="input" placeholder=${t("Файл або агент…")} value=${q} onInput=${(e) => setQ(e.target.value)} /></div>
      <button class="btn" onClick=${() => POST("/api/v5/changes/rescan").then(() => setTimeout(load, 2500))}><${Icon} name="refresh-cw" size=${15} />${t("Перевірити зараз")}</button>
    </div>
    ${data === null ? html`<div class="skeleton" style="height:160px"></div>` : !list.length ? html`<div class="card"><${Empty} icon="file-search" title=${t("Змін ще немає")}
        text=${t("Тут зʼявиться все, що агенти створюють, змінюють і видаляють у папках, до яких мають доступ. Видалені файли — напівпрозорі.")} /></div>`
      : [...groups.entries()].map(([g, rows]) => html`<div class="card chg-folder" key=${g}>
        <div class="chg-folder-head"><${Icon} name="folder" size=${15} style="color:var(--accent)" />${g}<span class="badge">${rows.length}</span></div>
        ${rows.map((x) => html`<div class=${cx("chg-row", x.kind)} key=${x.id} onClick=${() => openModal(() => html`<${DiffModal} ch=${x} />`)}>
          <span class=${"chg-kind " + x.kind}><${Icon} name=${CK[x.kind][0]} size=${14} /></span>
          <span class="chg-path grow ellipsis">${x.rel}</span>
          ${x.added || x.removed ? html`<span class="chg-num"><span class="p">+${x.added}</span> <span class="m">−${x.removed}</span></span>` : null}
          <span class="muted ellipsis" style="max-width:180px;font-size:12px">${x.actor}</span>
          <span class="muted" style="font-size:12px;white-space:nowrap">${clock(x.ts)}</span></div>`)}
      </div>`)}
  </div>`;
}

function Journal() {
  const [kind, setKind] = useState("");
  const [q, setQ] = useState("");
  const [rows, setRows] = useState(null);
  const box = useRef(null);
  const stick = useRef(true);
  const load = () => GET(`/api/log?limit=500&kind=${kind}&q=${encodeURIComponent(q)}`, { quiet: true })
    .then((r) => { const list = (r.records || []).slice(); list.sort((a, b) => String(a.time || a.ts).localeCompare(String(b.time || b.ts))); setRows(list); stick.current = true; }).catch(() => setRows([]));
  useEffect(() => { load(); }, [kind, q]);
  useEffect(() => onEvent((d) => { if (d.kind === "log" && (!kind || d.data.kind === kind)) setRows((r) => [...(r || []), d.data].slice(-800)); }), [kind]);
  useEffect(() => { const el = box.current; if (el && stick.current) el.scrollTop = el.scrollHeight; }, [rows]);
  const onScroll = () => { const el = box.current; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60; };
  return html`<div>
    <div class="row" style="margin-bottom:12px;gap:10px;flex-wrap:wrap"><div class="seg">${KINDS().map(([k, l]) => html`<button class=${cx(kind === k && "on")} onClick=${() => setKind(k)}>${l}</button>`)}</div>
      <div class="search grow"><${Icon} name="search" /><input class="input" placeholder=${t("Пошук у журналі…")} value=${q} onInput=${(e) => setQ(e.target.value)} /></div></div>
    <div class="card log-scroll" ref=${box} onScroll=${onScroll}>${rows === null ? html`<div class="skeleton" style="height:200px;margin:12px"></div>` : rows.length ? rows.map((r, i) => { const s = ST()[r.status] || ST().ok; return html`<div class="log-row" key=${i}>
        <time>${String(r.time || r.ts || "").slice(11, 19) || "—"}</time><span><span class="badge">${r.kind}</span></span>
        <span style="word-break:break-word">${r.text}</span><span class=${"badge " + s[0]}>${s[1]}</span></div>`; })
      : html`<${Empty} icon="scroll-text" title=${t("Записів немає")} />`}</div>
    <div class="muted" style="font-size:12px;margin-top:8px">${t("Найсвіжіше — внизу; гортайте вгору, щоб побачити старіше.")}</div>
  </div>`;
}

function Queue() {
  const { state } = useStore();
  const ex = state.exec;
  return html`<div>
    <div class="mini-stats stagger">
      <div class="card mini-stat"><div class="l"><${Icon} name="play" size=${14} />${t("Виконується")}</div><div class="v">${ex.running.length}<span class="muted" style="font-size:14px">/${ex.max_parallel}</span></div></div>
      <div class="card mini-stat"><div class="l"><${Icon} name="hourglass" size=${14} />${t("У черзі")}</div><div class="v">${ex.queued.length}</div></div>
      <div class="card mini-stat"><div class="l"><${Icon} name="copy" size=${14} />${t("Повтори відсічено")}</div><div class="v">${ex.stats.shared + ex.stats.cached}</div></div>
      <div class="card mini-stat"><div class="l"><${Icon} name="cpu" size=${14} />CPU</div><div class="v">${ex.cpu}%</div></div>
    </div>
    <div class="card pad">${ex.running.length || ex.queued.length ? html`
      ${ex.running.map((r) => html`<div class="queue-row"><${Icon} name="loader-circle" class="spin" size=${14} style="color:var(--accent)" /><b style="white-space:nowrap">${r.actor}</b><span class="mono grow ellipsis">${r.label}</span><span class="muted">${t("{n} с", { n: r.seconds })}</span></div>`)}
      ${ex.queued.map((r) => html`<div class="queue-row"><${Icon} name="clock" size=${14} class="muted" /><b style="white-space:nowrap">${r.actor}</b><span class="mono grow ellipsis">${r.label}</span><span class="muted">${t("чекає {n} с", { n: r.seconds })}</span></div>`)}`
      : html`<${Empty} icon="square-terminal" title=${t("Черга порожня")} text=${t("Одночасно виконується не більше {n} команд агентів; однакові не повторюються, а при перевантаженні CPU нові чекають.", { n: ex.max_parallel })} />`}</div>
  </div>`;
}

// 5.8: діагностика — що робить програма, розширення Chrome, ШІ-агенти й моделі, наживо
const DSRC = () => [["", t("Усе"), "list"], ["hub", t("Програма"), "cpu"], ["ext", t("Розширення"), "puzzle"], ["agent", t("Агенти"), "bot"], ["model", t("Моделі"), "sparkles"], ["chat", t("Чати"), "message-circle"]];
const DLVL = { ok: "ok", info: "", warn: "warn", error: "bad" };
function Diagnostics() {
  const [items, setItems] = useState([]);
  const [snap, setSnap] = useState(null);
  const [src, setSrc] = useState("");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(null);
  const box = useRef(null);
  const stick = useRef(true);
  const last = useRef(0);
  const load = async () => {
    try {
      const d = await GET(`/api/v5/diag?since=${last.current}&limit=800`, { quiet: true });
      if (d.events.length) { last.current = d.events[d.events.length - 1].n; setItems((x) => [...x, ...d.events].slice(-1500)); }
      setSnap(d.snapshot);
    } catch (e) { /* offline */ }
  };
  useEffect(() => { load(); const iv = setInterval(load, 2500); const off = onEvent((e) => { if (e.kind === "diag") load(); }); return () => { clearInterval(iv); off(); }; }, []);
  useEffect(() => { const el = box.current; if (el && stick.current) el.scrollTop = el.scrollHeight; }, [items, src, q]);
  const shown = items.filter((r) => (!src || r.src === src) && (!q || JSON.stringify(r).toLowerCase().includes(q.toLowerCase())));
  const ext = snap && snap.extension || {};
  const copyAll = () => { copy(shown.map((r) => `${r.t} [${r.src}] ${r.lvl.toUpperCase()} ${r.msg}${r.data ? " " + JSON.stringify(r.data) : ""}`).join("\n")); };
  return html`<div class="diag">
    <div class="diag-snap">
      <span class=${cx("badge", ext.connected ? "ok" : "bad")}><${Icon} name="puzzle" size=${13} />${ext.connected ? t("розширення на звʼязку") : t("розширення не відповідає")}${ext.version ? " · " + ext.version : ""}</span>
      <span class="badge"><${Icon} name="app-window" size=${13} />${t("вкладок arena.ai з чатами")}: ${(snap && snap.arena_tabs || []).length}</span>
      <span class=${cx("badge", (snap && snap.pending_commands || []).length && "warn")}><${Icon} name="list-todo" size=${13} />${t("команд у роботі")}: ${(snap && snap.pending_commands || []).length}</span>
      <span class="grow"></span>
      <button class="btn ghost sm" onClick=${copyAll}><${Icon} name="copy" size=${13} />${t("Копіювати")}</button>
    </div>
    <div class="row" style="gap:8px;margin:10px 0">
      <div class="seg">${DSRC().map(([k, l, ic]) => html`<button class=${cx(src === k && "on")} onClick=${() => setSrc(k)}><${Icon} name=${ic} size=${13} />${l}</button>`)}</div>
      <div class="dr-search grow" style="margin:0"><${Icon} name="search" size=${14} /><input placeholder=${t("Пошук у журналі…")} value=${q} onInput=${(e) => setQ(e.target.value)} /></div>
    </div>
    <div class="diag-list" ref=${box} onScroll=${(e) => { const el = e.currentTarget; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40; }}>
      ${shown.map((r) => html`<div class=${cx("diag-row", "l-" + r.lvl, open === r.n && "open")} key=${r.n} onClick=${() => setOpen(open === r.n ? null : r.n)}>
        <span class="dt">${r.t}</span><span class=${cx("ds", "s-" + r.src)}>${(DSRC().find((x) => x[0] === r.src) || [0, r.src])[1]}</span>
        <span class="dm">${r.msg}</span>
        ${open === r.n && r.data ? html`<pre class="dd">${JSON.stringify(r.data, null, 2)}</pre>` : r.data ? html`<${Icon} name="chevron-down" size=${12} class="muted" />` : null}</div>`)}
      ${!shown.length ? html`<${Empty} icon="activity" title=${t("Поки що порожньо")} text=${t("Тут наживо зʼявляться дії програми, розширення й агентів.")} />` : null}
    </div>
    <div class="muted" style="font-size:11.5px;margin-top:6px">${t("Файл журналу")}: <code>_system/data/logs/diag-*.jsonl</code></div>
  </div>`;
}

export function LogPage({ tab: t0 }) {
  const [tab, setTab] = useState(t0 && ["changes", "journal", "queue", "diag"].includes(t0) ? t0 : "changes");
  const { state } = useStore();
  const q = (state.exec && state.exec.queued.length) || 0;
  return html`<div class="page"><div class="page-inner">
    <div class="page-head"><div class="grow"><h1 class="page-title">${t("Журнал і зміни")}</h1>
      <div class="page-sub">${t("Що агенти зробили з вашими файлами, усі їхні дії на ПК і черга команд.")}</div></div></div>
    <div class="tabs">${[["changes", "file-diff", t("Зміни файлів")], ["journal", "scroll-text", t("Журнал дій")], ["queue", "square-terminal", t("Черга команд")], ["diag", "activity", t("Діагностика")]].map(([k, ic, l]) => html`<button class=${cx("tab", tab === k && "on")} onClick=${() => setTab(k)}>
      <${Icon} name=${ic} size=${15} />${l}${k === "queue" && q ? html`<span class="badge accent">${q}</span>` : null}</button>`)}</div>
    ${tab === "changes" ? html`<${Changes} />` : tab === "journal" ? html`<${Journal} />` : tab === "diag" ? html`<${Diagnostics} />` : html`<${Queue} />`}
  </div></div>`;
}
