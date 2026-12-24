// Home: a local draft and a fixed ask-before-each-change policy. Never replay
// old autonomous permissions or tool selections after their switches are gone.
import { html, useState, useRef, useEffect, useMemo, useLayoutEffect, useStore, Icon, BrandIcon, POST, api, refresh, nav, greeting, ago, cx, prefs, useAutosize, toast, openMenu, onEvent, store, size, KEY } from "../lib.js";
import { openWbPlus } from "../wb-plus.js";
import { t, getLang } from "../i18n.js";
import { HomeLinks, TunnelCard, takeTunnelRequest, revealTunnel, openRoomChat } from "../agent-access.js";
import { EngineBar, engineReady, engineBrand, useLimits, limitFor, LenCount, SITES } from "../picker.js";
import { Companion } from "../orbit.js";
import { showWorkingFolders } from "../working-folders.js";
import { ActionIcon, AITextLoading, LatticeLoader } from "../kit.js";
import { useBorderGlow } from "../borderglow.js";
import { useModules, moduleEnabled, localModules } from "../module-registry.js";
import { LocalHomeSlots } from "./modules.js";
export { ENGINES, engineName, engineBrand } from "../picker.js";

export function FolderPicker({ value, onChange, folders }) {
  return html`<div class="row wrap" style="gap:6px">
    ${folders.map((f) => { const on = value.includes(f.category); return html`<button class=${cx("ps-chip", on && "on")}
        onClick=${() => onChange(on ? value.filter((x) => x !== f.category) : [...value, f.category])}>
      <${Icon} name=${on ? "check" : "folder"} size=${14} /><span>${f.name}</span></button>`; })}
    ${!folders.length && html`<span class="muted">${t("Немає папок — додайте папку в полі запуску на головній.")}</span>`}
  </div>`;
}

export const ACCESS = {
  ask: { icon: "shield-question", title: "Питати про все", sub: "Кожна команда й зміна — з вашого дозволу", tone: "ask" },
  safe: { icon: "shield-check", title: "Питати про небезпечне", sub: "Звичайне робить сам, ризиковане — питає", tone: "safe" },
  full: { icon: "shield-off", title: "Повна автономія", sub: "Робить усе сам, без запитів", tone: "full" },
};
// Старий рівень «лише читання» прибрано з інтерфейсу — збережені чати показуємо як «питати про все».
export const accessKey = (v) => (ACCESS[v] ? v : "ask");
export function accessMenu(e, cur, onPick, above) {
  const now = accessKey(cur);
  openMenu(e, [{ header: t("Рівень доступу чату") },
    ...Object.entries(ACCESS).map(([k, v]) => ({ icon: v.icon, label: t(v.title), sub: t(v.sub), tone: v.tone, radio: true, checked: now === k, onClick: () => onPick(k) }))], { width: 330, above });
}

export async function addFolderFlow(onAdded) {
  try {
    const r = await POST("/api/v5/pick-folder", {}, { quiet: true });
    if (!r.path) return;
    const a = await POST("/api/v5/folders", { path: r.path });
    await refresh();
    onAdded && onAdded(a.id);
    toast(t("Папку додано"), "ok");
  } catch (e) { toast(t("Вибір папки доступний у вікні програми"), "warn"); }
}

