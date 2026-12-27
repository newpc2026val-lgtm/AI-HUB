import {CustomCliModels} from "../cli-custom-models.js";
import {CliPreferences} from "../cli-preferences.js";
import { CountryLanguage } from "../guide.js";
import { optionalUiEnabled } from "../picker.js";
import {showAccess} from "../room-navigation.js";
import {useModules,localModules,moduleTitle} from "../module-registry.js";
// Налаштування
import { html, useState, useEffect, useStore, Icon, api, GET, saveSetting, cx, toast, Switch, prefs, copy, Select, ACCENTS, THEMES, applyAccent, chooseTheme, nav } from "../lib.js";
import { t, LANGS, LANG_NAME, getLangMode, getLang, getDetected, setLanguage, useLang } from "../i18n.js";
import { ProfileIdentity, openAvatarFlow, useAccount } from "../account.js";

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
  const [category,setCategory]=useState("general"),[search,setSearch]=useState("");
  const [cliSpec,setCliSpec]=useState(null),[specError,setSpecError]=useState(false),[specTry,trySpec]=useState(0);
  useEffect(()=>{let live=true;if(guide)return;
    GET("/api/wb/cli/preferences",{quiet:true,timeout:9000}).then(doc=>{if(live&&doc?.schema===1&&Array.isArray(doc.groups)){setCliSpec(doc);setSpecError(false)}}).catch(()=>{if(live)setSpecError(true)});
    return()=>{live=false};
  },[guide,specTry]);
  const icons={models:"brain-circuit",session:"message-square",tools:"shield-check",memory:"book-open",official:"terminal"};
  const cliGroups=Array.isArray(cliSpec?.groups)?cliSpec.groups.filter(g=>typeof g.id==="string"&&Array.isArray(g.fields)&&g.fields.length):[];
  const titles=g=>g.id==="official"?L("Консоль","Console"):L(g.label_uk||g.id,g.label_en||g.id);
  const cliItems=cliGroups.map(g=>["cli:"+g.id,icons[g.id]||"settings",titles(g),
    [g.label_uk,g.label_en,...g.fields.flatMap(f=>[f.key,f.label_uk,f.label_en])].filter(Boolean).join(" ")]);
  if(cliGroups.length)cliItems.push(["cli:providers","boxes",L("Власні моделі","Custom models"),"провайдери providers API endpoint models"]);
  const sections=[
   ["general","sliders-horizontal",L("Загальні","General"),"language мова interface інтерфейс"],
   ["profile","user-round",L("Профіль","Profile"),"avatar аватар image зображення акаунт account login вхід CodeBuddy CLI"],
   ["appearance","palette",t("Вигляд"),"theme тема колір color accent значок icon"],

   ["notifications","bell",t("Сповіщення"),"звук sound notifications повідомлення"],
   ["updates","refresh-cw",L("Оновлення","Updates"),"версія випуск release version"],
   ...(moduleRows.length||optionalUiEnabled(moduleSnapshot,"rooms")?[["modules","blocks",L("Модулі","Modules"),"plugins модулі тунель підключення"]]:[]),...cliItems];
  const term=search.trim().toLocaleLowerCase();
  const match=k=>{const x=sections.find(v=>v[0]===k);return !!x&&(!term?category===k:(x[2]+" "+x[3]).toLocaleLowerCase().includes(term))};
  return html`<div class="prefs-layout settings-page">
   <aside class="prefs-rail"><label class="prefs-search"><${Icon} name="search" size=${15}/><input type="search" autocomplete="off" value=${search} onInput=${e=>setSearch(e.currentTarget.value)} aria-label=${L("Пошук налаштувань","Search settings")} placeholder=${L("Пошук налаштувань","Search settings")}/></label>
   <h1>${t("Налаштування")}</h1><nav aria-label=${t("Налаштування")}>${sections.filter(x=>!term||match(x[0])).map(([key,icon,title])=>html`<button type="button" key=${key} class="prefs-link" data-category=${key} aria-current=${category===key?"page":null} onClick=${()=>{setSearch("");setCategory(key)}}><${Icon} name=${icon} size=${16}/>${title}</button>`)}
   ${specError&&!cliSpec&&html`<button class="prefs-link" type="button" onClick=${()=>trySpec(v=>v+1)}><${Icon} name="refresh-cw" size=${14}/>${L("Повторити: параметри CLI","Retry CLI settings")}</button>`}</nav></aside>
   <main class="prefs-detail">
    ${term&&!sections.some(x=>match(x[0]))&&html`<p class="prefs-empty">${L("Нічого не знайдено","No matching settings")}</p>`}
    <section class="prefs-group" hidden=${!match("profile")}>
    <div class="section-title">${L("Профіль","Profile")}</div>
    <div class="card set-card">
      <${ProfileIdentity} active=${!term&&category==="profile"}/>
      <${Row} icon="image" title=${L("Аватар","Avatar")} hint=${L("PNG, JPEG або WebP до 4 МБ. Зберігається локально.","PNG, JPEG or WebP, up to 4 MB. Saved locally.")}>
        <button type="button" class="btn sm" onClick=${()=>openAvatarFlow()}><${Icon} name="upload" size=${13}/>${L("Завантажити…","Upload…")}</button>
      </${Row}>
    </div>

    </section><section class="prefs-group" hidden=${!match("general")}><div class="section-title">${L("Загальні","General")}</div>
    <div class="card set-card">
      <${Row} icon="globe" title=${t("Мова інтерфейсу")} hint=${langHint}>
        <div class="seg">${LANGS.map((l) => html`<button class=${cx(lang === l.id && "on")} onClick=${() => applyLanguage(l.id)}>${l.id === "auto" ? t("Авто") : l.name}</button>`)}</div></${Row}>
      ${!guide&&html`<${CountryLanguage}/>`}
    </div></section>
    <section class="prefs-group" hidden=${!match("appearance")}><div class="section-title">${t("Вигляд")}</div><div class="card set-card">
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

    </section><section class="prefs-group" hidden=${!match("notifications")}><div class="section-title"><${Icon} name="bell" />${t("Сповіщення")}</div>
    <div class="card set-card">
      <${Row} icon="bell" title=${t("Сповіщення Windows")} hint=${t("Відповіді агентів, питання, запити дозволу")}><${Switch} on=${!!s.notifications} label=${t("Сповіщення Windows")} onChange=${(v) => set("notifications", v)} /></${Row}>
      ${(state.sounds && state.sounds.length
        ? state.sounds.filter(sd=>sd.id!=="approval").map((sd) => html`<${Row} key=${sd.id} icon=${SOUND_ICON[sd.id] || "volume-2"} title=${t(sd.title)} hint=${t(sd.hint)}><${Switch} on=${sd.enabled !== false} label=${t(sd.title)} onChange=${(v) => set(sd.config, v)} /></${Row}>`)
        : [html`<${Row} key="m" icon="volume-2" title=${t("Звук нових повідомлень")}><${Switch} on=${!!s.sound_message} label=${t("Звук нових повідомлень")} onChange=${(v) => set("sound_message", v)} /></${Row}>`,
])}
    </div>

    </section><section class="prefs-group" hidden=${!match("updates")}><div class="section-title"><${Icon} name="shield-alert" />${getLang()==="en"?"Updates":"Оновлення"}</div>
    <div class="card set-card">
      <${Row} icon="package" title=${"AI Sync Hub " + (state.version || "")}
        hint=${getLang()==="en"?"Review a release locally. No automatic downloads or installation.":"Локальна перевірка випуску. Без автоматичного завантаження чи встановлення."}>
        ${(document.documentElement.dataset.desktopApps || navigator.userAgent.includes("QtWebEngine")) ?
          html`<a class="btn sm" style="text-decoration:none" id="hub-release-review" href="/ui/__review_release__">${getLang()==="en"?"Review release…":"Перевірити випуск…"}</a>` :
          html`<span class="set-hint">${getLang()==="en"?"Open the Windows app":"Відкрийте програму Windows"}</span>`}
      </${Row}>
    </div>
    </section><section class="prefs-group" hidden=${!match("modules")}>
    ${moduleRows.length>0&&html`<div class="section-title"><${Icon} name="blocks"/>${L("Налаштування модулів","Module settings")}</div><div class="card set-card" data-module-settings-slot="">${moduleRows.map(m=>html`<${Row} key=${m.id} icon="blocks" title=${moduleTitle(m,getLang())} hint=${m.description?.[getLang()]||m.description?.uk}><button type="button" class="btn sm" onClick=${()=>nav("/module/"+m.id)}>${L("Відкрити","Open")} <${Icon} name="chevron-right" size=${13}/></button></${Row}>`)}</div>`}
    ${optionalUiEnabled(moduleSnapshot,"rooms")&&html`<div class="section-title"><${Icon} name="wifi" />${t("Підключення")}</div>
    <div class="card set-card">
      <${Row} icon="radio" title=${t("Тунель")} hint=${state.room_tunnel?.url || t("немає адреси")}><button class="btn sm" onClick=${()=>showAccess(false)}><${Icon} name="radio" />${t("Тунель і запрошення")}</button></${Row}>
    </div>`}
    </section>
    ${cliGroups.map(g=>html`<section class="prefs-group" key=${g.id} hidden=${!match("cli:"+g.id)} data-cli-section=${g.id}><div class="section-title">${titles(g)}</div>${g.fields?.some(f=>f.workflow==="task"||f.workflow==="workspace")&&html`<p class="prefs-defaults-caption">${L("Типові значення. Для окремої розмови їх можна змінити в чаті.","Defaults. You can override these for an individual conversation.")}</p>`}
     <${CliPreferences} active=${match("cli:"+g.id)} initial=${cliSpec} groupId=${g.id} query=${term} onSaved=${setCliSpec} cliAvailable=${account.cli?.found===true}/></section>`)}
    ${cliGroups.length>0&&html`<section class="prefs-group" hidden=${!match("cli:providers")}><div class="section-title">${L("Власні моделі","Custom models")}</div><${CustomCliModels} flat=${true} active=${match("cli:providers")}/></section>`}
    </main></div>`;
}
