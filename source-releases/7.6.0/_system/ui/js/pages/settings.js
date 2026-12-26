import { CountryLanguage } from "../guide.js";
import { optionalUiEnabled } from "../picker.js";
import {showAccess} from "../room-navigation.js";
import {useModules,localModules,moduleTitle} from "../module-registry.js";
// Налаштування
import { html, useState, useEffect, useStore, Icon, api, saveSetting, cx, toast, Switch, prefs, copy, Select, ACCENTS, THEMES, applyAccent, chooseTheme, nav } from "../lib.js";
import { t, LANGS, LANG_NAME, getLangMode, getLang, getDetected, setLanguage, useLang } from "../i18n.js";
import { AccountPanel, openAvatarFlow, useAccount } from "../account.js";

const marks=[
 ["orbit","Орбіта","Orbit","app-icon.png"],["slate","Графіт","Slate","icon-slate.png"],
 ["tide","Приплив","Tide","icon-tide.png"],["paper","Порцеляна","Porcelain","icon-paper.png"]
];
const L=(uk,en)=>getLang()==="en"?en:uk;

// Яка іконка до якого сигналу (id приходять із /api/v5/state → sounds)
const SOUND_ICON = { message: "volume-2", question: "message-circle-question", approval: "shield-alert" };

function Row({ icon, title, hint, children }) {
  return html`<div class="set-row">
    <div class="set-ic"><${Icon} name=${icon} size=${17} /></div>
    <div class="grow"><div class="set-title">${title}</div>${hint && html`<div class="set-hint">${hint}</div>`}</div>${children}</div>`;
}