const IMG = /\.(png|jpe?g|gif|webp|bmp|svg)$/i;
function fileIcon(name) {
  const e = String(name || "").split(".").pop().toLowerCase();
  if (["png", "jpg", "jpeg", "gif", "webp", "bmp", "svg"].includes(e)) return "image";
  if (["mp4", "mov", "mkv", "webm", "avi"].includes(e)) return "file-video";
  if (["mp3", "wav", "ogg", "flac", "m4a"].includes(e)) return "file-audio";
  if (["zip", "rar", "7z", "tar", "gz"].includes(e)) return "file-archive";
  if (["js", "ts", "py", "html", "css", "json", "jsx", "tsx", "java", "cs", "cpp", "rs", "go"].includes(e)) return "file-code";
  return "file-text";
}
export function Att({ a, onRemove, n }) {
  const num = n || (String(a.name || "").match(/^(\d{2,3})_/) || [])[1];
  return html`<div class="att"><div class="ic">${a.preview ? html`<img src=${a.preview} alt="" />` : html`<${Icon} name=${fileIcon(a.name)} size=${15} />`}</div>
    <div style="min-width:0"><div class="ellipsis" style="font-weight:540">${num ? html`<span class="num">${num} </span>` : null}${String(a.name || "").replace(/^\d{2,3}_/, "").replace(/^\d{12,}_/, "")}</div>${a.size ? html`<div class="muted" style="font-size:11px">${size(a.size)}</div>` : null}</div>
    ${onRemove && html`<button class="att-x" aria-label=${t("Прибрати")} onClick=${onRemove}><${Icon} name="x" size=${12} /></button>`}</div>`;
}
// завантаження файлів (кнопка «+», вставка, перетягування)
// Attachments must travel with the Home draft across route changes, even
// when the native upload completes while the user is looking at another tab.
// Session memory only: no object URLs, file names or paths go into preferences.
function makeDraft() {
  const events = new EventTarget();
  let snapshot = {files:[], uploading:0};
  const write = (field, value) => {
    const next = typeof value === "function" ? value(snapshot[field]) : value;
    if (field === "files") {
      for (const old of snapshot.files) if (old.preview && !next.some(f => f.preview === old.preview))
        URL.revokeObjectURL(old.preview);
    }
    snapshot = {...snapshot, [field]:next};
    events.dispatchEvent(new Event("change"));
  };
  return {
    read:()=>snapshot, files:value=>write("files",value), uploading:value=>write("uploading",value),
    listen(fn) {
      const update=()=>fn(snapshot);
      events.addEventListener("change",update);
      update();
      return ()=>events.removeEventListener("change",update);
    }
  };
}
const homeUploads=makeDraft();
export function useUploads(url) {
  const shared = url === "/api/v5/launch/attach" ? homeUploads : null;
  const [current,update] = useState(()=>shared?.read() || {files:[],uploading:0});
  useLayoutEffect(()=>shared?.listen(update),[shared]);
  const {files,uploading}=current;
  const local=(key,fn)=>update(old=>({...old,[key]:typeof fn==="function"?fn(old[key]):fn}));
  const setFiles=shared?.files || (fn=>local("files",fn));
  const setUploading=shared?.uploading || (fn=>local("uploading",fn));
  const upload = async (list) => {
    for (const f of list) {
      setUploading((n) => n + 1);
      let preview = "";
      if (IMG.test(f.name || "") && f.size < 8e6) { try { preview = URL.createObjectURL(f); } catch (e) { /* ignore */ } }
      const fd = new FormData(); fd.append("file", f, f.name || "pasted.png");
      try { const r = await api("POST", url, fd); setFiles((x) => [...x, { name: r.name, path: r.path, size: r.size, preview }]); }
      catch (e) { if(preview)URL.revokeObjectURL(preview); /* тост уже показано */ }
      setUploading((n) => n - 1);
    }
  };
  return { files, setFiles, uploading, upload };
}

