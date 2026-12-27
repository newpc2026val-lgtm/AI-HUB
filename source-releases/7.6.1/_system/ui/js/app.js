import {startDesktopPolish} from "./hub-polish.js";
import {animateRoute,homeRouteKey} from "./route-motion.js";
// AI Sync Hub 5.4 — каркас програми: бічна панель, маршрути, палітра команд, запити дозволів
import { html, render, useState, useEffect, useLayoutEffect, useMemo, Icon, useStore, refresh, startEvents, useRoute, nav, cx, ago, prefs, POST, saveSetting,
  ModalHost, MenuHost, PopHost, useToasts, dismissToast, useRef, openMenu, promptBox, confirmBox, toast, KEY, openModal, closeModal, onEvent, applyAccent, applyTheme, acceptThemeFromConfig, startFx, BrandIcon } from "./lib.js";
import {ThermalSettings,DesktopPage,TelegramPage,CompassPage,EmberPage,useOptionalStyles} from "./optional-pages.js";
import {useDesktopNavigation,chooseDesktop,compassNav} from "./sidebar-nav.js";
import { PetHost } from "./pet-slots.js";
import { useGuidance, GuideLayer, PracticeFolderName, L as guideText } from "./guide.js";
import {SideNavigation,emberCommands,Grip,moveChat,handleClick} from "./sidebar-nav.js";
import { engineBrand, optionalUiEnabled, engineOptionalKind, OPTIONAL_UI_IDS } from "./picker.js";
import { watchSystemTheme } from "./theme.js";
import { startBorderGlow } from "./borderglow.js";
import { startEmoji } from "./emoji.js";
import { ToolApproval } from "./kit.js";
import { t, useLang, detectLanguage, applyConfigLang } from "./i18n.js";
import { HomePage } from "./pages/home.js";
import {showAccess,openHomeTunnel} from "./room-navigation.js";
import { ChatPage, PracticeChatPage, RoomsPage, SettingsPage, ModelsPage, WbPage, WbChatPage } from "./lazy-page.js";
import {uniqueHubChats,workspaceGroup} from "./workspace-chats.js";
import { useModules, moduleEnabled, routeEnabled, routeModule, moduleTitle } from "./module-registry.js";
import { ModulesPage, DisabledModule, LocalModulePage } from "./pages/modules.js";
import { AccountPanel } from "./account.js";
import { NotificationBell,NotificationPage } from "./notification-center.js";

applyTheme(document.documentElement.dataset.themeMode || prefs.get("theme54", "light"), { animate: false });
watchSystemTheme();
applyAccent(prefs.get("accent54", "blue"));

const NAV = [
  { path: "/", label: "Нове завдання", icon: "message-circle-plus" },
  { path: "/rooms", label: "Кімнати", icon: "users-round" },
];

function chatHealth(c) {
  if (c.health === "dead") return "bad";
  if (c.arena && c.arena.state === "generating") return "ok live";
  if (c.progress && c.progress.active) return "ok live";
  if (c.agent_seen_ago !== null && c.agent_seen_ago < 600) return "ok";
  if (c.arena && c.arena.chat_id) return "info";
  return "";
}

function ChatRow({ c, active, drop, practice }) {
  const menu = (e) => openMenu(e, [
    { icon: "pencil", label: t("Перейменувати"), onClick: async () => { const n = await promptBox(t("Перейменувати чат"), t("Назва"), c.name); if (n) { await fetchPatch(c.id, { name: n }); refresh(); } } },
    { icon: "folder-input", label: t("У папку…"), onClick: () => moveToFolder(c) },
    { icon: "folder-open", label: t("Відкрити папку чату"), onClick: () => c.folder && POST("/api/v5/open-path", { path: c.folder }, { quiet: true }).catch(() => {}) },
    "-",
    { icon: "trash-2", label: t("Видалити чат"), danger: true, onClick: async () => { if (await confirmBox(t("Видалити чат?"), t("«{name}» і його історію буде видалено. Папку чату перенесемо в кошик.", { name: c.name }), t("Видалити"), true)) { await fetch(`/api/chats/${c.id}`, { method: "DELETE", headers: { "X-Hub-Key": KEY } }); nav("/"); refresh(); } } },
  ]);
  return html`<div class=${cx("chat-row", active && "active", c.health === "dead" && "dead")} onDragStart=${e=>e.preventDefault()}
      onPointerDown=${e=>moveChat(e,c.id,c.group,drop)} onClickCapture=${handleClick}
      data-hub-chat-id=${practice?undefined:c.id} data-guide=${practice?"chat":undefined} role=${practice?"button":undefined} tabIndex=${practice?0:undefined}
      onClick=${practice||(()=>nav("/chat/" + c.id))} onContextMenu=${practice?undefined:menu}
      onKeyDown=${practice?(e)=>{if(e.key==="Enter"){e.preventDefault();practice()}}:undefined}>
    <${BrandIcon} ...${engineBrand(c.engine)} size=${15} />
    <span class="name">${c.name}</span>
    ${chatHealth(c).includes("live") || chatHealth(c) === "bad" ? html`<span class=${"dot " + chatHealth(c)}></span>` : null}
    ${c.plan_progress && html`<span class="badge soft">${c.plan_progress.done}/${c.plan_progress.total}</span>`}
    ${c.questions_open > 0 && html`<${Icon} name="message-circle-question" size=${13} class="q-flag" />`}
    ${c.unread > 0 && html`<span class="badge count">${c.unread}</span>`}
    ${drop&&html`<${Grip} folder />`}
    ${!practice&&html`<button class="row-menu" aria-label=${t("Ще…")} onClick=${(e) => { e.stopPropagation(); menu(e); }}><${Icon} name="ellipsis" size=${14} /></button>`}
  </div>`;
}