export function SettingsPage({guide}) {
  const { state } = useStore();
  const {snapshot:moduleSnapshot}=useModules();
  const account=useAccount();
  const moduleRows=guide?[]:localModules(moduleSnapshot);
  const s = state.settings || {};
  const [theme, setTheme] = useState(document.documentElement.dataset.themeMode || "light");
  const [accent, setAccentS] = useState(prefs.get("accent54", "blue"));
  const pickAccent=(v)=>{if(!guide)saveSetting("accent",v,()=>{setAccentS(v);prefs.set("accent54",v);applyAccent(v)})};
  const chosenMark=marks.some(m=>m[0]===s.icon_variant)?s.icon_variant:"orbit";
  const pickMark=(id,file)=>saveSetting("icon_variant",id,()=>{
    const link=document.querySelector('link[rel~="icon"]');
    if(link)link.href="/ui/"+file;
  });
  useLang();
  const lang=getLangMode();
  const set = saveSetting;
  useEffect(() => {
    const sync = () => setTheme(document.documentElement.dataset.themeMode || "light");
    window.addEventListener("hub-theme-mode", sync);
    return () => window.removeEventListener("hub-theme-mode", sync);
  }, []);
  const applyTheme = chooseTheme;
  const applyLanguage = (v) => set("language", v, () => setLanguage(v));
  const langHint = lang === "auto"
    ? getDetected().source==="country"
        ? (getLang()==="en"?"By country: ":"За країною: ")+LANG_NAME[getLang()]
        : (getLang()==="en"?"By device region: ":"За регіоном пристрою: ")+LANG_NAME[getLang()]
    : t("Мову вибрано вручну");
  return html`<div class="page settings-page"><div class="page-inner" style="max-width:880px">
    <div class="page-head"><div class="grow"><h1 class="page-title">${t("Налаштування")}</h1></div></div>

    <div class="section-title"><${Icon} name="user-round" />${L("Акаунт","Account")}</div>
    <div class="card set-card">
      <${Row} icon="user-round" title=${L("Акаунт офіційного CLI","Official CLI account")}
        hint=${L("Вхід і.plan веде офіційний CodeBuddy CLI. Hub не отримує паролі.","Sign-in and plan are managed by the official CodeBuddy CLI. Hub never receives passwords.")}>
        <span class="acc-inline"><${AccountPanel} collapsed=${false}/></span>
      </${Row}>
      <${Row} icon="image" title=${L("Аватар","Avatar")} hint=${L("Локальне зображення: PNG, JPEG або WebP до 4 МБ. Зберігається у налаштуваннях Hub.","Local image: PNG, JPEG or WebP up to 4 MB. Stored in your Hub settings.")}>
        <button type="button" class="btn sm" onClick=${()=>openAvatarFlow()}><${Icon} name="upload" size=${13}/>${L("Завантажити…","Upload…")}</button>
      </${Row}>
    </div>

    <div class="section-title"><${Icon} name="palette" />${t("Вигляд")}</div>
    <div class="card set-card">
      <${Row} icon="globe" title=${t("Мова інтерфейсу")} hint=${langHint}>
        <div class="seg">${LANGS.map((l) => html`<button class=${cx(lang === l.id && "on")} onClick=${() => applyLanguage(l.id)}>${l.id === "auto" ? t("Авто") : l.name}</button>`)}</div></${Row}>
      ${!guide&&html`<${CountryLanguage}/>`}
      <div class="set-row" data-theme-picker="" style="align-items:flex-start"><div class="set-ic"><${Icon} name="sun" size=${16} /></div>
        <div class="grow"><div class="set-title">${t("Тема програми")}</div><div class="set-hint" style="margin-bottom:10px">${L("Тема «Як у системі» відповідає оформленню Windows.","System follows your Windows appearance.")}</div>
          <div class="theme-opts">${THEMES.map((th) => html`<button class=${cx("theme-opt", theme === th.id && "on")} aria-pressed=${theme === th.id} onClick=${() => applyTheme(th.id)}>
            <span class="theme-prev" style=${{ background: th.bg }}><i style=${{ background: th.side }}></i><b style=${{ background: th.ink }}></b></span>${t(th.name)}</button>`)}</div></div></div>
      <${Row} icon="droplet" title=${t("Акцентний колір")} hint=${accent === "auto" ? t("Авто: щоразу при запуску — випадковий") : t((ACCENTS.find((a) => a.id === accent) || ACCENTS[0]).name)}>
        <div class="swatches" data-guide=${guide?"accent":undefined}>${ACCENTS.map((a) => html`<button class=${cx("swatch", (guide?.accent||accent) === a.id && "on")} style=${{ background: a.color }} data-accent-choice=${a.id} title=${t(a.name)} aria-pressed=${(guide?.accent||accent)===a.id} aria-label=${t(a.name)} onClick=${() => pickAccent(a.id)}></button>`)}
          <button class=${cx("swatch auto", accent === "auto" && "on")} aria-label=${t("Авто")} aria-pressed=${accent==="auto"} disabled=${!!guide} onClick=${() => pickAccent("auto")}>A</button></div></${Row}>
      ${!guide&&html`<${Row} icon="sparkles" title=${L("Значок Hub","Hub icon")} hint=${moduleSnapshot?.installMode==="public"?L("Вікно й трей Hub. Ярлик інсталятора має стандартний значок.","Applies to the Hub window and tray. The installer shortcut uses the default icon."):L("Вікно, трей і ярлик Hub на робочому столі Windows.","Applies to the window, tray and Hub desktop shortcut on Windows.")}>
        <div class="hub-mark-choice" role="group" aria-label=${L("Значок Hub","Hub icon")}>
        ${marks.map(([id,uk,en,file])=>html`<button type="button" data-mark=${id} class="hub-mark" aria-pressed=${chosenMark===id}
               aria-label=${L(uk,en)} title=${L(uk,en)} onClick=${()=>pickMark(id,file)}>
          <img src=${"/ui/"+file} width="36" height="36" alt="" draggable="false"/><span>${L(uk,en)}</span>
        </button>`)}
        </div>
      </${Row}>`}
    </div>

    <div class="section-title"><${Icon} name="bell" />${t("Сповіщення")}</div>
    <div class="card set-card">
      <${Row} icon="bell" title=${t("Сповіщення Windows")} hint=${t("Відповіді агентів, питання, запити дозволу")}><${Switch} on=${!!s.notifications} label=${t("Сповіщення Windows")} onChange=${(v) => set("notifications", v)} /></${Row}>
      ${(state.sounds && state.sounds.length
        ? state.sounds.filter(sd=>sd.id!=="approval").map((sd) => html`<${Row} key=${sd.id} icon=${SOUND_ICON[sd.id] || "volume-2"} title=${t(sd.title)} hint=${t(sd.hint)}><${Switch} on=${sd.enabled !== false} label=${t(sd.title)} onChange=${(v) => set(sd.config, v)} /></${Row}>`)
        : [html`<${Row} key="m" icon="volume-2" title=${t("Звук нових повідомлень")}><${Switch} on=${!!s.sound_message} label=${t("Звук нових повідомлень")} onChange=${(v) => set("sound_message", v)} /></${Row}>`,
])}
    </div>

    <div class="section-title"><${Icon} name="shield-alert" />${getLang()==="en"?"Updates":"Оновлення"}</div>
    <div class="card set-card">
      <${Row} icon="package" title=${"AI Sync Hub " + (state.version || "")}
        hint=${getLang()==="en"?"Review a release locally. No automatic downloads or installation.":"Локальна перевірка випуску. Без автоматичного завантаження чи встановлення."}>
        ${(document.documentElement.dataset.desktopApps || navigator.userAgent.includes("QtWebEngine")) ?
          html`<a class="btn sm" style="text-decoration:none" id="hub-release-review" href="/ui/__review_release__">${getLang()==="en"?"Review release…":"Перевірити випуск…"}</a>` :
          html`<span class="set-hint">${getLang()==="en"?"Open the Windows app":"Відкрийте програму Windows"}</span>`}
      </${Row}>
    </div>
    ${moduleRows.length>0&&html`<div class="section-title"><${Icon} name="blocks"/>${L("Налаштування модулів","Module settings")}</div><div class="card set-card" data-module-settings-slot="">${moduleRows.map(m=>html`<${Row} key=${m.id} icon="blocks" title=${moduleTitle(m,getLang())} hint=${m.description?.[getLang()]||m.description?.uk}><button type="button" class="btn sm" onClick=${()=>nav("/module/"+m.id)}>${L("Відкрити","Open")} <${Icon} name="chevron-right" size=${13}/></button></${Row}>`)}</div>`}
    ${optionalUiEnabled(moduleSnapshot,"rooms")&&html`<div class="section-title"><${Icon} name="wifi" />${t("Підключення")}</div>
    <div class="card set-card">
      <${Row} icon="radio" title=${t("Тунель")} hint=${state.room_tunnel?.url || t("немає адреси")}><button class="btn sm" onClick=${()=>showAccess(false)}><${Icon} name="radio" />${t("Тунель і запрошення")}</button></${Row}>
    </div>`}
  </div></div>`;
}
