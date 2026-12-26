import { refreshNativeCatalog, modelCatalogStatus, modelCatalogSummary, refreshTitle } from "../wb-model-catalog.js";
// WorkBuddy · лише читання локальних даних WorkBuddy (без запуску самої програми).
// Джерело: %USERPROFILE%\.workbuddy-ai. Нічого не змінює й не використовує акаунт WorkBuddy.
import { html, useState, useEffect, Icon, BrandIcon, GET, POST, cx, nav, toast, Markdown, copy } from "../lib.js";
import { wbLoginFlow } from "../wb-login.js";
import { getLang } from "../i18n.js";
import { gatewayHint, gatewayRowHint } from "../wb-gateway-ui.js";

const L = (uk, en) => (getLang() === "en" ? en : uk);
const num = (n) => (n === null || n === undefined || n === "" || Number.isNaN(Number(n)) ? "—" : Number(n).toLocaleString(getLang() === "en" ? "en-US" : "uk-UA"));
const dateStr = (v) => {
  if (!v) return "—";
  const d = new Date(typeof v === "number" ? v : /^\d+$/.test(String(v)) ? Number(v) : v);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString(getLang() === "en" ? "en-GB" : "uk-UA", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
};
const bytes = (n) => {
  n = Number(n) || 0;
  if (n < 1024) return n + " B";
  if (n < 1048576) return (n / 1024).toFixed(0) + " KB";
  return (n / 1048576).toFixed(1) + " MB";
};

function Stat({ icon, label, value, hint, tone }) {
  return html`<div class="card pad" style="display:flex;gap:12px;align-items:flex-start;min-width:0">
    <div style=${"width:34px;height:34px;border-radius:10px;display:grid;place-items:center;flex:none;background:" + (tone === "ok" ? "var(--ok-soft);color:var(--ok)" : tone === "warn" ? "var(--warn-soft);color:var(--warn)" : "var(--accent-soft);color:var(--accent)")}><${Icon} name=${icon} size=${17} /></div>
    <div class="grow" style="min-width:0">
      <div style="font-size:20px;font-weight:680;letter-spacing:-.02em;line-height:1.15">${value}</div>
      <div style="font-size:12.5px;font-weight:560;margin-top:2px">${label}</div>
      ${hint && html`<div class="muted" style="font-size:11.5px;line-height:1.35;margin-top:2px">${hint}</div>`}
    </div>
  </div>`;
}

// ── Ліниве дозавантаження списків (щоб не лагало на сотнях карток) ──────────
function useChunk(total, step = 60) {
  const [n, setN] = useState(step);
  useEffect(() => { setN(step); }, [total, step]);
  const more = () => setN((v) => Math.min(total, v + step));
  useEffect(() => {
    if (n >= total) return;
    let alive = true;
    const mark = document.createElement("div");
    mark.style.height = "1px";
    const box = document.querySelector(".page-inner") || document.body;
    box.appendChild(mark);
    const io = new IntersectionObserver((es) => { if (alive && es.some((e) => e.isIntersecting)) setN((v) => Math.min(total, v + step)); }, { rootMargin: "600px 0px" });
    io.observe(mark);
    return () => { alive = false; io.disconnect(); mark.remove(); };
  }, [n, total, step]);
  return [Math.min(n, total), more];
}

// ── Чати ────────────────────────────────────────────────────────────────────
const STEP_ICON = { "Run checks": "terminal", "Run command": "terminal", "View files": "eye", "Viewed image": "image", "Modify": "pencil", "Search files": "search", "Presented files": "paperclip", "Web search": "globe" };
const dayOf = (ts) => { const d = new Date(Number(ts) || 0); return Number.isNaN(d.getTime()) ? "" : d.toDateString(); };
const dayLabel = (ts) => {
  const d = new Date(Number(ts) || 0);
  if (Number.isNaN(d.getTime())) return "";
  const today = new Date(), yest = new Date(Date.now() - 86400000);
  if (d.toDateString() === today.toDateString()) return L("Сьогодні", "Today");
  if (d.toDateString() === yest.toDateString()) return L("Вчора", "Yesterday");
  return d.toLocaleDateString(getLang() === "en" ? "en-GB" : "uk-UA", { day: "2-digit", month: "long", year: d.getFullYear() === today.getFullYear() ? undefined : "numeric" });
};
function stepSummary(items) {
  const titles = [...new Set(items.map((t) => t.title || "Tool"))];
  const files = [...new Set(items.map((t) => t.file).filter(Boolean))];
  const text = titles.join(", ") + (files.length ? ": " + files.slice(0, 4).join(", ") + (files.length > 4 ? " +" + (files.length - 4) : "") : "");
  return { text, icon: STEP_ICON[titles[0]] || "wrench" };
}
function buildRows(messages) {
  const rows = [];
  let steps = [], lastDay = "";
  const flush = () => { if (steps.length) { rows.push({ kind: "steps", items: steps, key: "s" + steps[0]._i }); steps = []; } };
  messages.forEach((m, i) => {
    const day = dayOf(m.ts);
    if (m.role !== "tool" && day && day !== lastDay) {
      flush();
      rows.push({ kind: "sep", label: dayLabel(m.ts), key: "d" + i });
      lastDay = day;
    }
    if (m.role === "tool") { steps.push({ ...m, _i: i }); return; }
    flush();
    rows.push({ kind: "msg", m, key: "m" + i });
  });
  flush();
  return rows;
}
function Transcript({ chat }) {
  const rows = buildRows(chat.messages || []);
  return html`<div class="wb-transcript" style="display:flex;flex-direction:column;gap:16px">
    ${rows.map((r) => {
      if (r.kind === "sep") return html`<div class="day-sep" key=${r.key}><span>${r.label}</span></div>`;
      if (r.kind === "steps") {
        const s = stepSummary(r.items);
        return html`<details class="wb-step" key=${r.key} style="margin:0 0 0 2px;color:var(--text-3)">
          <summary style="cursor:pointer;list-style:none;display:inline-flex;gap:8px;align-items:center;font-size:13px;padding:2px 0;user-select:none">
            <${Icon} name=${s.icon} size=${15} /><span>${s.text}</span>
          </summary>
          <div style="margin:6px 0 2px 23px;display:flex;flex-direction:column;gap:3px">
            ${r.items.map((t) => html`<div key=${t._i} class="ellipsis" style="font:11.5px var(--mono)" title=${t.text}>${t.name}${t.text ? " · " + t.text : ""}</div>`)}
          </div>
        </details>`;
      }
      const m = r.m;
      if (m.role === "user") return html`<div class="msg user" key=${r.key}><div class="bubble"><div class="user-text">${m.text}</div></div></div>`;
      return html`<div class="msg ai" key=${r.key}><div class="bubble"><div class="md-wrap" style="white-space:pre-wrap">${m.text}</div></div></div>`;
    })}
  </div>`;
}

function ResumeCliButton({sid}) {
  const [busy,setBusy]=useState(false);
  const resume=async()=>{
    if(busy)return;
    setBusy(true);
    try {
      await POST("/api/wb/chats/"+encodeURIComponent(sid)+"/resume-cli",{});
      toast(L("Відкрито CLI з ID цієї сесії. Сам CLI покаже, чи може її відновити. Копію не створено.",
              "Opened CLI with this session ID. The CLI will report whether it can resume it. No copy was created."),"info",8000);
    } finally { setBusy(false); }
  };
  return html`<button class="btn sm accent" disabled=${busy} title=${L("Відновити оригінальну сесію через офіційний CLI, якщо ID сумісний. Закрийте WorkBuddy перед цим.","Resume the original session in the official CLI if the ID is compatible. Close WorkBuddy first.")} onClick=${resume}><${Icon} name="play" size=${13}/>${L("Відновити в CLI","Resume in CLI")}</button>`;
}
// Session-local composer state. Never append messages to WorkBuddy storage or replay a
// request on remount; the first-party CLI owns the original transcript.
const resumeDrafts = new Map();
function resumeState(sid) {
  if(!resumeDrafts.has(sid))resumeDrafts.set(sid,{draft:"",busy:false,reply:null,error:""});
  return resumeDrafts.get(sid);
}
function ResumeComposer({sid}) {
  const [current,setCurrent]=useState(()=>({...resumeState(sid)}));
  useEffect(()=>{
    const sync=()=>setCurrent({...resumeState(sid)});
    window.addEventListener("hub-wb-resume-"+sid,sync);sync();
    return ()=>window.removeEventListener("hub-wb-resume-"+sid,sync);
  },[sid]);
  const patch=value=>{Object.assign(resumeState(sid),value);window.dispatchEvent(new Event("hub-wb-resume-"+sid));};
  async function submit(e) {
    e.preventDefault();
    const shared=resumeState(sid),text=shared.draft;
    if(shared.busy||!text.trim()||text.length>20000)return;
    patch({busy:true,error:""});
    try{
      const r=await POST("/api/wb/chats/"+encodeURIComponent(sid)+"/continue",{text},{quiet:true,timeout:310000});
      if(r?.resumed!==true||r.session_id!==sid||typeof r.reply!=="string")throw new Error(L("CLI не підтвердив ID відповіді.","CLI did not confirm the response session ID."));
      patch({reply:{text,response:r.reply},draft:resumeState(sid).draft===text?"":resumeState(sid).draft});
    } catch(e) {patch({error:(e&&e.message)||L("Не вдалося продовжити сесію. Перевірте її в офіційному CLI перед повтором.","Could not resume the session. Check it in the official CLI before retrying.")});}
    finally{patch({busy:false});}
  }
  return html`<form class="card pad wb-resume-composer" onSubmit=${submit} style="display:flex;flex-direction:column;gap:8px;max-width:800px;margin:0 auto">
    <div class="row" style="gap:8px;align-items:center"><b class="grow">${L("Продовжити оригінал","Continue original")}</b><${ResumeCliButton} sid=${sid}/></div>
    <span class="muted" style="font-size:11.5px">${L("Закрийте WorkBuddy. Запит піде лише у цей ID через офіційний CLI зі своїм входом і моделлю. Без копії, файлів та автоматичних команд. Сумісність ідентифікатора підтверджує CLI.","Close WorkBuddy. The official CLI uses this exact ID and its own sign-in and model. No copy, files, or automatic commands. The CLI confirms whether the session ID is compatible.")}</span>
    ${current.reply && html`<div class="card pad" role="status" style="white-space:pre-wrap;max-height:180px;overflow:auto"><div class="muted" style="font-size:11px">${L("Відповідь CLI: ID підтверджено","CLI response: session ID verified")}</div><div class="user-text" style="margin-top:4px">${current.reply.text}</div><div style="margin-top:8px">${current.reply.response}</div></div>`}
    ${current.error && html`<div class="warn-card" role="alert" style="font-size:12px">${current.error}</div>`}
    <textarea rows="2" maxlength="20000" value=${current.draft} onInput=${e=>patch({draft:e.target.value})} placeholder=${L("Повідомлення в цю сесію…","Message in this session…")} aria-label=${L("Повідомлення в оригінальну сесію","Message in original session")} style="width:100%;resize:vertical;background:var(--surface-2);color:var(--text);border:1px solid var(--border);border-radius:8px;padding:9px;font:inherit"></textarea>
    <div class="row" style="justify-content:flex-end"><button class="btn sm accent" type="submit" disabled=${current.busy||!current.draft.trim()}>${current.busy?L("Очікуємо CLI…","Waiting for CLI…"):L("Надіслати в цю сесію","Send to this session")}</button></div>
  </form>`;
}
function ChatDetail({ sid, title, onBack }) {
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState("");
  useEffect(() => {
    let live = true;
    GET("/api/wb/chats/" + encodeURIComponent(sid), { quiet: true })
      .then((r) => { if (live) setData(r.chat); })
      .catch((e) => { if (live) setFailed(e.message || L("Не вдалося відкрити чат", "Could not open the chat")); });
    return () => { live = false; };
  }, [sid]);
  const chat = data;
  return html`<div>
    <div class="row" style="gap:10px;margin-bottom:12px;align-items:center">
      <button class="btn sm ghost" onClick=${onBack}><${Icon} name="arrow-left" size=${14} />${L("До списку", "Back to list")}</button>
      <b class="ellipsis grow" title=${(chat && chat.title) || title}>${(chat && chat.title) || title}</b>
      ${chat && html`<span class="badge">${chat.messages.filter((m) => m.role !== "tool").length} ${L("повідомлень", "messages")}</span>`}
      ${chat && chat.tool_calls > 0 && html`<span class="badge soft">${chat.tool_calls} ${L("викликів інструментів", "tool calls")}</span>`}
      <span class="grow"></span>
      ${chat && html`<button class="btn sm" onClick=${async (e) => {
        const b = e.currentTarget; b.disabled = true;
        try {
          const r = await POST(`/api/wb/chats/${encodeURIComponent(sid)}/import`, {});
          toast(L("Створено окрему копію в Hub", "Created a separate Hub copy"), "ok");
          if (r && r.chat) nav("/chat/" + r.chat.id);
        } catch (err) { toast(L("Не вдалося відкрити чат у Hub", "Could not open the chat in the Hub"), "warn", 6000); }
        finally { b.disabled = false; }
      }}><${Icon} name="arrow-right-left" size=${13} />${L("Імпортувати копію", "Import copy")}</button>`}
    </div>
    ${chat && chat.cwd && html`<div class="muted ellipsis" style="font-size:11.5px;margin:-6px 0 12px 2px" title=${chat.cwd}>${chat.cwd}</div>`}
    ${failed && html`<div class="card pad" role="alert">${failed}</div>`}
    ${!chat && !failed && html`<div class="skeleton" style="height:180px"></div>`}
    ${chat && html`<${Transcript} chat=${chat} /><${ResumeComposer} sid=${sid}/>`}
    ${chat && chat.truncated && html`<div class="muted" style="font-size:12px;text-align:center;margin-top:14px">${L("Показано початок довгого чату.", "The beginning of a long chat is shown.")}</div>`}
  </div>`;
}

// Повна сторінка чату WorkBuddy (маршрут /wb/chat/<id>) у вигляді чату Hub: верхня панель, повідомлення, низ.
export function WbChatPage({ id }) {
  const [chat, setChat] = useState(null);
  const [failed, setFailed] = useState("");
  useEffect(() => {
    let live = true;
    setChat(null); setFailed("");
    GET("/api/wb/chats/" + encodeURIComponent(id), { quiet: true })
      .then((r) => { if (live) setChat(r.chat); })
      .catch((e) => { if (live) setFailed(e.message || L("Не вдалося відкрити чат", "Could not open the chat")); });
    return () => { live = false; };
  }, [id]);
  const count = chat ? chat.messages.filter((m) => m.role !== "tool").length : 0;
  return html`<div class="chat-shell"><div class="chat-wrap">
    <div class="topbar">
      <span class="dot ok"></span>
      <div class="chat-titles grow">
        <div class="title ellipsis">${(chat && chat.title) || (chat ? L("Без назви", "Untitled") : "…")}</div>
        <div class="subtitle"><${BrandIcon} provider="workbuddy" size=${13} /><span class="ellipsis">${(chat && chat.model) || "WorkBuddy"} · ${L("історія WorkBuddy · лише перегляд", "WorkBuddy history · read only")}</span></div>
      </div>
      ${chat && html`<span class="badge">${count} ${L("повідомлень", "messages")}</span>`}
      ${chat && html`<button class="btn sm" title=${L("Створити окремий чат Hub — не оригінал", "Create a separate Hub chat, not the original")} onClick=${async (e) => {
        const b = e.currentTarget; b.disabled = true;
        try {
          const r = await POST(`/api/wb/chats/${encodeURIComponent(id)}/import`, {});
          if (r && r.chat) { nav("/chat/" + r.chat.id); toast(L("Чат відкрито в Hub", "Chat opened in the Hub"), "ok"); }
        } catch (err) { toast(L("Не вдалося відкрити чат у Hub", "Could not open the chat in the Hub"), "warn", 6000); }
        finally { b.disabled = false; }
      }}><${Icon} name="arrow-right-left" size=${13} />${L("Імпортувати копію", "Import copy")}</button>`}
      ${chat && chat.cwd && html`<span class="code-chip" title=${chat.cwd} style="max-width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${chat.cwd.split(/[\\/]/).filter(Boolean).pop() || chat.cwd}</span>`}
      <button class="icon-btn" aria-label=${L("Огляд WorkBuddy", "WorkBuddy overview")} title=${L("Огляд WorkBuddy", "WorkBuddy overview")} onClick=${() => nav("/wb")}><${Icon} name="panel-right-open" size=${17} /></button>
    </div>
    <div class="messages"><div class="messages-inner">
      ${failed && html`<div class="card pad" role="alert">${failed}</div>`}
      ${!chat && !failed && html`<div class="skeleton" style="height:220px"></div>`}
      ${chat && html`<${Transcript} chat=${chat} />`}
      ${chat && chat.truncated && html`<div class="muted" style="font-size:12px;text-align:center">${L("Показано початок довгого чату.", "The beginning of a long chat is shown.")}</div>`}
    </div></div>
    ${chat && html`<div class="composer"><${ResumeComposer} sid=${id}/></div>`}

  </div></div>`;
}

function ChatsTab() {
  const [list, setList] = useState(null);
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState(null);
  const [failed, setFailed] = useState(false);
  const load = (withPreview) => {
    const qs = q.trim() ? "?q=" + encodeURIComponent(q.trim()) : "?light=1";
    return GET("/api/wb/chats" + qs, { quiet: true })
      .then((r) => { setList(r.chats || []); setFailed(false); return r; })
      .catch(() => { setFailed(true); setList([]); return null; });
  };
  useEffect(() => {
    let live = true;
    const timer = setTimeout(() => { if (live) load(); }, q ? 220 : 0);
    return () => { live = false; clearTimeout(timer); };
  }, [q]);
  // живе оновлення: кожні 6 с перевіряємо відбиток стану (дешево) і оновлюємо список
  useEffect(() => {
    let live = true;
    let stamp = "";
    const tick = async () => {
      try {
        const r = await GET("/api/wb/chats?light=1", { quiet: true });
        if (!live) return;
        if (String(r.stamp || "") !== stamp) { stamp = String(r.stamp || ""); setList(r.chats || []); setFailed(false); }
      } catch (e) { /* тихо */ }
    };
    tick();
    const id = setInterval(tick, 6000);
    return () => { live = false; clearInterval(id); };
  }, []);
  if (picked) return html`<${ChatDetail} sid=${picked.id} title=${picked.title} onBack=${() => setPicked(null)} />`;
  return html`<div>
    <div class="row" style="gap:10px;margin-bottom:12px;align-items:center;flex-wrap:wrap">
      <div class="row grow" style="gap:8px;align-items:center;background:var(--surface);box-shadow:var(--shadow-1),0 0 0 1px var(--border);border-radius:10px;padding:0 10px;min-width:220px;max-width:460px">
        <${Icon} name="search" size=${14} class="muted" />
        <input value=${q} onInput=${(e) => setQ(e.target.value)} placeholder=${L("Пошук у назвах, папках і текстах…", "Search titles, folders and text…")}
          style="border:0;background:none;outline:none;height:36px;flex:1;min-width:0;color:var(--text);font:inherit;font-size:13px" />
      </div>
      <span class="muted" style="font-size:12px">${list ? (getLang() === "en" ? list.length + " chats" : list.length + " чатів") : ""}</span>
    </div>
    ${failed && html`<div class="card pad warn-card" role="alert">${L("Не вдалося прочитати локальні чати WorkBuddy.", "Could not read the local WorkBuddy chats.")}</div>`}
    ${!list && !failed && html`<div class="skeleton" style="height:160px"></div>`}
    ${list && !list.length && !failed && html`<div class="empty"><div class="em-icon"><${Icon} name="messages-square" size=${22} /></div>${L("Чатів не знайдено.", "No chats found.")}</div>`}
    <div style="display:flex;flex-direction:column;gap:8px">
      ${list && list.map((c) => html`<button key=${c.id} class="card hover" onClick=${() => setPicked(c)}
          style="display:flex;gap:12px;align-items:flex-start;text-align:left;padding:12px 14px;border:0;font:inherit;color:inherit;cursor:pointer;width:100%">
        <div style="width:32px;height:32px;border-radius:9px;display:grid;place-items:center;flex:none;background:var(--surface-3);color:var(--text-2)"><${Icon} name="message-square" size=${15} /></div>
        <div class="grow" style="min-width:0">
          <div class="row" style="gap:8px;align-items:baseline">
            <b class="ellipsis grow" style="font-size:13.5px" title=${c.title}>${c.title || L("Без назви", "Untitled")}</b>
            <span class="muted" style="font-size:11.5px;flex:none">${dateStr(c.last_activity_at || c.updated_at)}</span>
          </div>
          <div class="muted ellipsis" style="font-size:12px;margin-top:3px" title=${c.preview}>${c.preview || "—"}</div>
          <div class="row" style="gap:6px;margin-top:7px;flex-wrap:wrap">
            ${c.model && html`<span class="badge">${c.model}</span>`}
            ${c.used != null && html`<span class="badge soft" title=${L("Заповнення контексту сесії", "Session context usage")}>${num(c.used)}${c.size ? " / " + num(c.size) : ""} ${L("ток.", "tok.")}</span>`}
            ${c.cwd && html`<span class="muted ellipsis" style="font-size:11px;max-width:340px" title=${c.cwd}>${c.cwd}</span>`}
            ${!c.transcript && html`<span class="badge warn">${L("історія недоступна", "transcript unavailable")}</span>`}
          </div>
        </div>
      </button>`)}
    </div>
  </div>`;
}

// ── Скіли ───────────────────────────────────────────────────────────────────
function SkillsTab() {
  const [items, setItems] = useState(null);
  const [failed, setFailed] = useState(false);
  const [q, setQ] = useState("");
  const [onlyInstalled, setOnlyInstalled] = useState(false);
  useEffect(() => {
    let live = true;
    GET("/api/wb/skills", { quiet: true })
      .then((r) => { if (live) setItems(r.skills || []); })
      .catch(() => { if (live) { setFailed(true); setItems([]); } });
    return () => { live = false; };
  }, []);
  const openskill = async (name, installed) => {
    if (!installed) { toast(L("Цей скіл ще не встановлено у WorkBuddy — встановіть його у застосунку", "This skill is not installed in WorkBuddy yet — install it in the app"), "warn", 6000); return; }
    try { await POST("/api/wb/skill-open", { name }); toast(L("Відкриваю теку скіла", "Opening the skill folder"), "ok"); } catch (e) { /* */ }
  };
  const all = items || [];
  const needle = q.trim().toLowerCase();
  const list = all.filter((s) => (!onlyInstalled || s.installed) && (!needle || (s.name + " " + (s.display_name || "") + " " + (s.description || "")).toLowerCase().includes(needle)));
  const installed = all.filter((s) => s.installed).length;
  const [shownSkills, moreSkills] = useChunk(list.length, 60);
  return html`<div>
    <div class="card pad" style="margin-bottom:12px;font-size:12.5px;line-height:1.55;color:var(--text-2)">
      ${L("Усі скіли WorkBuddy: встановлені (з файлами SKILL.md) і ті, що доступні в маркеті. Встановлений скіл можна вибрати на Головній через «+» → Скіли — тоді його інструкції додаються до промпту й працюють і з хмарними, і з кастомними моделями.",
           "All WorkBuddy skills: installed ones (with SKILL.md files) and those available in the marketplace. An installed skill can be picked on Home via + → Skills — its instructions are then added to the prompt and work with both cloud and custom models.")}
    </div>
    <div class="row" style="gap:10px;margin-bottom:12px;align-items:center;flex-wrap:wrap">
      <div class="row grow" style="gap:8px;align-items:center;background:var(--surface);box-shadow:var(--shadow-1),0 0 0 1px var(--border);border-radius:10px;padding:0 10px;min-width:220px;max-width:420px">
        <${Icon} name="search" size=${14} class="muted" />
        <input value=${q} onInput=${(e) => setQ(e.target.value)} placeholder=${L("Пошук скілів…", "Search skills…")}
          style="border:0;background:none;outline:none;height:36px;flex:1;min-width:0;color:var(--text);font:inherit;font-size:13px" />
      </div>
      <button class=${cx("btn sm", onlyInstalled && "accent")} onClick=${() => setOnlyInstalled(!onlyInstalled)}><${Icon} name=${onlyInstalled ? "check" : "list"} size=${13} />${L("лише встановлені", "installed only")}</button>
      ${items ? html`<span class="muted" style="font-size:12px">${list.length} / ${all.length} · ${L("встановлено", "installed")}: ${installed}${shownSkills < list.length ? " · " + L("показано ", "shown ") + shownSkills : ""}</span>` : null}
    </div>
    ${failed && html`<div class="card pad warn-card" role="alert">${L("Не вдалося прочитати список скілів.", "Could not read the skill list.")}</div>`}
    ${!items && !failed && html`<div class="skeleton" style="height:160px"></div>`}
    ${items && !list.length && !failed && html`<div class="empty"><div class="em-icon"><${Icon} name="puzzle" size=${22} /></div>${L("Скілів не знайдено.", "No skills found.")}</div>`}
    <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:10px">
      ${list.slice(0, shownSkills).map((s) => html`<div key=${s.name} class="card pad" style="display:flex;flex-direction:column;gap:6px;min-width:0">
        <div class="row" style="gap:8px;align-items:center">
          <b class="ellipsis grow" style="font-size:13.5px" title=${s.name}>${s.display_name || s.name}</b>
          ${s.installed ? html`<span class="badge ok">${L("встановлено", "installed")}</span>` : html`<span class="badge">${L("маркет", "market")}</span>`}
          ${s.disabled && html`<span class="badge warn">${L("вимкнено", "disabled")}</span>`}
        </div>
        <div class="muted" style="font-size:12px;line-height:1.45;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden" title=${s.description}>${s.description || "—"}</div>
        <div class="row" style="gap:6px;align-items:center">
          <code class="muted" style="font-size:11px">/${s.name}</code><span class="grow"></span>
          <button class="btn sm ghost" onClick=${() => openskill(s.name, s.installed)}><${Icon} name="folder-open" size=${12} />${L("тека", "folder")}</button>
        </div>
      </div>`)}
    </div>
  </div>`;
}

// ── Моделі ──────────────────────────────────────────────────────────────────
const openUrl = async (url) => { try { await POST("/api/wb/open-url", { url }); } catch (e) { /* API показав помилку */ } };
const modelBrand = (m) => {
  const n = String(m.name || m.id || "");
  if (/^hy\d|^hy-|hunyuan/i.test(n)) return { org: "tencent", name: n };
  if (m.id === "quick-answer" || m.id === "auto" || m.id === "max-model") return { provider: "workbuddy" };
  if (/^kling/i.test(n)) return { org: "kling", name: n };
  return { name: n };
};
function ModelsTab() {
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const load = async (cli) => {
    try {
      if (cli) await POST("/api/wb/cli/check", {});
      const r = await GET("/api/wb/models", { quiet: true });
      setData(r); setFailed(false);
    } catch { setFailed(true); }
  };
  useEffect(() => { load(false);const update=()=>load(false);window.addEventListener("hub-wb-auth-changed",update);return()=>window.removeEventListener("hub-wb-auth-changed",update); }, []);
  if (failed) return html`<div class="card pad warn-card" role="alert">${L("Не вдалося прочитати список моделей.", "Could not read the model list.")}</div>`;
  if (!data) return html`<div class="skeleton" style="height:160px"></div>`;
  const local = data.local || [];
  const cloud = (data.cloud || []).filter((m) => !m.custom);
  const gw = data.gateway || {};
  const cli = data.cli || {};
  const install = async () => { setBusy(true); try { await POST("/api/wb/cli/install"); await load(false); toast(L("CLI CodeBuddy встановлено", "CodeBuddy CLI installed"), "ok"); } catch (e) { /* API показав помилку */ } finally { setBusy(false); } };
  const signIn = () => wbLoginFlow(() => load(false));
  const recheck = async () => { setBusy(true); try { await load(true); } finally { setBusy(false); } };
  return html`<div>
    <div class="section-title"><${Icon} name="plug" size=${15} />${L("Локальний шлюз Hub · працює без WorkBuddy", "Hub local gateway · works without WorkBuddy")}</div>
    <div class="card pad" style="margin-bottom:12px;font-size:12.5px;line-height:1.5;color:var(--text-2)">
      ${gatewayHint(gw)}
      <div class="row" style="gap:8px;margin-top:8px">
        <button type="button" class="btn sm" onClick=${() => nav("/mistralember")}><${Icon} name="sparkles" size=${13} />MistralEmber</button>
        ${gw.configured && html`<button type="button" data-wb-api-check class="btn sm" disabled=${busy} onClick=${async () => {setBusy(true); try {await POST("/api/wb/gateway/check",{});await load(false);window.dispatchEvent(new Event("hub-wb-auth-changed"));} catch {toast(L("Не вдалося перевірити каталог API.","Could not check the API catalogue."),"warn");} finally {setBusy(false);}}}><${Icon} name="refresh-cw" size=${13} />${L("Перевірити API-моделі","Check API models")}</button>`}
      </div>
    </div>
    <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px">
      ${local.map((m) => html`<div key=${m.id} class="card pad" style="display:flex;flex-direction:column;gap:6px;min-width:0">
        <div class="row" style="gap:8px;align-items:center">
          <${BrandIcon} ...${modelBrand(m)} size=${20} />
          <b class="ellipsis grow" style="font-size:13.5px" title=${m.name}>${m.name}</b>
          <span class=${cx("badge", m.usable ? "ok" : "")}>${gatewayRowHint(m, gw, cli)}</span>
        </div>
        <div class="muted ellipsis" style="font:11.5px var(--mono)" >Mistral API · CodeBuddy CLI</div>
        <div class="row" style="gap:6px;flex-wrap:wrap">
          <span class="badge">${m.id}</span>
          ${m.vision && html`<span class="badge soft">${L("зображення", "vision")}</span>`}
          ${m.tools && html`<span class="badge soft">${L("інструменти", "tools")}</span>`}
          ${m.context > 0 && html`<span class="badge">${num(m.context)} ${L("контекст", "context")}</span>`}
        </div>
      </div>`)}
      ${!local.length && html`<div class="muted" style="font-size:12.5px">${L("Немає підтримуваних API-моделей.", "No supported API models.")}</div>`}
    </div>

    <div class="section-title"><${Icon} name="cloud" size=${15} />${L("Хмарні моделі WorkBuddy · через CLI WorkBuddy", "WorkBuddy cloud models · via WorkBuddy CLI")}</div>
    <div class="card pad" style="margin-bottom:12px;font-size:12.5px;line-height:1.5;color:var(--text-2)">
      ${cli.logged_in
        ? L("Вхід у CodeBuddy CLI підтверджено. Виберіть модель на Головній. Якщо вона лише в довіднику, доступ перевірить сам CLI, коли ви надішлете повідомлення.",
            "CodeBuddy CLI sign-in is verified. Pick a model on Home. For reference entries, the CLI checks access when you send your own message.")
        : L("Перевірка не надсилає запит моделі. Якщо CLI не підтримує окремої перевірки, можна відразу надіслати своє повідомлення. Кастомні моделі використовують ключ шлюзу Hub.", "No model prompt is sent to check sign-in. If your CLI has no separate check, you can send your own message. Custom models use your Hub gateway key.")}
      <div class="row" style="gap:8px;margin-top:10px;align-items:center;flex-wrap:wrap">
        ${cli.logged_in ? html`<span class="badge ok">${L("CLI: вхід виконано", "CLI: signed in")}</span>` : html`<span class="badge warn">${cli.found ? (cli.logged_in === false ? L("CLI: потрібен вхід", "CLI: sign-in required") : L("CLI: вхід не підтверджено", "CLI: sign-in not verified")) : L("CLI WorkBuddy не знайдено", "WorkBuddy CLI not found")}</span>`}
        ${(data.account && data.account.email) && html`<span class="badge" title=${L("Обліковий запис програми WorkBuddy, не підтвердження доступу через CLI.","WorkBuddy desktop account, not proof of CLI access.")}>Desktop: ${data.account.email}${data.account.is_pro?" · Pro":data.account.plan?" · "+data.account.plan:""}</span>`}
        ${html`<span class="muted" style="font-size:12px">${modelCatalogSummary(data)}</span>`}
        ${cli.logged_in ? null : (cli.found && !cli.tui
          ? html`<button class="btn sm" disabled=${busy} onClick=${install}><${Icon} name=${busy ? "loader-circle" : "download"} size=${13} class=${busy ? "spin" : ""} />${L("Встановити CLI", "Install CLI")}</button>`
          : cli.found ? html`<button class="btn sm accent" onClick=${signIn}><${Icon} name="key-round" size=${13} />${L("Увійти в CodeBuddy CLI", "Sign in to CodeBuddy CLI")}</button>` : null)}
        ${cli.found && cli.tui ? html`<button class="btn sm ghost" title=${L("У Hub чат текстовий. Для файлів і команд відкрийте інтерактивний CLI.","Hub chat is text-only. Use the interactive CLI for files or commands.")} onClick=${async () => { try { await POST("/api/wb/cli/open",{}); } catch {} }}>${L("Відкрити офіційний CLI","Open official CLI")}</button>` : null}
        <button class="btn sm ghost wb-catalog-refresh" disabled=${busy||!cli.found||cli.logged_in===false} onClick=${async()=>{setBusy(true);try{setData(await refreshNativeCatalog());}catch{toast(L("Не вдалося оновити список.","Could not refresh the list."),"warn")}finally{setBusy(false)}}}><${Icon} name="refresh-cw" size=${13}/>${refreshTitle()}</button>
        <button class="btn sm ghost" disabled=${busy || !cli.found} onClick=${recheck}><${Icon} name=${busy ? "loader-circle" : "refresh-cw"} size=${13} class=${busy ? "spin" : ""} />${L("Перевірити вхід", "Check sign-in")}</button>
      </div>
      ${cli.error && !cli.logged_in && html`<div class="muted" style="margin-top:6px;font-size:12px">${cli.error}</div>`}
    </div>
    <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:8px">
      ${cloud.map((m) => html`<div key=${m.id} class="card" style="padding:10px 12px;display:flex;align-items:center;gap:8px;min-width:0;opacity:${m.usable ? 1 : .72}">
        <${BrandIcon} ...${modelBrand(m)} size=${20} />
        <div class="grow" style="min-width:0">
          <b class="ellipsis" style="display:block;font-size:13px" title=${m.id}>${m.name}</b>
          <span class="muted ellipsis" style="display:block;font:11px var(--mono)" title=${m.id}>${m.id}</span>
        </div>
        <span class=${cx("badge",m.catalog_source==="reported"&&"ok")} title=${modelCatalogStatus(m,cli)}>${modelCatalogStatus(m,cli)}</span>
        ${m.free ? html`<span class="badge ok">${L("безкоштовно", "free")}</span>` : m.credits ? html`<span class="badge">${m.credits}</span>`:null}
      </div>`)}
    </div>
  </div>`;
}

// ── Експерти ────────────────────────────────────────────────────────────────
function ExpertsTab() {
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("");
  const [team, setTeam] = useState(false);
  const [picked, setPicked] = useState(null);
  const [ava, setAva] = useState({});
  useEffect(() => {
    let live = true;
    GET("/api/wb/experts", { quiet: true })
      .then((r) => { if (live) setData(r); })
      .catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, []);
  useEffect(() => {
    if (!data) return;
    const names = [...new Set((data.items || []).map((e) => avatarName(e.avatar)).filter(Boolean))].slice(0, 60);
    let live = true;
    (async () => {
      for (const n of names) {
        try {
          const r2 = await GET("/api/wb/expert-avatar?name=" + encodeURIComponent(n) + "&b64=1", { quiet: true });
          if (!r2 || !r2.data) continue;
          const url = "data:image/png;base64," + r2.data;
          if (!live) return;
          setAva((m) => ({ ...m, [n]: url }));
        } catch (err) { /* без аватара */ }
      }
    })();
    return () => { live = false; };
  }, [data]);
  if (failed) return html`<div class="card pad warn-card" role="alert">${L("Не вдалося прочитати каталог експертів.", "Could not read the experts catalogue.")}</div>`;
  if (!data) return html`<div class="skeleton" style="height:200px"></div>`;
  const items = data.items || [];
  const cats = data.categories || [];
  const needle = q.trim().toLowerCase();
  const list = items.filter((e) => (!cat || e.category === cat) && (!team || e.type === "team") &&
    (!needle || (e.profession + " " + e.name + " " + e.description + " " + (e.tags || []).join(" ")).toLowerCase().includes(needle)));
  const avatarName = (a) => (a ? String(a).split("/").pop() : "");
  const avatarUrl = (a) => (a ? "/api/wb/expert-avatar?name=" + encodeURIComponent(avatarName(a)) : "");
  const [shown, more] = useChunk(list.length, 60);
  const open = async (e) => {
    setPicked({ loading: true, id: e.id, profession: e.profession, name: e.name });
    try {
      const r = await GET("/api/wb/expert?id=" + encodeURIComponent(e.id), { quiet: true });
      setPicked({ ...(r.expert || e), loading: false });
    } catch (err) { setPicked({ ...e, loading: false, error: String(err) }); }
  };
  if (picked) return html`<div>
    <div class="row" style="gap:8px;align-items:center;margin-bottom:12px">
      <button class="btn sm" onClick=${() => setPicked(null)}><${Icon} name="arrow-left" size=${14} />${L("До списку", "Back")}</button>
      <b style="font-size:14px">${picked.profession || picked.id}</b>
      <span class="muted" style="font-size:12px">${picked.name}</span>
      <span class="grow"></span>
      ${picked.type === "team" ? html`<span class="badge ok">${L("команда", "team")} · ${(picked.members || []).length}</span>` : null}
    </div>
    ${picked.type === "team" && (picked.members || []).length > 0 && html`<div class="card pad" style="margin-bottom:12px">
      <b style="font-size:13px">${L("Учасники команди", "Team members")}</b>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:8px;margin-top:8px">
        ${(picked.members || []).map((m) => html`<div key=${m.id} class="card" style="padding:8px 10px">
          <b style="font-size:12.5px;display:block">${m.profession || m.id}</b>
          <span class="muted" style="font-size:11.5px">${m.name} · ${m.role || "member"}</span>
          <div class="muted" style="font-size:11px;margin-top:3px">${m.prompt ? L("інструкції завантажено", "instructions loaded") : L("без інструкцій", "no instructions")}</div>
        </div>`)}
      </div>
    </div>`}
    <div class="card pad">
      <div class="row" style="gap:8px;align-items:center;margin-bottom:8px"><b style="font-size:13px">${L("Повні інструкції експерта", "Full expert instructions")}</b>
        <span class="grow"></span>
        <button class="btn sm ghost" onClick=${() => copy(picked.prompt || "", L("Інструкції скопійовано", "Instructions copied"))}><${Icon} name="copy" size=${13} />${L("Копіювати", "Copy")}</button></div>
      ${picked.loading ? html`<div class="skeleton" style="height:160px"></div>`
        : html`<div class="md-wrap" style="max-height:60vh;overflow:auto"><${Markdown} text=${picked.prompt || picked.error || L("Інструкції недоступні", "Instructions unavailable")} /></div>`}
    </div>
  </div>`;
  return html`<div>
    <div class="card pad" style="margin-bottom:10px;font-size:12.5px;line-height:1.55;color:var(--text-2)">
      ${L("Експерти з офіційного маркетплейсу WorkBuddy (429 осіб, 53 команди). Клік по картці відкриває ПОВНІ інструкції; на Головній («+» → Експерти) вибраний експерт додається до промпту як роль — і для хмарних, і для кастомних моделей.",
           "Experts from the official WorkBuddy marketplace (429 people, 53 teams). A card opens the FULL instructions; on Home (+ → Experts) the chosen expert is added to the prompt as a role — for both cloud and custom models.")}
    </div>
    <div class="row" style="gap:10px;margin-bottom:10px;align-items:center;flex-wrap:wrap">
      <div class="row grow" style="gap:8px;align-items:center;background:var(--surface);box-shadow:var(--shadow-1),0 0 0 1px var(--border);border-radius:10px;padding:0 10px;min-width:220px;max-width:460px">
        <${Icon} name="search" size=${14} class="muted" />
        <input value=${q} onInput=${(e) => setQ(e.target.value)} placeholder=${L("Пошук експертів…", "Search experts…")}
          style="border:0;background:none;outline:none;height:36px;flex:1;min-width:0;color:var(--text);font:inherit;font-size:13px" />
      </div>
      <button class=${cx("btn sm", team && "accent")} onClick=${() => setTeam(!team)}><${Icon} name="users-round" size=${13} />${L("лише команди", "teams only")}</button>
      <span class="muted" style="font-size:12px">${list.length} / ${items.length}${shown < list.length ? " · " + L("показано ", "shown ") + shown : ""}</span>
    </div>
    <div class="row" style="gap:6px;margin-bottom:14px;flex-wrap:wrap">
      <button class=${cx("badge", !cat && "accent")} style="cursor:pointer;border:0;height:24px" onClick=${() => setCat("")}>${L("Всі", "All")}</button>
      ${cats.map((c) => html`<button key=${c.id} class=${cx("badge", cat === c.id && "accent")} style="cursor:pointer;border:0;height:24px" onClick=${() => setCat(cat === c.id ? "" : c.id)}>${c.name}</button>`)}
    </div>
    <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px">
      ${list.slice(0, shown).map((e) => html`<button key=${e.id} class="card pad" onClick=${() => open(e)} style="display:flex;flex-direction:column;gap:8px;min-width:0;text-align:left;border:0;font:inherit;color:inherit;cursor:pointer">
        <div class="row" style="gap:10px;align-items:center">
          ${e.avatar && ava[avatarName(e.avatar)] && html`<img src=${ava[avatarName(e.avatar)]} alt="" loading="lazy" style="width:38px;height:38px;border-radius:11px;object-fit:cover;background:var(--surface-3);flex:none" />`}
          <div class="grow" style="min-width:0">
            <b class="ellipsis" style="display:block;font-size:13.5px" title=${e.profession}>${e.profession || e.id}</b>
            <span class="muted ellipsis" style="display:block;font-size:12px">${e.name}${e.type === "team" ? " · " + (e.members || []).length + " " + L("учасників", "members") : ""}</span>
          </div>
          ${e.type === "team" ? html`<span class="badge soft">${L("команда", "team")}</span>` : null}
        </div>
        <div class="muted" style="font-size:12px;line-height:1.45;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden" title=${e.description}>${e.description || "—"}</div>
        <div class="row" style="gap:5px;flex-wrap:wrap;margin-top:auto">
          ${(e.tags || []).slice(0, 3).map((t) => html`<span key=${t} class="badge soft">${t}</span>`)}
        </div>
      </button>`)}
    </div>
  </div>`;
}

// ── Конектори ───────────────────────────────────────────────────────────────
function ConnectorsTab() {
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState("");

  const load = () => GET("/api/wb/connectors", { quiet: true }).then((r) => setData(r)).catch(() => setFailed(true));
  useEffect(() => {
    let live = true;
    GET("/api/wb/connectors", { quiet: true }).then((r) => { if (live) setData(r); }).catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, []);
  if (failed) return html`<div class="card pad warn-card" role="alert">${L("Не вдалося прочитати каталог конекторів.", "Could not read the connectors catalogue.")}</div>`;
  if (!data) return html`<div class="skeleton" style="height:200px"></div>`;
  const items = data.items || [];
  const needle = q.trim().toLowerCase();
  const list = items.filter((c) => !needle || (c.name + " " + c.description + " " + c.id).toLowerCase().includes(needle));
  const on = items.filter((c) => c.in_cli).length;
  const [shownConn, moreConn] = useChunk(list.length, 40);
  const authViaCli = async (c) => {
    setBusy("a:" + c.id);
    try {
      const st = await POST("/api/wb/connectors/auth", { id:c.id });
      toast(st.state === "cli"
        ? L("Відкрито офіційний CLI. Введіть /mcp, виберіть конектор і підтвердьте доступ.", "Official CLI opened. Enter /mcp, select the connector, and approve access.")
        : L("Завершіть підключення у WorkBuddy → Конектори.", "Complete the connection in WorkBuddy → Connectors."), "ok", 8000);
    } finally { setBusy(""); }
  };
  const openWb = async () => { try { await POST("/api/wb/connectors/open-workbuddy", {}); toast(L("Відкриваю WorkBuddy на сторінці конекторів", "Opening WorkBuddy on the connectors page"), "ok"); } catch (e) { /* */ } };
  const addCli = async (c) => {
    setBusy(c.id);
    try {
      const r = await POST("/api/wb/connectors/add", { id: c.id });
      await load();
      toast((r && r.hint) || L("Конектор додано в CLI", "Connector added to the CLI"), r && r.health === "ok" ? "ok" : "warn", 9000);
    } catch (e) { /* API показав помилку */ }
    finally { setBusy(""); }
  };
  const delCli = async (c) => {
    setBusy(c.id);
    try { await POST("/api/wb/connectors/remove", { id: c.id }); await load(); }
    catch (e) { /* */ }
    finally { setBusy(""); }
  };
  return html`<div>
    <div class="card pad" style="margin-bottom:12px;font-size:12.5px;line-height:1.55;color:var(--text-2)">
      <b>${L("Як це працює.", "How it works.")}</b>
      ${L(" Міжнародні конектори прямого провайдера використовують офіційний OAuth CLI (/mcp); закриті шлюзові конектори залишаються в WorkBuddy. «Додано» не означає авторизацію. Hub не читає і не передає OAuth-токени.",
            "International direct-provider connectors use official CLI OAuth (/mcp). WorkBuddy private-gateway connectors stay in WorkBuddy. Registered is not authorized. Hub never reads or relays OAuth tokens.")}
    </div>
    <div class="row" style="gap:10px;margin-bottom:12px;align-items:center;flex-wrap:wrap">
      <div class="row grow" style="gap:8px;align-items:center;background:var(--surface);box-shadow:var(--shadow-1),0 0 0 1px var(--border);border-radius:10px;padding:0 10px;min-width:220px;max-width:460px">
        <${Icon} name="search" size=${14} class="muted" />
        <input value=${q} onInput=${(e) => setQ(e.target.value)} placeholder=${L("Пошук конекторів…", "Search connectors…")}
          style="border:0;background:none;outline:none;height:36px;flex:1;min-width:0;color:var(--text);font:inherit;font-size:13px" />
      </div>
      <span class="muted" style="font-size:12px">${list.length} / ${items.length} · ${L("у CLI", "in CLI")}: ${on}${shownConn < list.length ? " · " + L("показано ", "shown ") + shownConn : ""}</span>
      <span class="grow"></span>
      <button class="btn sm" onClick=${openWb}><${Icon} name="external-link" size=${13} />${L("Відкрити WorkBuddy · Конектори", "Open WorkBuddy · Connectors")}</button>
    </div>

    <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:8px">
      ${list.slice(0, shownConn).map((c) => html`<div key=${c.id} class="card" style="padding:10px 12px;display:flex;gap:10px;align-items:center;min-width:0">
        <span style="width:32px;height:32px;border-radius:9px;display:grid;place-items:center;background:var(--surface-3);flex:none;overflow:hidden">
          ${c.icon ? html`<img src=${c.icon} alt="" style="width:24px;height:24px;object-fit:contain" />` : html`<${Icon} name="plug" size=${16} />`}</span>
        <div class="grow" style="min-width:0">
          <b class="ellipsis" style="display:block;font-size:13px">${c.name}</b>
          <span class="muted" style="display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;font-size:11.5px;line-height:1.4">${c.description || "—"}</span>
        </div>
        <div style="display:flex;flex-direction:column;gap:5px;align-items:flex-end;flex:none">
          ${c.cli_oauth
            ? html`<button class="btn sm" disabled=${!!busy} onClick=${() => c.in_cli ? authViaCli(c) : addCli(c)}>${c.in_cli ? L("Відкрити CLI", "Open CLI") : L("Додати в CLI", "Add to CLI")}</button>`
            : (c.proxy
              ? html`<button class="btn sm" disabled=${String(busy).startsWith("a:" + c.id)} title=${L("Цей конектор підключається у WorkBuddy (Налаштування → Конектори)", "This connector is linked in WorkBuddy (Settings → Connectors)")} onClick=${() => authViaCli(c)}><${Icon} name=${String(busy).startsWith("a:" + c.id) ? "loader-circle" : "external-link"} size=${12} class=${String(busy).startsWith("a:" + c.id) ? "spin" : ""} />${L("Підключити у WorkBuddy", "Connect in WorkBuddy")}</button>`
              : html`<span class="badge">${L("через WorkBuddy", "via WorkBuddy")}</span>`)}
          ${c.cli_oauth && c.in_cli ? html`<button class="btn sm ghost" disabled=${!!busy} onClick=${() => delCli(c)}>${L("Вилучити з CLI", "Remove from CLI")}</button>` : null}
          ${String(busy).startsWith("a:" + c.id + ":") ? html`<span class="muted" style="font-size:10.5px;max-width:130px;text-align:right;line-height:1.3">${String(busy).split(":").slice(2).join(":")}</span>` : null}
          ${c.cli_oauth ? null : html`<button class="btn sm ghost" onClick=${openWb}><${Icon} name="external-link" size=${12} />WorkBuddy</button>`}
        </div>
      </div>`)}
    </div>
    ${!list.length && html`<div class="empty"><div class="em-icon"><${Icon} name="plug" size=${22} /></div>${L("Конекторів не знайдено.", "No connectors found.")}</div>`}
  </div>`;
}

// ── Сторінка ────────────────────────────────────────────────────────────────
const WB_TABS = [["chats", "message-square", "Чати", "Chats"], ["experts", "users-round", "Експерти", "Experts"],
  ["connectors", "plug", "Конектори", "Connectors"], ["skills", "puzzle", "Скіли", "Skills"], ["models", "sparkles", "Моделі", "Models"]];

export function WbPage({ tab: tabProp }) {
  const [ov, setOv] = useState(null);
  const [failed, setFailed] = useState(false);
  const [tick, setTick] = useState(0);
  const [bill, setBill] = useState(null);
  const tab = WB_TABS.some((t) => t[0] === tabProp) ? tabProp : "chats";
  useEffect(() => {
    let live = true;
    GET("/api/wb/billing" + (tick ? "?refresh=1" : ""), { quiet: true }).then((r) => { if (live) setBill(r); }).catch(() => { if (live) setBill({ credits: { error: "!" } }); });
    return () => { live = false; };
  }, [tick]);
  useEffect(() => {
    let live = true;
    GET("/api/wb/overview", { quiet: true })
      .then((r) => { if (live) { setOv(r); setFailed(false); } })
      .catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [tick]);
  const acc = (bill && bill.account) || (ov && ov.account) || {};
  const ck = (bill && bill.checkin) || (ov && ov.checkin) || {};
  return html`<div class="page"><div class="page-inner">
    <div class="page-head">
      <div class="grow">
        <h1 class="page-title">WorkBuddy</h1>
        <div class="page-sub">${L("Огляд WorkBuddy без запуску програми. Зміни вносяться лише окремою дією.",
          "Browse WorkBuddy without starting it. Changes require a separate action.")}</div>
      </div>
      <button class="btn sm" onClick=${() => { setOv(null); setTick(tick + 1); }}><${Icon} name="refresh-cw" size=${14} />${L("Оновити", "Refresh")}</button>
    </div>

    ${ov && ov.present && ov.account && html`<div class="card pad" style="margin-bottom:16px;display:flex;gap:12px;align-items:center;flex-wrap:wrap">
      <span style="width:38px;height:38px;border-radius:50%;display:grid;place-items:center;background:linear-gradient(135deg,#10b981,#0d9488);color:#fff;font-weight:700;font-size:16px;flex:none">${(acc.email || "?").slice(0, 1).toUpperCase()}</span>
      <div class="grow" style="min-width:190px">
        <b style="font-size:14px;display:block">${acc.email || L("Акаунт WorkBuddy", "WorkBuddy account")}</b>
        <div class="row" style="gap:6px;flex-wrap:wrap;margin-top:4px;align-items:center">
          <span class=${cx("badge", acc.is_pro ? "ok" : "")}>${acc.is_pro ? "Pro" : (acc.plan ? acc.plan.charAt(0).toUpperCase() + acc.plan.slice(1) : "Free")}</span>
          ${ov.cli && html`<span class=${cx("badge", ov.cli.logged_in ? "ok" : "warn")}>${ov.cli.logged_in ? L("вхід виконано", "signed in") : (ov.cli.logged_in === false ? L("не ввійдено", "not signed in") : L("стан входу не підтверджено", "sign-in not verified"))}</span>`}
          ${ck && ck.checked_in !== undefined && html`<span class=${cx("badge", ck.checked_in && "ok")}><${Icon} name="award" size=${12} /><span>${L("Бонус сьогодні", "Bonus today")}: ${ck.checked_in ? "+" + num(ck.credit || 0) : L("не отримано", "not claimed")}${ck.streak ? " · " + L("серія ", "streak ") + ck.streak : ""}</span></span>`}
        </div>
      </div>
      <div class="row" style="gap:6px;flex-wrap:wrap">
        <button class="btn sm" onClick=${() => openUrl(acc.billing_url || "https://www.codebuddy.ai/profile/plan")}><${Icon} name="credit-card" size=${13} />${L("Кредити й план", "Credits & plan")}</button>
        <button class="btn sm accent" onClick=${() => openUrl(acc.pricing_url || "https://www.workbuddy.ai/pricing/")}><${Icon} name="crown" size=${13} />${L("Покращити план", "Upgrade plan")}</button>
        <button class="btn sm ghost" onClick=${() => wbLoginFlow(() => setTick(tick + 1))}><${Icon} name="key-round" size=${13} />${L("Змінити акаунт", "Switch account")}</button>
      </div>
    </div>`}
    ${failed && html`<div class="card pad warn-card" role="alert">${L("Не вдалося прочитати дані WorkBuddy.", "Could not read WorkBuddy data.")}</div>`}
    ${!ov && !failed && html`<div class="skeleton" style="height:110px;margin-bottom:16px"></div>`}
    ${ov && !ov.present && html`<div class="empty"><div class="em-icon"><${Icon} name="folder-search" size=${22} /></div>
      <b>${L("Теку даних WorkBuddy не знайдено", "WorkBuddy data folder not found")}</b>
      <span style="max-width:460px;font-size:12.5px">${L("Очікувана тека: %USERPROFILE%\\.workbuddy-ai. Вона зʼявляється після першого запуску WorkBuddy на цьому ПК.",
        "Expected folder: %USERPROFILE%\\.workbuddy-ai. It appears after WorkBuddy has run on this PC.")}</span></div>`}
    ${ov && ov.present && html`
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;margin-bottom:18px">
        <${Stat} icon="message-square" label=${L("Чати", "Chats")} value=${num(ov.chats)} hint=${L("історія сесій WorkBuddy", "WorkBuddy session history")} />
        <${Stat} icon="puzzle" label=${L("Скіли", "Skills")} value=${num(ov.skills)} hint=${ov.skills_disabled ? ov.skills_disabled + L(" вимкнено", " disabled") : L("усі активні", "all enabled")} />
        <${Stat} icon="plug" label=${L("Моделі шлюзу", "Gateway models")} value=${num(ov.local_models)} hint=${ov.local_models_online ? L("шлюз на звʼязку", "gateway online") : L("шлюз не запущено", "gateway offline")} tone=${ov.local_models_online ? "ok" : "warn"} />
        <${Stat} icon="cloud" label=${L("Хмарні моделі", "Cloud models")} value=${num(ov.cloud_models)} hint=${L("безкоштовних: ", "free: ") + num(ov.cloud_free) + L(" · через CLI WorkBuddy", " · via WorkBuddy CLI")} />
      </div>
      <div class="muted" style="font-size:11.5px;margin:-8px 0 16px 2px">
        WorkBuddy ${ov.version || ""} · ${L("останній запуск", "last launch")}: ${dateStr(ov.launched_at)} · ${L("використано токенів у сесіях", "tokens used in sessions")}: ${num(ov.tokens_used)}
      </div>

      <div class="row" style="margin-bottom:14px;align-items:center;gap:10px;flex-wrap:wrap">
        <div class="seg" role="tablist">
          ${WB_TABS.map(([id, icon, uk, en]) => html`<button key=${id} role="tab" aria-selected=${tab === id} class=${cx(tab === id && "on")} onClick=${() => nav("/wb/" + id)}><${Icon} name=${icon} size=${14} />${L(uk, en)}</button>`)}
        </div>
      </div>
      ${tab === "chats" && html`<${ChatsTab} />`}
      ${tab === "experts" && html`<${ExpertsTab} />`}
      ${tab === "connectors" && html`<${ConnectorsTab} />`}
      ${tab === "skills" && html`<${SkillsTab} />`}
      ${tab === "models" && html`<${ModelsTab} />`}
    `}
  </div></div>`;
}
