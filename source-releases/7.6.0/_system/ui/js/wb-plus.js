// «+»-меню в стилі WorkBuddy для режиму WorkBuddy на Головній:
// Add Files, Reference Files, Screenshot, Mode, Experts, Skills, Connectors.
import { html, useState, useEffect, Icon, BrandIcon, GET, openPop, cx } from "./lib.js";
import { getLang } from "./i18n.js";

const L = (uk, en) => (getLang() === "en" ? en : uk);
const cache = { experts: null, skills: null, connectors: null };

export function openWbPlus(ev, handlers) {
  openPop(ev, ({ close }) => html`<${WbPlusMenu} close=${close} h=${handlers} />`, { align: "left", above: true, cls: "wb-plus-pop" });
}

function SubSearch({ value, onChange, placeholder }) {
  return html`<div class="row" style="gap:8px;align-items:center;margin:4px 8px 8px;padding:0 8px;height:32px;border-radius:8px;background:var(--surface-2);box-shadow:inset 0 0 0 1px var(--border)">
    <${Icon} name="search" size=${13} class="muted" />
    <input value=${value} onInput=${(e) => onChange(e.target.value)} placeholder=${placeholder} autofocus
      style="border:0;background:none;outline:none;height:30px;flex:1;min-width:0;color:var(--text);font:inherit;font-size:12.5px" />
  </div>`;
}

