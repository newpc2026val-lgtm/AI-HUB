// WorkBuddy всередині «Робочого простору»: група як папка — «Останні» (чати без папки) і папки WorkBuddy.
import { html, useState, useEffect, Icon, BrandIcon, GET, cx, nav } from "./lib.js";
import { getLang } from "./i18n.js";

const L = (uk, en) => (getLang() === "en" ? en : uk);
const HEAD_STYLE = "text-transform:none;letter-spacing:0;font-size:12.5px";

function WbRow({ c, active }) {
  return html`<button type="button" class=${cx("chat-row", active && "active")} title=${c.title || c.preview || ""}
      style="width:100%;border:0;background:none;font:inherit;text-align:left" onClick=${() => nav("/wb/chat/" + c.id)}>
    <${BrandIcon} provider="workbuddy" size=${15} /><span class="name">${c.title || L("Без назви", "Untitled")}</span>
  </button>`;
}

export function WbSideSection({ route, open, toggle }) {
  const [chats, setChats] = useState(null);
  const [closed, setClosed] = useState({});
  useEffect(() => {
    let live = true;
    const load = () => GET("/api/wb/chats?limit=200", { quiet: true })
      .then((r) => { if (live) setChats(r.chats || []); })
      .catch(() => { if (live) setChats([]); });
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, 30000);
    return () => { live = false; clearInterval(timer); };
  }, []);
  const recent = (chats || []).filter((c) => !c.space);
  const groups = new Map();
  for (const c of chats || []) {
    if (!c.space) continue;
    if (!groups.has(c.space)) groups.set(c.space, { name: c.space, items: [] });
    groups.get(c.space).items.push(c);
  }
  const folders = [...groups.values()];
  const flip = (key) => (e) => { if (e) e.stopPropagation(); setClosed((m) => ({ ...m, [key]: !m[key] })); };
  const head = (key, icon, label, count) => html`<div class=${cx("side-head folder-head", closed[key] && "closed")} role="button" tabIndex=${0}
      aria-expanded=${!closed[key]} onClick=${flip(key)} onKeyDown=${(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); flip(key)(); } }}>
    <${Icon} name="chevron-down" size=${13} class="chev" /><${Icon} name=${icon} size=${13} />
    <span class="ellipsis grow" style=${HEAD_STYLE}>${label}</span><span class="muted count">${count}</span>
  </div>`;
  const body = (key, rows) => html`<div class=${cx("folder-children", closed[key] && "closed")} inert=${!!closed[key]}><div>${rows}</div></div>`;
  return html`<div class="folder-group wb-group">
    <div class=${cx("side-head folder-head wb-head", !open && "closed")} role="button" tabIndex=${0} aria-expanded=${open} onClick=${toggle}
        onKeyDown=${(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } }}>
      <${Icon} name="chevron-down" size=${13} class="chev" /><${BrandIcon} provider="workbuddy" size=${14} />
      <span class="ellipsis grow" style=${HEAD_STYLE}>WorkBuddy</span>
      ${chats && chats.length > 0 && html`<span class="muted count">${chats.length}</span>`}
      <button class="row-menu" aria-label=${L("Огляд WorkBuddy", "WorkBuddy overview")} title=${L("Огляд WorkBuddy", "WorkBuddy overview")}
        onClick=${(e) => { e.stopPropagation(); nav("/wb"); }}><${Icon} name="panel-right-open" size=${13} /></button>
    </div>
    <div class=${cx("folder-children", !open && "closed")} inert=${!open}><div>
      ${!chats && html`<div class="side-empty">${L("Читаю чати WorkBuddy…", "Reading WorkBuddy chats…")}</div>`}
      ${chats && chats.length === 0 && html`<div class="side-empty">${L("Чатів WorkBuddy не знайдено.", "No WorkBuddy chats found.")}</div>`}
      ${recent.length > 0 && html`<div class="folder-group">
        ${head("__recent", "clock", L("Останні", "Recent"), recent.length)}
        ${body("__recent", recent.map((c) => html`<${WbRow} key=${c.id} c=${c} active=${route === "/wb/chat/" + c.id} />`))}
      </div>`}
      ${folders.map((f) => html`<div class="folder-group" key=${f.name}>
        ${head("s:" + f.name, closed["s:" + f.name] ? "folder" : "folder-open", f.name, f.items.length)}
        ${body("s:" + f.name, f.items.map((c) => html`<${WbRow} key=${c.id} c=${c} active=${route === "/wb/chat/" + c.id} />`))}
      </div>`)}
    </div></div>
  </div>`;
}