async function fetchPatch(id, body) {
  const r = await fetch(`/api/chats/${id}`, { method: "PATCH", headers: { "X-Hub-Key": KEY, "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) toast(t("Не вдалося змінити чат"), "bad");
}
async function moveToFolder(c) {
  const g = await promptBox(t("Перенести в папку"), t("Назва папки (порожньо — без папки)"), c.group || "", t("Напр.: Роботи"));
  if (g === null) return;
  await POST(`/api/v5/chats/${c.id}/group`, { group: g }); refresh();
}

// 6.0: меню папки в бічній панелі (три крапки завжди видно)
function folderMenu(e, name, items, changeGroup) {
  openMenu(e, [
    { icon: "pencil", label: t("Перейменувати папку"), onClick: async () => {
      const next = (await promptBox(t("Перейменувати папку"),t("Назва"),name))?.trim();
      if(next && next !== name) await changeGroup(name,items,next);
    } },
    { icon: "folder-minus", label: t("Прибрати папку (чати лишаться)"), onClick: () => changeGroup(name,items,"") },
  ]);
}
function Folder({ name, items, route, open, toggle, onDrop, changeGroup, practice }) {
  return html`<div class="folder-group">
    <div data-hub-folder=${practice?undefined:name} class=${cx("side-head folder-head", !open && "closed")} onClick=${toggle}
       data-guide=${practice?"folder":undefined} role=${practice?"button":undefined} tabIndex=${practice?0:undefined}
       aria-expanded=${practice?open:undefined} onKeyDown=${practice?e=>{if(e.key==="Enter"){e.preventDefault();toggle()}}:undefined}>
      <${Icon} name="chevron-down" size=${15} class="chev" /><${Icon} name=${open ? "folder-open" : "folder"} size=${13} />
      <span class="ellipsis grow" style="text-transform:none;letter-spacing:0;font-size:12.5px">${name}</span><span class="muted count">${items.length}</span>
      ${!practice&&html`<button class="row-menu" aria-label=${t("Ще…")} onClick=${(e) => { e.stopPropagation(); folderMenu(e, name, items, changeGroup); }}><${Icon} name="ellipsis" size=${14} /></button>`}
    </div>
    <div class=${cx("folder-children", !open && "closed")} inert=${!open}><div>
      ${items.map((c) => html`<${ChatRow} c=${c} drop=${onDrop} active=${practice?route==="/guide-chat":route === "/chat/" + c.id} key=${c.id} practice=${practice}/>`)}
    </div></div>
  </div>`;
}

function Sidebar({ route, collapsed, setCollapsed, guide }) {
  const { state } = useStore();
  const lang=useLang(), {snapshot:moduleSnapshot}=useModules();
  // Only modules that are actually installed, enabled and have a panel appear here.
  // Available-but-not-installed catalog entries never become sidebar items.
  const moduleItems=guide?[]:[{path:"/modules",label:lang==="en"?"Modules":"Модулі",icon:"puzzle",localized:true},...(moduleSnapshot?.modules||[]).filter(m=>m.installed&&(m.effectiveEnabled??m.enabled)&&m.source!=="builtin"&&/^(local|github)\.[a-z0-9][a-z0-9-]{0,62}$/.test(m.id)&&m.panel).map(m=>({path:"/module/"+m.id,label:moduleTitle(m,lang),icon:"blocks",localized:true}))];
  const s = state || {};
  const [openF, setOpenF] = useState(prefs.get("openFolders", {}));
  const toggleF = (k, fallback = true) => { const n = { ...openF, [k]: !(openF[k] ?? fallback) }; setOpenF(n); prefs.set("openFolders", n); };
  const isOpen = (k, d = true) => openF[k] ?? d;
  const chats = useMemo(()=>guide?[]:uniqueHubChats(s.chats),[guide,s.chats]);
  const live = chats.filter((c) => !c.archived && c.health !== "dead" && !c.pending_invite);
  const dead = chats.filter((c) => !c.archived && c.health === "dead");
  const archived = chats.filter((c) => c.archived);
  // 5.4: чати згруповані за робочою папкою, вибраною на головній; без папки (простий чат) — окремо, без заголовка
  const groupOf = (c) => workspaceGroup(c,s.settings?.sidebar_groups||[]);
  const groups = useMemo(() => {
    const m = new Map();
    for (const c of live) { const g = groupOf(c); if (!m.has(g)) m.set(g, []); m.get(g).push(c); }
    return m;
  }, [chats,s.settings?.sidebar_groups]);
  const loose = (groups.get("") || []).sort((a, b) => (b.pinned_ts || 0) - (a.pinned_ts || 0));
  const explicit = Array.isArray(s.settings?.sidebar_groups) ? s.settings.sidebar_groups.filter(n=>typeof n==="string"&&n.trim()) : [];
  const named = [...new Set([...groups.keys(),...explicit])].filter(Boolean).sort();
  const folderBusy = useRef(false);
  const onDrop = async (id, folder) => {
    try { await POST(`/api/v5/chats/${id}/group`, { group: folder }); refresh(); }
    catch { /* request reports the error */ }
  };
  const changeGroup = async (old,items,next) => {
    if(folderBusy.current || old===next)return;
    if(next && named.includes(next))return toast(t("Така папка вже є."),"warn");
    if(Array.from(next).length>60 || /[\u0000-\u001f\u007f]/.test(next) || (!old&&explicit.length>=128))
      return toast(t("До 128 папок, до 60 символів у назві."),"warn");
    folderBusy.current=true;
    try {
      // Existing chat memberships are updated through the established group
      // action. An empty group is a profile label, never a shared directory.
      for(const c of items)await POST(`/api/v5/chats/${c.id}/group`,{group:next});
      if(!old||explicit.includes(old)){
        const updated=explicit.filter(n=>n!==old);
        if(next)updated.push(next);
        if(!await saveSetting("sidebar_groups",updated))return;
      }else await refresh();
      if(!old){
        if(!isOpen("__chats"))toggleF("__chats");
        toast(t("Папку створено — перетягніть у неї чати"),"ok");
        requestAnimationFrame(()=>Array.from(document.querySelectorAll(".folder-head .ellipsis"))
          .find(el=>el.textContent===next)?.closest(".folder-head")?.scrollIntoView({block:"nearest",behavior:"instant"}));
      }
    }catch{refresh()}finally{folderBusy.current=false}
  };
  const newFolder = async () => {
    if(guide)return;
    const name = (await promptBox(t("Нова папка"), t("Назва папки"), "", t("Напр.: Проєкт X")))?.trim();
    if(name) await changeGroup("",[],name);
  };

  const desktopItems = useDesktopNavigation(moduleEnabled(moduleSnapshot,"hub.temperatures"));
  const opened=guide?guide.open:isOpen("__chats");
  const practiceChat=guide?{id:"guide-only",name:guideText("Ідеї для проєкту","Project ideas"),engine:{provider:"direct"}}:null;
  return html`<aside class="side">
    <div class="brand">
      <div class="brand-text grow"><span class="brand-name">AI Sync Hub</span><span class="brand-ver">v${s.version || "5"}</span></div>
      <button type="button" class="btn ghost icon-only sm collapse" aria-expanded=${!collapsed} aria-label=${collapsed ? t("Розгорнути панель") : t("Згорнути панель")}
        onClick=${(e) => { e.stopPropagation(); setCollapsed(!collapsed); }}><${Icon} name="panel-left" size=${15} stroke=${2}/></button>
    </div>
    <${SideNavigation} items=${[...NAV.filter(n=>n.path!=="/rooms"||optionalUiEnabled(moduleSnapshot,"rooms")), {path:"/sky",label:"Skyline",icon:"orbit"},{path:"/telegram",label:"Telegram",icon:"send"}, ...desktopItems, ...moduleItems]} moduleSnapshot=${moduleSnapshot} route=${route} collapsed=${collapsed} setCollapsed=${setCollapsed}
      workspace=${html`<section class="side-section workspace-lock" aria-label=${guideText("Робочий простір","Workspace")}>
        <div class="workspace-head" data-hub-folder="">
          <button type="button" aria-expanded=${opened} aria-controls="workspace-body" data-guide=${guide?"workspace":undefined}
            class=${cx("side-head workspace-title", !opened && "closed")} onClick=${() => {if(!guide)toggleF("__chats")}}>
            <${Icon} name="chevron-down" size=${15} class="chev" /><span>${guideText("Робочий простір","Workspace")}</span>
          </button>
          <button class="btn ghost sm icon-only act" aria-label=${t("Нова папка")} data-guide=${guide?"add-folder":undefined} onClick=${newFolder}><${Icon} name="folder-plus" size=${15} /></button>
        </div>
        <div id="workspace-body" class=${cx("folder-children", !opened && "closed")} inert=${!opened}><div style="padding-top:2px">
          ${guide?html`
            ${guide.step==="name-folder"&&html`<${PracticeFolderName} guide=${guide}/>`}
            ${guide.folder&&html`<${Folder} name=${guide.folder} items=${[practiceChat]} route=${route} open=${guide.folderOpen}
                toggle=${()=>{}} practice=${()=>{}}/>`}
          `:html`${named.map(g => html`<${Folder} key=${g} name=${g} items=${groups.get(g)||[]} route=${route} open=${isOpen("f:"+g)}
            toggle=${()=>toggleF("f:"+g)} onDrop=${onDrop} changeGroup=${changeGroup} />`)}
          <div class="hub-ungroup" data-hub-folder="">
            ${loose.map((c) => html`<${ChatRow} c=${c} drop=${named.length?onDrop:null} active=${route === "/chat/" + c.id} key=${c.id} />`)}
          </div>
          ${!guide && !live.length && html`<div class="side-empty">${t("Ще немає чатів — створіть перший.")}</div>`}
          ${[["__dead", dead, "skull", t("Мертві чати")], ["__arch", archived, "archive", t("Архів")]].map(([key,items,icon,label]) =>
            items.length>0 && html`<div class="workspace-sub" key=${key}>
              <button type="button" class=${cx("side-head", !isOpen(key,false) && "closed")} aria-expanded=${isOpen(key,false)} aria-controls=${"hub-"+key} onClick=${()=>toggleF(key,false)}>
                <${Icon} name="chevron-down" size=${15} class="chev" /><${Icon} name=${icon} size=${13} /><span>${label}</span><span class="muted count">${items.length}</span></button>
              <div id=${"hub-"+key} class=${cx("folder-children", !isOpen(key,false) && "closed")} inert=${!isOpen(key,false)}><div>
                ${items.map(c => html`<${ChatRow} c=${c} key=${c.id} active=${route === "/chat/"+c.id} />`)}
              </div></div>
            </div>`)}`}

        </div></div>
      </section>`} />
    ${collapsed && live.length > 0 && html`<div class="rail-chats">
      ${live.slice(0, 6).map((c) => html`<button key=${c.id} class=${cx("rail-chat tip", route === "/chat/" + c.id && "active", c.health === "dead" && "dead")} data-tip=${c.name} aria-label=${c.name} onClick=${() => nav("/chat/" + c.id)}>
        <span class="rail-ava">${(c.name || "?").trim().charAt(0).toUpperCase()}</span>
        ${c.unread > 0 && html`<i class="rail-unread"></i>`}</button>`)}
    </div>`}
    <div class="side-foot account-footer">
      ${guide?html`<button type="button" class="acc-panel" disabled data-guide="settings"><${Icon} name="user-round" size=${20}/><span class="acc-panel-text"><span class="acc-name">${lang==="en"?"Account":"Акаунт"}</span></span></button>`:html`<div class="account-footer-main"><${AccountPanel} collapsed=${collapsed}/>${moduleSnapshot?.installMode==="public"&&html`<${NotificationBell} route=${route}/>`}</div>`}
    </div>
  </aside>`;
}

// ── палітра команд (Ctrl+K) — Kokonut «action-search-bar» ───────────────
function Palette() {
  const {snapshot:moduleSnapshot}=useModules(),lang=useLang();
  const desktop = useDesktopNavigation(moduleEnabled(moduleSnapshot,"hub.temperatures"));
  const searchInput = useRef(null);
  useLayoutEffect(() => { searchInput.current?.focus({ preventScroll: true }); }, []);
  const { state } = useStore();
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const groups = useMemo(() => {
    const acts = [
      { icon: "square-pen", label: t("Нова задача"), desc: t("поле запиту на головній"), kbd: "Ctrl N", go: () => { nav("/"); setTimeout(() => { const x = document.querySelector(".home-composer [role=textbox]"); if (x) x.focus(); }, 80); } },
      ...(moduleEnabled(moduleSnapshot,"hub.mistralember")?emberCommands():[]),
      ...desktop.filter(item=>routeEnabled(moduleSnapshot,item.path)).map(item=>({...item,desc:t("сторінка"),go:chooseDesktop})),
      ...[...NAV,...compassNav()].filter(n=>routeEnabled(moduleSnapshot,n.path)&&(n.path!=="/rooms"||optionalUiEnabled(moduleSnapshot,"rooms"))).map((n) => ({ icon: n.icon, label: t(n.label), desc: t("сторінка"), go: () => nav(n.path) })),
      {icon:"blocks",label:lang==="en"?"Modules":"Модулі",desc:t("сторінка"),go:()=>nav("/modules")},
      { icon: "settings", label: t("Налаштування"), desc: t("сторінка"), go: () => nav("/settings") },
      ...(optionalUiEnabled(moduleSnapshot,"rooms")?[
      { icon: "users-round", label: t("Запросити агента"), desc: t("Локальний чат · папка за бажанням"), go: () => nav("/rooms") },
      { icon: "radio", label: t("Тунель і запрошення"), desc: "localhost.run · HTTPS", go:openHomeTunnel },
      { icon: "book-open", label: t("Довідник"), desc: "AI Sync Hub", go:()=>showAccess(true) },
      ]:[]),
    ];
    const chats = ((state && state.chats) || []).filter((c) => !c.pending_invite).map((c) => ({ brand: engineBrand(c.engine), label: c.name, desc: (c.folder_names && c.folder_names[0] && c.folder_names[0].name) || t("чат"), go: () => nav("/chat/" + c.id) }));
    const crew = ((state && state.crew) || []).map((p) => ({ icon: "users-round", label: p.name, desc: t("команда"), go: () => nav("/crew/" + p.id) }));
    const tq = q.trim().toLowerCase();
    const f = (l) => (tq ? l.filter((i) => (i.label + " " + i.desc).toLowerCase().includes(tq)) : l);
    return [[t("Дії"), f(acts)], [t("Чати"), f(chats).slice(0, tq ? 30 : 6)], [t("Команди агентів"), []]].filter((g) => g[1].length);
  }, [q, state, desktop, moduleSnapshot, lang]);
  const flat = groups.flatMap((g) => g[1]);
  const run = (i) => { if (!i) return; closeModal(); i.go(); };
  const keyboard = useRef(false);
  useLayoutEffect(() => {
    if (keyboard.current) {
      keyboard.current = false;
      document.querySelector(".palette .res .it.sel")?.scrollIntoView({block:"nearest",inline:"nearest",behavior:"instant"});
    }
  }, [sel]);
  let n = -1;
  return html`<div class="modal palette asb" onKeyDown=${(e) => {
      if (e.key === "ArrowDown") { e.preventDefault(); keyboard.current = true; setSel((x) => Math.max(0,Math.min(flat.length - 1, x + 1))); }
      if (e.key === "ArrowUp") { e.preventDefault(); keyboard.current = true; setSel((x) => Math.max(0, x - 1)); }
      if (e.key === "Enter" && !e.isComposing && e.target === searchInput.current) { e.preventDefault(); run(flat[sel]); }
    }}>
    <div class="palette-input"><${Icon} name="search" size=${17} /><input ref=${searchInput} placeholder=${t("Що зробити? Чат, дія, сторінка…")} value=${q} onInput=${(e) => { setQ(e.target.value); setSel(0); }} />
      ${q ? html`<button class="icon-btn sm" onClick=${() => { setQ(""); setSel(0); searchInput.current?.focus(); }}><${Icon} name="x" size=${14} /></button>` : html`<span class="kbd">Ctrl K</span>`}</div>
    <div class="res">${groups.map(([title, list]) => html`<div class="asb-group"><div class="asb-head">${title}</div>
      ${list.map((i) => { n++; const k = n; return html`<div class=${cx("it", k === sel && "sel")} style=${{ animationDelay: Math.min(k, 10) * 18 + "ms" }} onPointerMove=${() => setSel(k)} onClick=${() => run(i)}>
        <span class="asb-ic">${i.brand ? html`<${BrandIcon} ...${i.brand} size=${16} />` : html`<${Icon} name=${i.icon} size=${16} />`}</span>
        <span class="grow ellipsis">${i.label}</span><span class="asb-desc">${i.desc}</span>${i.kbd ? html`<span class="kbd">${i.kbd}</span>` : null}</div>`; })}</div>`)}
      ${!flat.length && html`<div class="muted" style="padding:22px;text-align:center">${t("Нічого не знайдено")}</div>`}</div>
    <div class="palette-foot"><span class="kbd">↑</span><span class="kbd">↓</span>${t("вибір")}<span class="kbd">Enter</span>${t("відкрити")}<span class="kbd">Esc</span>${t("закрити")}</div>
  </div>`;
}
function openPalette() { openModal(() => html`<${Palette} />`); }

// ── тости (React Bits SwipeToast — змахніть убік) і запити дозволів (Kokonut ai-tool-approval) ──
function SwipeToast({ tt }) {
  const ref = useRef(null);
  const st = useRef(null);
  const down = (e) => { st.current = { x: e.clientX, id: e.pointerId }; ref.current.setPointerCapture(e.pointerId); ref.current.classList.add("dragging"); };
  const move = (e) => { if (!st.current) return; const dx = e.clientX - st.current.x; ref.current.style.transform = `translateX(${dx}px)`; ref.current.style.opacity = String(Math.max(0, 1 - Math.abs(dx) / 220)); };
  const up = (e) => {
    if (!st.current) return; const dx = e.clientX - st.current.x; st.current = null; ref.current.classList.remove("dragging");
    if (Math.abs(dx) > 90) { ref.current.style.transform = `translateX(${dx > 0 ? 420 : -420}px)`; ref.current.style.opacity = "0"; setTimeout(() => dismissToast(tt.id), 200); }
    else { ref.current.style.transform = ""; ref.current.style.opacity = ""; }
  };
  const kind = tt.kind === "bad" ? "bad" : tt.kind === "ok" ? "ok" : tt.kind === "warn" ? "warn" : "accent";
  const icon = tt.icon || (tt.kind === "bad" ? "circle-x" : tt.kind === "ok" ? "circle-check" : tt.kind === "warn" ? "triangle-alert" : "bell");
  const click = () => { if (tt.onClick) { tt.onClick(); dismissToast(tt.id); } };
  return html`<div class=${cx("toast", "t-" + kind, tt.leaving && "leaving", tt.onClick && "clickable")} ref=${ref} onPointerDown=${down} onPointerMove=${move} onPointerUp=${up} onPointerCancel=${up} onClick=${click}>
    <span class="toast-ic"><${Icon} name=${icon} size=${17} /></span>
    <div class="grow toast-body">${tt.title ? html`<b class="toast-title">${tt.title}</b>` : null}<div class="toast-text">${tt.text}</div></div>
    <button class="toast-x" aria-label=${t("Закрити")} onPointerDown=${(e) => e.stopPropagation()} onClick=${(e) => { e.stopPropagation(); dismissToast(tt.id); }}><${Icon} name="x" size=${14} /></button>
    <svg class="toast-rim" aria-hidden="true" style=${{"--toast-life":(tt.ms||4200)+"ms"}}><rect class="rim-track" x="1" y="1" rx="12" pathLength="100"/><rect class="rim-glow" x="1" y="1" rx="12" pathLength="100"/><rect class="rim-head" x="1" y="1" rx="12" pathLength="100"/></svg></div>`;
}
function Toasts() {
  const list = useToasts();
  const { state } = useStore();
  const approvals = (state && state.approvals) || [];
  const decide = async (a, ok, minutes) => { await POST(`/api/v5/approvals/${a.id}`, { approve: ok, allow_minutes: minutes || 0 }); refresh(); };
  return html`<div class="toasts">
    ${approvals.slice(0, 3).map((a) => html`<div class="toast approval" key=${a.id} style="padding:0;background:none;box-shadow:none;width:420px;max-width:440px"><${ToolApproval} a=${a} onDecide=${decide} /></div>`)}
    ${list.map((tt) => html`<${SwipeToast} tt=${tt} key=${tt.id} />`)}
  </div>`;
}

function AuthGate() {
  return html`<div style="height:100vh;display:grid;place-items:center"><div class="card pad" style="max-width:440px;text-align:center">
    <${Icon} name="lock" size=${28}/>
    <h2 style="margin:0 0 6px">${t("Потрібен ключ доступу")}</h2>
    <div class="muted">${t("Відкрийте інтерфейс із вікна програми AI Sync Hub — ключ передається автоматично.")}</div></div></div>`;
}
function Offline() {
  return html`<div style="height:100vh;display:grid;place-items:center"><div class="empty">
    <div class="em-icon"><${Icon} name="unplug" size=${24} /></div><div style="font-weight:600;color:var(--text)">${t("Немає звʼязку з хабом")}</div>
    <div>${t("Програма перезапускається або закрита. Перепідключення…")}</div><button class="btn" onClick=${() => refresh()}>${t("Спробувати знову")}</button></div></div>`;
}

function App() {
  const route = useRoute();
  const st = useStore();
  const {snapshot:moduleSnapshot}=useModules();
  useOptionalStyles(moduleSnapshot);
  const lang=useLang();
  const [collapsed, setRail] = useState(prefs.get("collapsed", false));
  // The host registry identifies installation mode. Before it is verified, fail closed.
  const legacyTour=!!moduleSnapshot&&(moduleSnapshot.installMode==="legacy"||moduleSnapshot.installMode===undefined);
  const guide=useGuidance(route,!st.loading&&!st.error&&!!st.state&&!!KEY,legacyTour);
  const mainRef=useRef(null),lastPage=useRef(null);
  // First Home is owned by the cold-start intro. Later route entries are actual groups.
  useLayoutEffect(()=>{
    const previous=lastPage.current;
    if(previous===route||guide||!mainRef.current)return;
    lastPage.current=route;
    if(!previous&&route==="/")return;
    return animateRoute(mainRef.current,route);
  },[route,!!guide,!!st.state]);
  const setCollapsed = (v) => {
    if (v===collapsed) return;
    const app=document.querySelector(".app");
    if (app) {
      clearTimeout(app._railTransition);
      app.dataset.rail=v?"fold":"unfold";
      app._railTransition=setTimeout(()=>{delete app.dataset.rail;},570);
    }
    setRail(v);
  };
  const firstTheme = useRef(true);
  useLayoutEffect(() => {
    if (!st.loading || !KEY || st.error === "auth") document.getElementById("first-paint")?.remove();
  }, [st.loading, st.error]);
  useEffect(() => { prefs.set("collapsed", collapsed); }, [collapsed]);
  useEffect(() => {
    const k = (e) => {
      if (document.querySelector("dialog.orbit-modal[open],.hub-guide")) return;
      if ((e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === "k" || e.code === "KeyK")) { e.preventDefault(); openPalette(); }
      if ((e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === "n" || e.code === "KeyN")) { e.preventDefault(); nav("/"); setTimeout(() => { const x = document.querySelector(".home-composer [role=textbox]"); if (x) x.focus(); }, 80); }
    };
    window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k);
  }, []);
  // A new web cache defaults to light. Commit the saved colors before
  // first paint so a dark desktop intro cannot reveal a white Home frame.
  useLayoutEffect(() => {
    const ss = (st.state && st.state.settings) || {};
    if (ss.accent) prefs.set("accent54", applyAccent(ss.accent));
    if (ss.theme) {
      const root = document.documentElement;
      if (firstTheme.current && root.dataset.themeMode !== ss.theme) {
        root.classList.add("hub-palette-commit");
        requestAnimationFrame(() => requestAnimationFrame(() => root.classList.remove("hub-palette-commit")));
      }
      acceptThemeFromConfig(ss.theme, {animate: !firstTheme.current});
      firstTheme.current = false;
    }
  }, [st.state && st.state.settings && st.state.settings.accent, st.state && st.state.settings && st.state.settings.theme]);
  useEffect(() => {
    const saved = (st.state && st.state.settings && st.state.settings.language) || "";
    if (saved) applyConfigLang(saved);
    detectLanguage();   // «Авто»: використовуємо мову пристрою.
  }, [st.state && st.state.settings && st.state.settings.language]);
  // авто-оновлення: якщо файли інтерфейсу змінилися (правка CSS/JS, перезапуск хаба) —
  // сторінка перезавантажується сама, щойно ви не друкуєте й не тримаєте відкритим діалог
  useEffect(() => {
    let known = null;
    const busy = () => {
      if (document.querySelector(".overlay, dialog[open], .att-row, .rooms-manual, .tunnel-card, .hub-guide")) return true;
      if (Array.from(document.querySelectorAll("textarea,.rooms-form input")).some(el => el.value)) return true;
      const el = document.activeElement;
      return !!(el && /^(INPUT|TEXTAREA)$/.test(el.tagName) && el.value);
    };
    let knownCode = '';
    const tick = async () => {
      if (document.hidden && known) return;
      try {
        const r = await fetch("/api/v5/ui/build", { headers: { "X-Hub-Key": KEY }, cache: "no-store" });
        if (!r.ok) return;
        const d = await r.json();
        if (knownCode && d.code && d.code !== knownCode && !window.__codeStale) {
          window.__codeStale = true;
          try {
            const bar = document.createElement("div");
            bar.id = "hub-restart-hint";
            bar.style.cssText = "position:fixed;left:50%;transform:translateX(-50%);bottom:18px;z-index:99999;display:flex;gap:10px;align-items:center;padding:10px 14px;border-radius:12px;background:var(--surface,#1b1f27);box-shadow:0 10px 30px rgba(0,0,0,.45),0 0 0 1px var(--border,#333);font:13px/1.4 system-ui;color:var(--text,#e8e8ea)";
            bar.innerHTML = '<span>Оновлено серверний код — перезапустіть AI Sync Hub, щоб зміни запрацювали.</span><button style="border:0;border-radius:8px;padding:6px 10px;background:var(--accent,#4f7cff);color:#fff;cursor:pointer">Закрити</button>';
            bar.querySelector("button").onclick = () => bar.remove();
            document.body.appendChild(bar);
          } catch (e) { /* ignore */ }
        }
        if (!knownCode) knownCode = d.code || "";
        if (!known) { known = d.build; return; }
        if (d.build !== known && !busy()) location.reload();
      } catch (e) { /* хаб перезапускається — спробуємо наступного разу */ }
    };
    tick();
    const id = setInterval(tick, 30000);
    return () => clearInterval(id);
  }, []);
  useEffect(() => onEvent((d) => { if (d.kind === "ui" && d.data && d.data.route) nav("/" + d.data.route.replace(/^\/+/, "")); }), []);
  useEffect(() => onEvent((d) => {
    if (d.kind === "chat" && d.data && d.data.is_new && d.data.message && d.data.message.sender === "ai") {
      const c = ((st.state && st.state.chats) || []).find((x) => x.id === d.data.chat);
      if (!route.endsWith(d.data.chat)) {
        const body = String(d.data.message.text || "").replace(/[*`#>]/g, "").replace(/\s+/g, " ").trim();
        toast({ title: `${c ? c.name : t("Агент")} · ${t("нова відповідь")}`, text: body.length > 140 ? body.slice(0, 140) + "…" : (body || t("Агент надіслав повідомлення")),
          icon: "message-circle", onClick: () => nav("/chat/" + d.data.chat) }, "info", 6000);
      }
    }
  }), [route]);
  if (!KEY || st.error === "auth") return html`<${AuthGate} />`;
  // Keep the same native or HTML block placeholders while the first snapshot arrives.
  if (st.loading) return null;
  if (!st.state) return html`<${Offline} />`;
  if(new URLSearchParams(location.search).get("settingsWindow")==="1")
    return html`<div class="settings-host"><${SettingsPage}/><${ModalHost}/><${PopHost}/><${MenuHost}/><${Toasts}/></div>`;
  let page;
  const pageRoute=guide?.route||route, [, seg, arg] = pageRoute.split("/");
  if (!guide&&pageRoute==="/notifications") page=moduleSnapshot?.installMode==="public"?html`<${NotificationPage}/>`:html`<div class="page notifications-page"><div class="page-inner"><div class="card notification-empty" role="status">${moduleSnapshot?lang==="en"?"Notifications are available in the public Hub.":"Сповіщення доступні в публічному Hub.":lang==="en"?"Loading…":"Завантаження…"}</div></div></div>`;
  else if (!guide&&seg==="modules") page=html`<${ModulesPage} selectedId=${arg||""}/>`;
  else if (!guide&&seg==="module") page=html`<${LocalModulePage} id=${arg} key=${arg}/>`;
  else if (!guide&&seg!=="models"&&!routeEnabled(moduleSnapshot,pageRoute)) page=html`<${DisabledModule} id=${routeModule(pageRoute)}/>`;
  else if (guide&&seg==="guide-chat") page=html`<${PracticeChatPage} guide=${guide}/>`;
  else if (seg === "chat" && arg) {
    // Preserve chat records; do not mount known optional live-chat panes.
    const kind=engineOptionalKind((st.state.chats||[]).find(c=>c.id===arg)?.engine);
    page=kind&&!optionalUiEnabled(moduleSnapshot,kind)?html`<${DisabledModule} id=${OPTIONAL_UI_IDS[kind]}/>`:
      html`<${ChatPage} id=${arg} key=${arg} />`;
  }
  else if (seg === "crew") page = html`<div class="page"><div class="page-inner"><div class="empty">${t("«Команду агентів» прибрано — скоро буде краща система.")}</div></div></div>`;
  else if (pageRoute === "/desktop/thermal/settings") page = html`<${ThermalSettings}/>`;
  else if (seg === "desktop" && arg === "thermal") page = html`<${DesktopPage} />`;
  else if (seg === "telegram") page=html`<${TelegramPage} pane=${arg||"overview"}/>`;
  else if (seg === "sky") page = html`<${CompassPage} pane=${arg||"control"}/>`;
  else if (seg === "control" || seg === "memory") page = html`<${CompassPage} pane=${seg}/>`;
  else if (seg === "mistralember") page = html`<${EmberPage} pane=${arg} />`;
  else if (seg === "rooms") page = optionalUiEnabled(moduleSnapshot,"rooms")?html`<${RoomsPage} />`:
    html`<${DisabledModule} id=${OPTIONAL_UI_IDS.rooms}/>`;
  else if (seg === "models") page = html`<${ModelsPage} />`;
  else if (seg === "wb" && arg === "chat") { const wbId = pageRoute.split("/")[3] || ""; page = html`<${WbChatPage} id=${wbId} key=${wbId} />`; }
  else if (seg === "wb") page = html`<${WbPage} tab=${arg || ""} />`;
  else if (seg === "settings") page = html`<${SettingsPage} guide=${guide} />`;
  else page = html`<${HomePage} guide=${guide} />`;
  return html`<div class=${cx("app", !guide&&collapsed && "collapsed")}>
    <${Sidebar} route=${pageRoute} collapsed=${!guide&&collapsed} setCollapsed=${setCollapsed} guide=${guide} />
    <main ref=${mainRef} class="main" data-home-routes=${!guide&&homeRouteKey(pageRoute)?"1":undefined} data-cinema-scene=${guide?.step}>${st.error && html`<div class="conn-warn"><${Icon} name="wifi-off" size=${14} />${t("Звʼязок із хабом переривається: {err}", { err: st.error })}</div>`}${page}</main>
    <div class="theme-wash" aria-hidden="true"></div>
    ${guide?html`<${GuideLayer} guide=${guide}/>`:optionalUiEnabled(moduleSnapshot,"pet")&&html`<${PetHost} route=${route} />`}<${ModalHost} /><${PopHost} /><${MenuHost} /><${Toasts} />
  </div>`;
}

refresh();
startEvents();
startDesktopPolish();
startFx();
startBorderGlow();
render(html`<${App} />`, document.getElementById("root"));

setTimeout(startEmoji, 50);