const plainPreview = (s) => String(s || "").replace(/⟦hub[\s\S]*?⟦\/hub[^⟧]*⟧/g, "").replace(/[*_`#>]+/g, "").replace(/\s+/g, " ").trim();

function feedLine(d) {
  const k = d.kind, x = d.data || {};
  const chats = (store.state && store.state.chats) || [];
  const cname = (id) => (chats.find((c) => c.id === id) || {}).name || t("чат");
  if (k === "chat" && x.event === "message" && x.message) return { ic: x.message.sender === "user" ? "send" : "bot", cls: x.message.sender === "user" ? "" : "acc", text: `${cname(x.chat)}: ${(x.message.text || "").replace(/⟦hub[\s\S]*?⟦\/hub[^⟧]*⟧/g, "").slice(0, 90)}` };
  if (k === "activity") return { ic: x.kind === "run" ? "square-terminal" : x.kind === "write" ? "file-pen" : x.kind === "read" ? "file-text" : "sparkles", cls: x.pc ? "acc" : "", text: x.title };
  if (k === "change" && /(^|[\\/])_system[\\/]|_НА_ВИДАЛЕННЯ/.test(x.rel || x.path || "")) return null;
  if (k === "change" && /AI_SYNC_HUB_AGENT\.md|ДОСТУП-ДЛЯ-ШІ/.test(x.rel || x.path || "")) return null;
  if (k === "change") return { ic: x.kind === "deleted" ? "file-x" : x.kind === "created" ? "file-plus" : "file-diff", cls: x.kind === "deleted" ? "bad" : "ok", text: `${x.actor ? x.actor + ": " : ""}${x.kind === "deleted" ? t("видалено") : x.kind === "created" ? t("створено") : t("змінено")} ${x.rel}` };
  if (k === "approval") return { ic: "shield-alert", cls: "warn", text: t("Агент просить дозвіл") };
  if (k === "log" && x.text && x.kind !== "api") {
    // адреса тунелю — службова подія, їй місце в журналі, а не в стрічці роботи агентів
    if (/^Публічна адреса:/.test(x.text)) return null;
    return { ic: x.status === "error" ? "circle-x" : x.status === "warn" ? "triangle-alert" : "activity", cls: x.status === "error" ? "bad" : x.status === "warn" ? "warn" : "", text: x.text };
  }
  return null;
}
function LiveFeed() {
  const [items, setItems] = useState(() => store.events.map((d) => ({ ...feedLine(d), ts: d.ts })).filter((x) => x.text).slice(0, 20));
  useEffect(() => onEvent((d) => { const f = feedLine(d); if (f && f.text) setItems((a) => [{ ...f, ts: d.ts, key: Math.random() }, ...a].slice(0, 30)); }), []);
  return html`<div class="feed">${items.map((f, i) => html`<div class="feed-item" key=${f.key || i} title=${f.text}><span class=${"feed-ic " + (f.cls || "")}><${Icon} name=${f.ic} size=${12} /></span>
      <span class="grow feed-text">${f.text}</span><time>${ago(f.ts)}</time></div>`)}
    ${!items.length && html`<div class="muted" style="padding:18px 6px;text-align:center;font-size:12.5px">${t("Тут наживо зʼявлятимуться дії агентів.")}</div>`}</div>`;
}

const HINTS = ["Агент працює з вашими папками — ви бачите кожен крок", "Перетягніть файли просто в поле запиту",
  "Під час роботи агента можна писати — повідомлення стануть у чергу", "Кнопки arena.ai (Так / Ні / Продовжити) зʼявляються просто в чаті"];

// A fresh invitation per visit, not on every server update or keystroke.
function CommandMeter({info}){
 const [expanded,open]=useState(false);
 const uk=getLang()!=="en";
 const active=(info.running||[]).length,pending=(info.queued||[]).length;
 const limit=Math.max(0,Math.min(3,Number(info.effective??info.max_parallel??1)));
 const paused=limit===0;
 const short=paused?(uk?"Пауза":"Paused"):active||pending?(uk?"Працює: ":"Active: ")+active:(uk?"Авто":"Auto");
 const reasons={
    cpu:uk?"Процесор завантажений":"High CPU load",
    ram:uk?"Мало вільної пам’яті":"Low available memory",
    busy:uk?"Залишаємо ресурси для інших програм":"Leaving room for other apps",
    recovering:uk?"Відновлюємо темп поступово":"Easing back in",
    sampling:uk?"Оцінюємо навантаження":"Measuring load"
 };
 const label=reasons[info.pressure]||(uk?"Працюємо за навантаженням":"Adapting to system load");
 useEffect(()=>{
   if(!expanded&&!active&&!pending)return;
   const timer=setInterval(()=>{if(!document.hidden)refresh()},2500);
   return ()=>clearInterval(timer);
 },[expanded,!!active,!!pending]);
 return html`<button class="stat-line clickable home-commands" type="button"
   aria-controls="orbit-queue" aria-expanded=${expanded} onClick=${()=>open(!expanded)} title=${label}>
   <span class="stat-ic"><${Icon} name="square-terminal" size=${14}/></span>
   <span class="grow">${t("Команди на ПК")}</span>
   <span class=${cx("stat-pill","orbit-count",paused&&"warn")}>${short}${pending?" · "+pending+(uk?" у черзі":" queued"):""}</span>
   <${Icon} name="chevron-right" size=${14} class="muted"/>
 </button>
 <div id="orbit-queue" class=${cx("folder-children", !expanded && "closed")} inert=${!expanded}>
  <div><section class="orbit-readout">
    <header><strong>${label}</strong><span aria-hidden="true">${[1,2,3].map(i=>html`<b class=${i<=limit?"lit":""}></b>`)}</span></header>
    <div class="orbit-counts">${[[uk?"Активні":"Active",active],[uk?"У черзі":"Queued",pending],[uk?"Одночасно":"Capacity",limit]].map(([name,num])=>html`<div><b>${num}</b><small>${name}</small></div>`)}</div>
    ${[["CPU",info.cpu],["RAM",info.ram]].map(([k,val])=>html`<div class="orbit-meter"><span>${k}</span>
      <div><b style=${{width:Math.min(100,Math.max(0,val||0))+"%"}}></b></div>
      <span>${Number.isFinite(val)?Math.round(val)+"%":"—"}</span></div>`)}
    <p>${uk?"Ліміт стосується одночасної роботи. Решта чекають своєї черги. Дозволи на команди не змінюються.":"The limit is for simultaneous work. Other tasks wait their turn. Command permissions stay unchanged."}</p>
  </section></div>
 </div>`
}

const OPENERS=[
 ["що зробимо?","what shall we do?"],["із чого почнемо?","where shall we start?"],
 ["які плани?","what’s the plan?"],["що створимо?","what shall we make?"],
 ["що перевіримо?","what shall we check?"],["що змінимо?","what shall we change?"],
 ["що вдосконалимо?","what can we improve?"],["яка ідея?","what’s the idea?"]
];
function Hero({guide}){
 const [pos]=useState(()=>{const n=Number(prefs.get("hero-step",0));return Number.isInteger(n)&&n>=0?n%OPENERS.length:0});
 useLayoutEffect(()=>{if(!guide)prefs.set("hero-step",(pos+1)%OPENERS.length)},[]);
 const en=getLang()==="en";
 const hints=[...HINTS.map(x=>t(x)),
   en?"Press Ctrl + K to find a page or a chat":"Ctrl + K відкриває пошук чатів і сторінок",
   en?"Group related chats in a folder in worckspase":"Об’єднайте пов’язані чати в папку у worckspase",
   en?"Tap your companion to say hello":"Торкніться улюбленця, щоб привітатися",
   en?"Press Ctrl + N to start a new chat":"Для нового чату натисніть Ctrl + N",
   en?"Watch the introduction again in Settings":"Огляд програми можна переглянути в налаштуваннях",
   en?"Pick a gradient in Settings to personalize Hub":"Виберіть градієнт у налаштуваннях вигляду"];
 if(prefs.get("orbit:hatched:2",false)!==true || guide)hints.splice(HINTS.length+2,1);
 const start=pos%hints.length;
 const still=document.documentElement.classList.contains("hub-still")||matchMedia("(prefers-reduced-motion: reduce)").matches;
 return html`<div class="hero-copy">
   <h1>${greeting()}, <span class="greeting-finish">${OPENERS[pos][en?1:0]}</span></h1>
   <p class="hero-sub" aria-live="off"><${AITextLoading} texts=${still?[hints[start]]:[...hints.slice(start),...hints.slice(0,start)]} interval=${10000} class="hint-cycle" /></p>
   ${!guide&&html`<${Companion}/>`}
 </div>`;
}

// Navigation must not discard a new task; never persist it to browser storage.
let homeDraft = "";
// Single selection snapshot across Home remounts. Menu callbacks always patch the
// latest selection instead of a stale render captured before an expert/skill click.
let homeSelection = null;
const selectionDefault = () => ({engine:{provider:"arena-agent"},opts:{}});
function getHomeSelection() {
  if (!homeSelection) {
    const saved = prefs.get("launchSel55", selectionDefault());
    homeSelection = saved && typeof saved.engine?.provider === "string" ? saved : selectionDefault();
  }
  return homeSelection;
}
function commitHomeSelection(next) {
  homeSelection = next;
  prefs.set("launchSel55", next);
  window.dispatchEvent(new Event("hub-home-selection"));
}

let launchPending = false;

function screenDemo(){
 const eng={provider:"arena-agent"};
 return {
 settings:{}, extension:{connected:false}, selectable_folders:[],
 chats:[
  {id:"preview-idea",name:LHome("Ідеї для проєкту","Project ideas"),engine:eng,
   last_message:{text:LHome("Нотатки для першого ескізу","Notes for a first sketch")}},
  {id:"preview-layout",name:LHome("Перший макет","First layout"),engine:eng,
   last_message:{text:LHome("Палітра, сітка та типографіка","Palette, grid and typography")}},
  {id:"preview-plan",name:LHome("План на тиждень","Weekly plan"),engine:eng,
   last_message:{text:LHome("Три наступні кроки","Three next steps")}}]
 };
}
const LHome=(uk,en)=>getLang()==="en"?en:uk;
const hintText=(f)=>String(f?.name||"").replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g," ").trim().slice(0,72);

export function HomePage({guide}) {
  const { state } = useStore();
  const {snapshot:moduleSnapshot}=useModules();
  const s = guide ? screenDemo() : state;
  const [text, updateText] = useState(() => homeDraft);
  const setText = (value) => { homeDraft = value; updateText(value); };
  const [enhancing, setEnhancing] = useState(false);
  useLayoutEffect(()=>{
    const sync=()=>{updateText(homeDraft);setBusy(launchPending)};
    window.addEventListener("hub-launch-state",sync);
    return ()=>window.removeEventListener("hub-launch-state",sync);
  },[]);
  const [folders,setFolders]=useState(()=>{
    const stored=prefs.get("lastFolders",[]);
    return Array.isArray(stored)?[...new Set(stored.filter(x=>typeof x==="string"))]:[];
  });
  const chosen=useRef(folders);
  // Retain prior context-only choices: removing its UI must never broaden access.
  const [contextOnly]=useState(()=>prefs.get("folderContextOnly",false)===true);
  const [sel, setSel] = useState(getHomeSelection);
  useLayoutEffect(() => {
    const sync = () => setSel(getHomeSelection());
    window.addEventListener("hub-home-selection",sync);
    sync();
    return () => window.removeEventListener("hub-home-selection",sync);
  },[]);

  const [agentMode, setAgentMode] = useState(prefs.get("launchAgentMode", true));
  const [busy, setBusy] = useState(launchPending);
  const [drag, setDrag] = useState(false);
  const [tunnelOpen, setTunnelOpen] = useState(()=>guide?false:takeTunnelRequest());
  const tunnelTrigger = useRef(null);
  const inviteHolder = useRef(null);
  const [currentTunnel, setCurrentTunnel] = useState(null);
  useEffect(() => {
    const open = () => {
      takeTunnelRequest();
      setTunnelOpen(true);
      revealTunnel(document.querySelector(".home-page .tunnel-card"));
    };
    window.addEventListener("hub-open-tunnel", open);
    return () => window.removeEventListener("hub-open-tunnel", open);
  }, []);
  const returnToTunnel = useRef(false);
  useLayoutEffect(() => {
    // Focus the new trigger only on close, before the next frame. Never steal
    // focus when Home initially mounts or when a background status refreshes.
    if (!tunnelOpen && returnToTunnel.current) {
      returnToTunnel.current = false;
      tunnelTrigger.current?.focus({preventScroll:true});
    }
  }, [tunnelOpen]);
  const closeTunnel = () => {
    returnToTunnel.current = true;
    setTunnelOpen(false);
  };
  const [feedOpen, setFeedOpen] = useState(prefs.get("homeFeedOpen", false));
  const up = useUploads("/api/v5/launch/attach");
  const ta = useRef(null);
  const glow = useRef(null);
  useBorderGlow(glow);
  const fileInp = useRef(null);
  const limits = useLimits(!guide);
  useAutosize(ta, text);
  const save = (k, v, set) => { set(v); prefs.set(k, v); };
  const crew = false;
  const cur = sel && typeof sel.engine?.provider === "string" ? sel :
    { engine: { provider: "arena-agent" }, opts: {} };
  const setCur = (v) => commitHomeSelection(v);
  const prov = cur.engine.provider || "arena-agent";
  const isAgent = prov === "arena-agent";
  // 6.0: агентні ШІ — arena.ai (агент), Qwen і Z.ai; решта сайтів — простий чат
  const canAgentMode = ["qwen", "zai"].includes(prov);
  // WorkBuddy (хмарні й кастомні моделі через CLI) — завжди агент: інструменти, папки, файли
  const wbAgent = prov === "workbuddy";
  const agentic = crew || isAgent || wbAgent || (canAgentMode && agentMode);
  const available=useMemo(()=>(s.selectable_folders||[]).filter(f=>f&&typeof f.category==="string"),[s.selectable_folders]);
  const byId=useMemo(()=>new Map(available.map(f=>[f.category,f])),[available]);
  const selF=folders.map(id=>byId.get(id)).filter(Boolean);
  const commitFolders=ids=>{
    chosen.current=[...new Set(ids)];
    save("lastFolders",chosen.current,setFolders);
  };
  const toggleFolder=id=>commitFolders(chosen.current.includes(id)
    ?chosen.current.filter(x=>x!==id):[...chosen.current,id]);
  const caption=selF.length>1?LHome("Папки","Folders")+" · "+selF.length:selF[0]?.name||t("Робоча папка");
  const limit = limitFor(limits, cur.engine, cur.opts);
  const over = limit && text.length > limit;
  const ready = engineReady(cur.engine, cur.opts);
  const submit = async () => {
    if(guide)return;
    const txt = text.trim();
    if ((!txt && !up.files.length) || busy || launchPending || up.uploading || over) return;
    if (!ready) { toast(cur.engine.mode === "side-by-side" ? t("Виберіть дві моделі") : t("Виберіть модель"), "warn"); return; }
    launchPending = true; setBusy(true);
    try {
      const hints=contextOnly && agentic ? selF.map(hintText).filter(Boolean) : [];
      const body=hints.length?txt+"\n\n"+LHome("Контекст папки (не надає доступу): ","Folder context (does not grant access): ")+hints.join(" · "):txt;
      const po = { ...(cur.opts || {}) };
      if (cur.engine.provider === "workbuddy" && selF[0] && selF[0].path) po.cwd = selF[0].path;
      const r = await POST("/api/v5/launch", { text: body, files: up.files.map((f) => ({ name: f.name, path: f.path })), folders: agentic&&!contextOnly ? selF.map((f) => f.category) : [],
        engine: cur.engine, provider_opts: po, access: "ask", agent_mode: agentic, plan: false, team: 1 });
      if (!r?.id) { toast(t("Не вдалося створити чат"), "bad"); return; }
      const target = r.kind === "crew" ? "/crew/" + r.id : "/chat/" + r.id;
      const unchanged = homeDraft === text;
      if (unchanged) setText("");
      up.setFiles((items) => items.filter((item) => !up.files.includes(item)));
      await refresh();
      if (ta.current?.isConnected && !homeDraft && unchanged) nav(target);
      else toast({ text: t("Чат створено"), onClick: () => nav(target) }, "ok");
    } catch { /* api reported the failure; keep the draft and attachments for retry. */ }
    finally { launchPending = false; setBusy(false); window.dispatchEvent(new Event("hub-launch-state")); }
  };
  // 6.0: одна робоча папка; у списку — системні й додані вами; «Додати свою папку» відкриває вибір на всьому ПК
  const folderMenu=e=>showWorkingFolders(e,{
    initial:available,chosen,preview:!!guide,toggle:toggleFolder,clear:()=>commitFolders([]),
    remove:f=>removeFolder(f),
    add:()=>addFolderFlow(id=>{if(id)commitFolders([...chosen.current,id])})
  });
  // «+»-меню в стилі WorkBuddy для режиму WorkBuddy: файли, папка, знімок екрана, експерти, скіли, конектори.
  const wbShot = async () => {
    try {
      const r = await fetch("/api/screenshot?inline=1", { headers: { "X-Hub-Key": KEY } });
      if (!r.ok) throw new Error("screenshot");
      const blob = await r.blob();
      up.upload([new File([blob], "screenshot-" + Date.now() + ".png", { type: "image/png" })]);
      toast(LHome("Знімок екрана додано", "Screenshot attached"), "ok");
    } catch { toast(LHome("Не вдалося зробити знімок екрана", "Screenshot failed"), "bad"); }
  };
  const wbInsert = (txt) => { if (!txt) return; setText(homeDraft ? homeDraft.replace(/\s*$/, "") + "\n\n" + txt : txt); setTimeout(() => ta.current && ta.current.focus(), 0); };
  const wbFolder = (rect) => folderMenu({ preventDefault() {}, stopPropagation() {}, currentTarget: { getBoundingClientRect: () => rect, setAttribute() {}, getAttribute() { return null; }, textContent: "" } });
  const wbSetOpt = (patch) => {
    const latest=getHomeSelection();
    if(latest.engine.provider!=="workbuddy")return;
    const opts={...(latest.opts||{})};
    for (const [key,value] of Object.entries(patch)) {
      if(value==null)delete opts[key]; else opts[key]=value;
    }
    commitHomeSelection({...latest,opts});
  };
  const wbPlus = (ev) => openWbPlus(ev, {onFiles:()=>fileInp.current?.click(),onFolder:wbFolder,onScreenshot:wbShot,onText:wbInsert,nav,
    // The backend resolves the selected ID's persona once an actual prompt is submitted.
    // Do not launch an asynchronous persona request on selection, which used to throw
    // due to a missing GET import or overwrite a newly selected skill/model.
    onExpert:e=>wbSetOpt({expert:{id:e.id,name:e.profession||e.name||e.id,person:e.name||""}}),
    onSkill:s=>wbSetOpt({skill:{name:s.name,display:s.display_name||s.name}})
  });
  const wbEnhance = async () => {
    const src = text.trim();
    if (!src || enhancing) return;
    setEnhancing(true);
    try {
      const r = await POST("/api/wb/enhance", { text: src, model: (cur.opts && cur.opts.model) || "hy4flash-free" });
      if (r && r.text) { setText(r.text); toast(LHome("Промпт поліпшено", "Prompt improved"), "ok"); }
    } catch (e) { /* API показав помилку */ }
    finally { setEnhancing(false); }
  };
  const removeFolder = async (f) => {
    try { await api("DELETE", "/api/v5/folders/" + encodeURIComponent(f.category)); } catch (e) { return; }
    commitFolders(chosen.current.filter(x=>x!==f.category));
    await refresh(); toast(t("Папку прибрано зі списку"), "ok");
  };
  const optionsMenu = (e) => openMenu(e, [
    moduleEnabled(moduleSnapshot,"hub.model-similarity")?{ icon:"scan-line", label:getLang()==="en"?"Model similarity test":"Тест схожості моделі", onClick:()=>nav("/models/dubias") }:{icon:"blocks",label:getLang()==="en"?"Manage modules":"Керувати модулями",onClick:()=>nav("/modules/hub.model-similarity")},
  ], {width:250, above:true, cls:"compact-home-menu", maxHeight:160});
  const recent = (s.chats || []).filter((c) => !c.archived && !c.pending_invite).slice(0, 6);
  const chatCount = (s.chats || []).filter((c) => !c.archived && !c.pending_invite).length;
  const focusComposer = () => { const el = ta.current; if (el) { el.focus(); el.scrollIntoView({ behavior: "smooth", block: "center" }); } };
  const ext = s.extension || {};
  const roomState = currentTunnel || s.room_tunnel || {};
  const hasURL = roomState.state === "online" && !!roomState.url;
  const connected = hasURL && roomState.verification !== "origin-pending";
  const liveRoom = connected && roomState.startup_room && !!roomState.id && roomState.verification === "joined";
  const count = chatCount + Number(liveRoom);
  const exec = s.exec || { running: [], queued: [] };
  const running=(exec.running||[]).length, queued=(exec.queued||[]).length;
  const commandLabel=t("Команди на ПК")+": "+running+" · "+(getLang()==="en"?"Queued: ":"У черзі: ")+queued;
  return html`<div class="page home-page"><div class="page-inner">
    <div class="hero"><${Hero} guide=${guide}/>
      <div class="home-composer"
        onDragOver=${(e) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); setDrag(true); } }}
        onDragLeave=${(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setDrag(false); }}
        onDrop=${(e) => { e.preventDefault(); setDrag(false); if (!busy) up.upload([...e.dataTransfer.files]); }}>
        <div ref=${glow} class="border-glow"><span class="bg-edge" aria-hidden="true"></span><span class="bg-ring" aria-hidden="true"></span>
        <div class="prompt-tray border-glow-tray">
          <div class="prompt-card">
            ${drag && html`<div class="drop-overlay"><div class="row"><${Icon} name="cloud-upload" size=${20} />${t("Відпустіть, щоб прикріпити")}</div></div>`}
            ${!guide && (up.files.length > 0 || up.uploading > 0) && html`<div class="att-row">${up.files.map((f, i) => html`<${Att} a=${f} key=${f.path} onRemove=${busy?null:() => up.setFiles(list=>list.filter(item=>item!==f))} />`)}
              ${up.uploading > 0 && html`<div class="att"><div class="ic"><${LatticeLoader} size=${3} gap=${1} /></div><span class="muted">${t("завантажую…")}</span></div>`}</div>`}
            <textarea ref=${ta} value=${guide?"":text} autofocus=${!guide} readonly=${!!guide} aria-label=${crew ? t("Опишіть проєкт: що має вийти в результаті…") : t("Що потрібно зробити?")} placeholder=${crew ? t("Опишіть проєкт: що має вийти в результаті…") : t("Що потрібно зробити?")}
              onInput=${(e) => setText(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !e.repeat) { e.preventDefault(); submit(); } }}
              onPaste=${(e) => { const f = [...(e.clipboardData.files || [])]; if (f.length) { e.preventDefault(); if (!busy) up.upload(f); } }}></textarea>
            <div class="prompt-bar">
              <button class="plus-btn" disabled=${busy} aria-label=${t("Додати файли")} aria-haspopup="dialog" onClick=${(ev) => { if (prov === "workbuddy" && !guide) wbPlus(ev); else if (fileInp.current) fileInp.current.click(); }}><${ActionIcon} name="plus" size=${17} /></button>
              <input type="file" multiple hidden ref=${fileInp} onChange=${(e) => { up.upload([...e.target.files]); e.target.value = ""; }} />
              <span class="grow"></span>
              ${prov === "workbuddy" && !guide && html`<button type="button" class="icon-btn" title=${t("Поліпшити промпт")} aria-label=${t("Поліпшити промпт")} disabled=${busy || enhancing || !text.trim()} onClick=${wbEnhance}><${ActionIcon} name=${enhancing ? "loader-circle" : "sparkles"} class=${enhancing ? "spin" : ""} size=${16} /></button>`}
              <${LenCount} n=${text.length} limit=${limit} />
              <${EngineBar} value=${guide?{engine:{provider:"arena-agent"},opts:{}}:cur} onChange=${guide?()=>{}:setCur} above />
              <button class="send-btn lg" disabled=${(!text.trim() && !up.files.length) || busy || up.uploading > 0 || over} onClick=${submit} aria-label=${t("Почати")}>
                <${ActionIcon} name=${busy ? "loader-circle" : "arrow-up"} class=${busy ? "spin" : ""} size=${18} stroke=${2.2} /></button>
            </div>
          </div>
          <div class="prompt-strip">
            <button class=${cx("strip-btn", selF.length && agentic && "on")} disabled=${!agentic} style=${agentic ? null : { opacity: .45 }} data-folder-anchor="" aria-haspopup="dialog" title=${selF.length===1?selF[0].name:caption} onClick=${folderMenu}>
              <${ActionIcon} name=${selF.length ? "folder-open" : "folder"} size=${14} /><span>${caption}</span><${Icon} name="chevron-down" size=${12} class="chev" /></button>
            ${cur.opts && cur.opts.expert && html`<span class="strip-btn on" title=${cur.opts.expert.person || cur.opts.expert.name}>
              <${Icon} name="users-round" size=${14} /><span>${t("Експерт")}: ${cur.opts.expert.name}</span>
              <button type="button" class="icon-btn sm" aria-label=${t("Прибрати експерта")} onClick=${() => wbSetOpt({ expert: null })}><${Icon} name="x" size=${12} /></button></span>`}
            ${cur.opts && cur.opts.skill && html`<span class="strip-btn on" title=${cur.opts.skill.name}>
              <${Icon} name="puzzle" size=${14} /><span>${t("Скіл")}: /${cur.opts.skill.display || cur.opts.skill.name}</span>
              <button type="button" class="icon-btn sm" aria-label=${t("Прибрати скіл")} onClick=${() => wbSetOpt({ skill: null })}><${Icon} name="x" size=${12} /></button></span>`}
            <span class="strip-sep"></span>
            <button class="strip-btn" onClick=${optionsMenu}><${ActionIcon} name="sliders-horizontal" size=${14} /><span>${t("Опції")}</span><${Icon} name="chevron-up" size=${12} class="chev" /></button>
            <span class="grow"></span>
            ${!agentic && html`<span class="muted" style="font-size:12px;padding:0 8px">${t("простий чат")}</span>`}
          </div>
        </div></div>
      </div>
    </div>
    <div class="home-below">
      <div class="card home-card history-column">
        <div class="home-card-head"><h2>${t("Останні чати")}</h2>${count ? html`<span class="badge soft">${count}</span>` : null}<span class="grow"></span>
          <button type="button" class="icon-btn sm" aria-label=${t("Нова задача")} title=${t("Нова задача")} onClick=${focusComposer}><${Icon} name="plus" size=${15} /></button></div>
        ${liveRoom && html`<button type="button" class="recent-item room-active-recent" onClick=${()=>openRoomChat(roomState.id)}>
          <span class="recent-ic"><${Icon} name="radio" size=${16}/></span>
          <span class="grow" style="min-width:0"><span class="recent-title ellipsis" style="display:block">${getLang()==="en"?"Agent chat":"Чат з агентом"}</span>
            <span class="recent-preview ellipsis" style="display:block">${t("Агент підключився")}</span></span>
          <span class="live-dot"></span><${Icon} name="chevron-right" size=${14} class="recent-chev"/></button>`}
        ${recent.slice(0,liveRoom?5:6).map((c) => html`<button class="recent-item" key=${c.id} onClick=${() => nav("/chat/" + c.id)}>
          <span class="recent-ic"><${BrandIcon} ...${engineBrand(c.engine)} size=${16} /></span>
          <span class="grow" style="min-width:0"><span class="recent-title ellipsis" style="display:block">${c.name}</span>
            <span class="recent-preview ellipsis" style="display:block">${plainPreview(c.progress && c.progress.active ? c.progress.text : c.last_message ? c.last_message.text : "") || t("немає повідомлень")}</span></span>
          <time>${ago(c.last_activity_ts)}</time><${Icon} name="chevron-right" size=${14} class="recent-chev" /></button>`)}
        ${!liveRoom && !recent.length && html`<div class="recent-empty"><span class="re-ic"><${Icon} name="message-square-plus" size=${20} /></span>
          <b>${t("Чатів ще немає")}</b><span>${t("Опишіть першу задачу вище — агент почне з неї.")}</span>
          <button class="btn sm" onClick=${focusComposer}><${ActionIcon} name="square-pen" size=${13} />${t("Написати задачу")}</button></div>`}
      </div>
      <div class="card home-card connection-column">
        ${!guide&&tunnelOpen ? html`<${TunnelCard} onClose=${closeTunnel} holder=${inviteHolder} onStatus=${setCurrentTunnel} />` : html`
        <div class="stat-list">
          ${s.accepting === false && html`<div class="tc-paused" role="status"><${Icon} name="pause" size=${14}/>${t("Доступ призупинено")}</div>`}
          <div class="stat-line"><span class="stat-ic"><${Icon} name="plug-zap" size=${14} /></span><span class="grow">${t("Розширення Chrome")}</span>
            <span class=${cx("stat-pill", ext.connected ? "ok" : "bad")}><i></i>${ext.connected ? t("підключене") : t("немає")}</span></div>
          <button type="button" class="stat-line clickable home-tunnel" aria-expanded="false" ref=${tunnelTrigger} onClick=${() => setTunnelOpen(true)} title=${t("Тунель і запрошення")}>
            <span class="stat-ic"><${Icon} name="radio" size=${14} /></span>
            <span class="grow">${t("Тунель")}</span>
            <span class=${cx("stat-pill", connected ? "ok" : hasURL || roomState.state === "pending" ? "waiting" : "bad")}><i></i>
              ${connected ? t("онлайн") : hasURL ? t("Адреса є") : roomState.state === "pending" ? "…" : t("офлайн")}</span>
            <${Icon} name="chevron-right" size=${14} class="muted" />
          </button>
          ${!guide&&html`<${HomeLinks} info=${s.room_tunnel} holder=${inviteHolder} onStatus=${setCurrentTunnel}/>`}
          <${CommandMeter} info=${exec}/>
        </div>
        <button type="button" class="home-card-head live-head" style="padding-top:12px" title=${commandLabel} onClick=${() => save("homeFeedOpen", !feedOpen, setFeedOpen)} aria-expanded=${feedOpen}>
          <h2>${t("Наживо")}</h2><span class="live-dot" aria-hidden="true"></span><span class="grow"></span>
          <span class="muted" style="font-size:11.5px">${t("дії агентів")}</span><${Icon} name="chevron-down" size=${14} class=${cx("live-chev", feedOpen && "open")} /></button>
        ${feedOpen&&!guide ? html`<${LiveFeed} />` : null}`}
      </div>
    </div>
    ${!guide&&localModules(moduleSnapshot).some(m=>m.home)&&html`<${LocalHomeSlots}/>`}
  </div></div>`;
}