function WbPlusMenu({ close, h }) {
  const [sub, setSub] = useState("");
  const [experts, setExperts] = useState(cache.experts);
  const [skills, setSkills] = useState(cache.skills);
  const [connectors, setConnectors] = useState(cache.connectors);
  const [q, setQ] = useState("");
  useEffect(() => {
    setQ("");
    if (sub === "experts" && !experts) GET("/api/wb/experts", { quiet: true }).then((r) => { cache.experts = r.items || []; setExperts(cache.experts); }).catch(() => setExperts([]));
    if (sub === "skills" && !skills) GET("/api/wb/skills", { quiet: true }).then((r) => { cache.skills = r.skills || []; setSkills(cache.skills); }).catch(() => setSkills([]));
    if (sub === "connectors" && !connectors) GET("/api/wb/connectors", { quiet: true }).then((r) => { cache.connectors = r.items || []; setConnectors(cache.connectors); }).catch(() => setConnectors([]));
  }, [sub]);
  const items = [
    { id: "files", icon: "paperclip", label: L("Додати файли", "Add Files"), run: () => { close(); h.onFiles(); } },
    { id: "ref", icon: "folder-open", label: L("Файли з папки", "Reference Files"), sub: "ref" },
    { id: "shot", icon: "image", label: L("Знімок екрана", "Screenshot"), run: () => { close(); h.onScreenshot(); } },
    { sep: true },
    { id: "experts", icon: "users-round", label: L("Експерти", "Experts"), sub: "experts" },
    { id: "skills", icon: "puzzle", label: L("Скіли", "Skills"), sub: "skills" },
    { id: "connectors", icon: "plug", label: L("Конектори", "Connectors"), sub: "connectors" },
  ];
  const needle = q.trim().toLowerCase();
  const expertList = (experts || []).filter((e) => !needle || (e.profession + " " + e.name + " " + e.description + " " + (e.tags || []).join(" ")).toLowerCase().includes(needle));
  const skillList = (skills || []).filter((s) => !needle || (s.name + " " + (s.description || "")).toLowerCase().includes(needle));
  const connList = (connectors || []).filter((c) => !needle || (c.name + " " + (c.description || "")).toLowerCase().includes(needle));
  const subTitle = { ref: L("Файли з папки", "Reference Files"), experts: L("Експерти", "Experts"), skills: L("Скіли", "Skills"), connectors: L("Конектори", "Connectors") };
  const pickExpert = (e) => { close(); if (h.onExpert) h.onExpert(e); else h.onText((e.prompt || e.profession || e.name || "").trim()); };
  const loadExpertPrompt = async (id) => {
    try {
      const r = await GET("/api/wb/expert-prompt?id=" + encodeURIComponent(id), { quiet: true });
      return (r && r.expert && r.expert.prompt) || "";
    } catch (err) { return ""; }
  };
  const pickSkill = (s) => { close(); if (h.onSkill) h.onSkill(s); else h.onText("/" + s.name + " "); };
  return html`<div class="wb-plus" style="display:flex;gap:6px;align-items:flex-start">
    <div class="arena-menu" style="min-width:238px">
      ${items.map((it) => (it.sep
        ? html`<div class="menu-sep" key="sep"></div>`
        : html`<button type="button" key=${it.id} class=${cx("am-item", sub === it.sub && it.sub && "on")} onMouseEnter=${() => it.sub && setSub(it.sub)} onClick=${(e) => { if (it.run) it.run(); else setSub(it.sub); }}>
            <${Icon} name=${it.icon} size=${18} /><span class="grow"><b>${it.label}</b></span>${it.sub ? html`<${Icon} name="chevron-right" size=${15} class="muted" />` : null}
          </button>`))}
    </div>
    ${sub && html`<div class="arena-menu" style="min-width:320px;max-height:400px;overflow:auto">
      <div class="am-head">${subTitle[sub]}</div>
      ${sub === "ref" && html`
        <button type="button" class="am-item" onClick=${(e) => { const r = e.currentTarget.getBoundingClientRect(); close(); h.onFolder(r); }}>
          <${Icon} name="folder-open" size=${18} /><span class="grow"><b>${L("Вибрати робочу папку…", "Choose a working folder…")}</b><span>${L("Hub передасть вміст вибраних папок як контекст", "The Hub passes the selected folders as context")}</span></span></button>
        <button type="button" class="am-item" onClick=${() => { close(); h.onFiles(); }}>
          <${Icon} name="paperclip" size=${18} /><span class="grow"><b>${L("Прикріпити файли…", "Attach files…")}</b><span>${L("Файли з ПК до цього запиту", "Files from this PC for this prompt")}</span></span></button>`}
      ${sub === "experts" && html`
        <${SubSearch} value=${q} onChange=${setQ} placeholder=${L("Пошук експертів…", "Search experts…")} />
        ${!experts && html`<div class="am-head" style="font-weight:500">${L("Завантажую…", "Loading…")}</div>`}
        ${experts && !expertList.length && html`<div class="am-head" style="font-weight:500">${L("Нічого не знайдено", "Nothing found")}</div>`}
        ${expertList.slice(0, 60).map((e) => html`<button type="button" key=${e.id} class="am-item" onClick=${() => pickExpert(e)} title=${e.description || ""}>
          ${e.avatar ? html`<img src=${e.avatar} alt="" loading="lazy" style="width:22px;height:22px;border-radius:6px;object-fit:cover;flex:none;background:var(--surface-3)" />` : html`<${Icon} name="users-round" size=${18} />`}
          <span class="grow"><b>${e.profession || e.id}</b><span>${e.name}</span></span></button>`)}`}
      ${sub === "skills" && html`
        <${SubSearch} value=${q} onChange=${setQ} placeholder=${L("Пошук скілів…", "Search skills…")} />
        ${!skills && html`<div class="am-head" style="font-weight:500">${L("Завантажую…", "Loading…")}</div>`}
        ${skills && !skillList.length && html`<div class="am-head" style="font-weight:500">${L("Нічого не знайдено", "Nothing found")}</div>`}
        ${skillList.slice(0, 60).map((s) => html`<button type="button" key=${s.name} class="am-item" onClick=${() => pickSkill(s)} title=${s.description || ""}>
          <${Icon} name="puzzle" size=${18} /><span class="grow"><b>${s.display_name || s.name}</b><span>${(s.description || "").slice(0, 80)}</span></span>${s.disabled ? html`<span class="badge">${L("вимкнено", "disabled")}</span>` : null}</button>`)}`}
      ${sub === "connectors" && html`
        <${SubSearch} value=${q} onChange=${setQ} placeholder=${L("Пошук конекторів…", "Search connectors…")} />
        ${!connectors && html`<div class="am-head" style="font-weight:500">${L("Завантажую…", "Loading…")}</div>`}
        ${connectors && !connList.length && html`<div class="am-head" style="font-weight:500">${L("Нічого не знайдено", "Nothing found")}</div>`}
        ${connList.slice(0, 60).map((c) => html`<button type="button" key=${c.id} class="am-item" onClick=${() => { close(); h.nav("/wb/connectors"); }} title=${c.description || ""}>
          ${c.icon ? html`<img src=${c.icon} alt="" style="width:20px;height:20px;object-fit:contain;flex:none" />` : html`<${Icon} name="plug" size=${18} />`}
          <span class="grow"><b>${c.name}</b><span>${(c.description || "").slice(0, 70)}</span></span>${c.enabled ? html`<span class="badge ok">${L("підключено", "connected")}</span>` : html`<span class="badge">${L("не підключено", "not connected")}</span>`}</button>`)}
      ${sub === "connectors" && html`<div class="am-head" style="padding-top:4px"><button type="button" class="btn ghost sm" onClick=${() => { close(); h.nav("/wb/connectors"); }}><${Icon} name="plug" size=${13} />${L("Каталог конекторів", "Connector catalogue")}</button></div>`}`}
    </div>`}
  </div>`;
}
