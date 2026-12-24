import {html,useState,useRef,useEffect,Icon,cx,nav,confirmBox,toast,GET,POST} from "../lib.js";
import {useLang} from "../i18n.js";
import {useModules,moduleTitle,moduleEnabled,localModules,loadModules,moduleAction,targetPin} from "../module-registry.js";
import {Mark,SkyMark} from "../ember-nav.js";
import {TgMark} from "../telegram-nav.js";

const signs={"hub.temperatures":"activity","hub.telegram":"send","hub.mistralember":"sparkles","hub.skyline":"orbit","hub.model-similarity":"scan-search"};
const homeRoutes={"hub.temperatures":"/desktop/thermal","hub.telegram":"/telegram/overview","hub.mistralember":"/mistralember/home","hub.skyline":"/sky/control","hub.model-similarity":"/models/dubias"};
const labels=(en)=>en?{
 all:"All modules",installed:"Installed",local:"Local",title:"Modules",sub:"Manage the additional features of AI Sync Hub.",
 refresh:"Refresh list",search:"Find a module",noResults:"No modules match",noRegistry:"The module registry is unavailable. Existing features are unchanged.",loading:"Loading modules…",
 active:"Enabled",inactive:"Disabled",available:"Not installed",restart:"Restart needed",restartHint:"Restart Hub to apply changes to native modules. Existing work is not forcibly stopped.",details:"Details",hide:"Hide details",open:"Open",builtin:"Included with Hub",external:"From catalog",localSource:"Local",
 enable:"Enable",disable:"Disable",install:"Install",uninstall:"Remove",update:"Update",rollback:"Previous version",
 version:"Version",permission:"Permissions",none:"None",storage:"Module settings storage",identity:"Identifier",availableVersion:"Available version",
 removed:"Remove this module?",removeNote:"The module will be disabled and removed from your installed list. Your saved settings and the module source are retained.",
 busy:"Loading…",error:"Could not change the module. The current status has been refreshed.",saved:"Module settings saved",changed:"Module updated",
 localHelp:"Add a local module by following the author instructions in the local modules folder. Refresh the list after creating or editing it.",
 localEmpty:"No local modules have been added yet",localSubtitle:"Local modules use a limited declarative interface. They do not execute JavaScript or shell commands.",
 unavailable:"This module is disabled or not installed.",manage:"Manage modules"
}:{
 all:"Усі модулі",installed:"Встановлені",local:"Локальні",title:"Модулі",sub:"Керуйте додатковими функціями AI Sync Hub.",
 refresh:"Оновити список",search:"Знайти модуль",noResults:"Нічого не знайдено",noRegistry:"Реєстр модулів недоступний. Наявні функції залишаються без змін.",loading:"Завантаження модулів…",
 active:"Увімкнено",inactive:"Вимкнено",available:"Не встановлено",restart:"Потрібен перезапуск",restartHint:"Перезапустіть Hub, щоб застосувати зміни нативних модулів. Поточна робота не буде примусово зупинена.",details:"Деталі",hide:"Згорнути деталі",open:"Відкрити",builtin:"У складі Hub",external:"З каталогу",localSource:"Локальний",
 enable:"Увімкнути",disable:"Вимкнути",install:"Встановити",uninstall:"Прибрати",update:"Оновити",rollback:"Попередня версія",
 version:"Версія",permission:"Дозволи",none:"Немає",storage:"Збереження налаштувань модуля",identity:"Ідентифікатор",availableVersion:"Доступна версія",
 removed:"Прибрати цей модуль?",removeNote:"Модуль буде вимкнено й прибрано зі списку встановлених. Ваші налаштування та вихідні файли модуля збережуться.",
 busy:"Завантаження…",error:"Не вдалося змінити модуль. Оновлено його поточний стан.",saved:"Налаштування модуля збережено",changed:"Стан модуля оновлено",
 localHelp:"Створіть модуль за інструкцією автора в папці локальних модулів. Після створення або редагування оновіть список.",
 localEmpty:"Локальних модулів ще немає",localSubtitle:"Локальні модулі мають обмежений декларативний інтерфейс. Вони не виконують JavaScript чи команди оболонки.",
 unavailable:"Цей модуль вимкнено або не встановлено.",manage:"Керувати модулями"
};
const tr=(value,lang)=>String(value?.[lang]??value?.uk??value?.en??"");
const source=(m,L)=>m.source==="builtin"?L.builtin:m.source==="local"?L.localSource:L.external;
const routeFor=m=>homeRoutes[m.id]||(m.routes?.includes("/module/"+m.id)?"/module/"+m.id:null);
function ModuleMark({m}){
 return html`<span class=${cx("modules-mark",m.id==="hub.telegram"&&"mod-tg",m.id==="hub.mistralember"&&"mod-me",m.id==="hub.skyline"&&"mod-sky",m.id==="hub.temperatures"&&"mod-th")}>${m.id==="hub.mistralember"?html`<${Mark}/>`:m.id==="hub.skyline"?html`<${SkyMark}/>`:m.id==="hub.telegram"?html`<${TgMark}/>`:html`<${Icon} name=${signs[m.id]||"blocks"} size=${22}/>`}</span>`;
}
function Status({m,L}){
 const restart=m.runtimeState?.endsWith("pending-restart");
 return html`<span class=${cx("badge",restart?"warn":m.installed&&m.enabled&&"ok")}>${restart?L.restart:!m.installed?L.available:m.enabled?L.active:L.inactive}</span>`;
}
function Action({m,op,L,busy,run,primary}){
 if(!m.actions?.includes(op))return null;
 const needs=["enable","install","update","rollback"].includes(op);
 const pin=needs?targetPin(m,op):{};
 return html`<button type="button" class=${cx("btn sm",primary&&"primary",!primary&&"ghost")} data-module-action=${op} disabled=${busy||pin===null} onClick=${()=>run(m,op,pin)}>${op==="install"&&html`<${Icon} name="arrow-down-to-line" size=${14}/>`}${L[op]}</button>`;
}
export function ModulesPage({selectedId}){
 const lang=useLang(),L=labels(lang==="en");
 const state=useModules(),mods=state.snapshot?.modules||[];
 const [filter,setFilter]=useState("all"),[search,setSearch]=useState(""),[detail,setDetail]=useState(selectedId||""),[doing,setDoing]=useState("");
 const [localError,setLocalError]=useState(false);
 const busy=state.writing||!!doing||state.pending;
 const target=useRef(null);
 useEffect(()=>{if(selectedId){setFilter("all");setSearch("");setDetail(selectedId);}},[selectedId]);
 useEffect(()=>{if(selectedId&&target.current){const f=requestAnimationFrame(()=>target.current?.scrollIntoView({block:"nearest",behavior:"instant"}));return()=>cancelAnimationFrame(f);}},[selectedId,mods.length]);
 const filtered=mods.filter(m=>(filter==="all"||filter==="installed"&&m.installed||filter==="local"&&m.source==="local")&&
   (!search.trim()||[moduleTitle(m,lang),tr(m.description,lang),m.id].some(x=>x.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()))));
 const run=async(m,op,pin)=>{
   if(busy||pin===null)return;
   setDoing(m.id);setLocalError(false);
   try{
     if(op==="uninstall"&&!await confirmBox(L.removed,L.removeNote,L.uninstall,true))return;
     await moduleAction(m.id,op,pin||{});
     toast(L.changed,"ok");
   }catch{setLocalError(true);}
   finally{setDoing("");}
 };
 return html`<div class="page modules-page"><div class="page-inner">
   <div class="page-head"><div class="grow"><h1 class="page-title">${L.title}</h1><div class="page-sub">${L.sub}</div></div>
     <button type="button" class="btn" disabled=${busy} onClick=${()=>{setLocalError(false);loadModules();}}><${Icon} name="refresh-cw" size=${15} class=${state.pending?"spin":""}/>${L.refresh}</button></div>
   <div class="card modules-toolbar">
     <div class="seg" role="group" aria-label=${L.title}>${["all","installed","local"].map(f=>html`<button key=${f} type="button" class=${cx(filter===f&&"on")} data-module-filter=${f} aria-pressed=${filter===f} onClick=${()=>{setFilter(f);setDetail("");}}>${L[f]} <span class="modules-count">${f==="all"?mods.length:f==="installed"?mods.filter(x=>x.installed).length:mods.filter(x=>x.source==="local").length}</span></button>`)}</div>
     <label class="search modules-search"><${Icon} name="search" size=${15}/><input type="search" class="input" aria-label=${L.search} placeholder=${L.search} value=${search} onInput=${e=>setSearch(e.target.value)}/></label>
   </div>
   <${RemoteCatalog} lang=${lang} modules=${mods}/>
   ${state.error&&html`<div class="card pad warn-card" role="alert"><${Icon} name="triangle-alert" size=${17}/><span class="grow">${L.noRegistry}</span><button type="button" class="btn sm" disabled=${busy} onClick=${loadModules}>${L.refresh}</button></div>`}
   ${localError&&html`<div class="card pad warn-card" role="alert"><${Icon} name="triangle-alert" size=${17}/>${L.error}</div>`}
   ${state.snapshot?.restartRequired&&html`<div class="card pad warn-card" role="status"><${Icon} name="refresh-cw" size=${16}/><span>${L.restartHint}</span></div>`}
   ${!state.snapshot&&!state.error?html`<div class="card modules-placeholder" aria-live="polite"><${Icon} name="loader-circle" class="spin" size=${18}/>${L.loading}</div>`:html`
     ${filter==="local"&&html`<div class="card modules-local-tip"><${Icon} name="folder-open" size=${19}/><div><b>${L.local}</b><p>${L.localHelp}</p><p>${L.localSubtitle}</p></div></div>`}
     ${!filtered.length&&state.snapshot&&html`<div class="card empty"><span class="em-icon"><${Icon} name="package" size=${24}/></span>${filter==="local"&&!search?L.localEmpty:L.noResults}</div>`}
     <div class="modules-grid">
       ${filtered.map(m=>{
         const active=detail===m.id, path=routeFor(m), stateOp=!m.installed?"install":m.enabled?"disable":"enable";
         return html`<article key=${m.id} ref=${selectedId===m.id?target:null} class="card modules-card glow" data-module-id=${m.id}>
           <div class="modules-card-head">
             <${ModuleMark} m=${m}/>
             <div class="grow">
              <h2 title=${moduleTitle(m,lang)}>${moduleTitle(m,lang)}</h2>
              <div class="modules-meta"><span>${source(m,L)}</span><span aria-hidden="true">·</span><span class="mono">${m.installedVersion||m.availableVersion||m.version||"—"}</span></div>
             </div>
             <${Status} m=${m} L=${L}/>
           </div>
           <p class="modules-description">${tr(m.description,lang)}</p>
           <div class="modules-card-actions">
             <button type="button" class="btn sm ghost" aria-expanded=${active} onClick=${()=>setDetail(active?"":m.id)}>${active?L.hide:L.details}<${Icon} name=${active?"chevron-up":"chevron-down"} size=${13}/></button>
             <span class="grow"></span>
             ${m.installed&&moduleEnabled(state.snapshot,m.id)&&path&&html`<button type="button" class="btn sm ghost" data-module-action="open" onClick=${()=>nav(path)}>${L.open}<${Icon} name="chevron-right" size=${13}/></button>`}
             <${Action} m=${m} op=${stateOp} L=${L} busy=${busy||state.error} run=${run} primary=${!(m.installed&&m.enabled)}/>
           </div>
           ${active&&html`<div class="modules-detail">
             <dl><dt>${L.identity}</dt><dd class="mono">${m.id}</dd>
             <dt>${L.version}</dt><dd>${m.installedVersion||m.version||"—"}</dd>
             ${m.updateAvailable&&m.availableVersion&&html`<dt>${L.availableVersion}</dt><dd>${m.availableVersion}</dd>`}
             <dt>${L.permission}</dt><dd>${(m.permissions||[]).length?m.permissions.map(x=>x==="module.storage"?L.storage:String(x)).join(", "):L.none}</dd></dl>
             <div class="row wrap">
             <${Action} m=${m} op="update" L=${L} busy=${busy||state.error} run=${run} primary=${true}/>
             <${Action} m=${m} op="rollback" L=${L} busy=${busy||state.error} run=${run}/>
             <${Action} m=${m} op="uninstall" L=${L} busy=${busy||state.error} run=${run}/>
             </div></div>`}
         </article>`;
       })}
     </div>`}
 </div></div>`;
}

export function DisabledModule({id}){
 const lang=useLang(),L=labels(lang==="en");
 const {snapshot}=useModules();
 const m=snapshot?.modules?.find(x=>x.id===id);
 return html`<div class="page modules-page"><div class="page-inner"><div class="card empty">
   <span class="em-icon"><${Icon} name="package" size=${24}/></span>
   ${m&&html`<h2>${moduleTitle(m,lang)}</h2>`}<div>${L.unavailable}</div>
   <button type="button" class="btn" onClick=${()=>nav("/modules"+(m?"/"+m.id:""))}>${L.manage}</button>
 </div></div></div>`;
}

export function LocalModulePage({id}){
 const lang=useLang(),L=labels(lang==="en"),state=useModules();
 const m=localModules(state.snapshot).find(x=>x.id===id);
 const [error,setError]=useState(false),[pending,setPending]=useState("");
 if(!m)return html`<${DisabledModule} id=${id}/>`;
 const set=async(field,value)=>{
  if(state.writing||pending||state.error)return;
  setPending(field.id);setError(false);
  try{await moduleAction(m.id,"setting",{manifestHash:m.manifestHash,field:field.id,value});toast(L.saved,"ok");}
  catch{setError(true);}finally{setPending("");}
 };
 return html`<div class="page modules-page"><div class="page-inner">
   <div class="page-head"><div class="grow"><h1 class="page-title">${moduleTitle(m,lang)}</h1><div class="page-sub">${tr(m.description,lang)}</div></div><button type="button" class="btn" onClick=${()=>nav("/modules/"+m.id)}><${Icon} name="settings" size=${15}/>${L.manage}</button></div>
   ${error&&html`<div class="card pad warn-card" role="alert">${L.error}</div>`}
   <div class="card modules-settings">
    ${m.panel.fields.map(f=>{
      const value=m.settings?.[f.id]??f.default,disabled=state.writing||!!pending||state.error;
      return html`<div class="modules-field" key=${f.id}>
         <div class="grow"><b>${tr(f.label,lang)}</b>${f.kind==="note"&&html`<p>${tr(f.text,lang)}</p>`}</div>
         ${f.kind==="toggle"&&html`<button type="button" class=${cx("switch",value===true&&"on")} role="switch" disabled=${disabled} aria-checked=${value===true} aria-label=${tr(f.label,lang)} onClick=${()=>set(f,!value)}></button>`}
         ${f.kind==="choice"&&html`<select class="input modules-choice" aria-label=${tr(f.label,lang)} disabled=${disabled} value=${value} onChange=${e=>set(f,e.target.value)}>${f.options.map(o=>html`<option key=${o.id} value=${o.id}>${tr(o.label,lang)}</option>`)}</select>`}
      </div>`;
    })}
   </div>
 </div></div>`;
}


// Installed declarative modules may contribute a bounded, opt-in Home card.
// The existing Home layout/controls are untouched when the registry has none.
export function LocalHomeSlots(){
 const lang=useLang(),L=labels(lang==="en"),{snapshot}=useModules();
 const modules=localModules(snapshot).filter(m=>m.home===true);
 if(!modules.length)return null;
 return html`<section class="modules-home-slot" aria-label=${L.title} data-module-home-slot="">
   ${modules.map(m=>html`<div class="card home-card modules-home-card" key=${m.id}>
      <div class="home-card-head"><${Icon} name="blocks" size=${16}/><h2>${moduleTitle(m,lang)}</h2><span class="grow"></span>
      <button type="button" class="btn sm ghost" onClick=${()=>nav("/module/"+m.id)}>${L.open}<${Icon} name="chevron-right" size=${13}/></button></div>
      <div class="modules-home-values">${m.panel.fields.filter(f=>f.kind!=="note").slice(0,2).map(f=>{
         const value=m.settings?.[f.id]??f.default,caption=f.kind==="toggle"?(value===true?L.active:L.inactive):tr(f.options?.find(o=>o.id===value)?.label,lang);
         return html`<div class="modules-home-row" key=${f.id}><span class="grow">${tr(f.label,lang)}</span><span class="badge">${caption}</span></div>`;
      })}</div>
   </div>`)}
 </section>`;
}

// GitHub candidates are downloaded by the native verified catalog controller.
// Renderer never receives credentials and cannot supply arbitrary URLs or paths.
function RemoteCatalog({lang,modules}){
 const en=lang==="en", T=(uk,eng)=>en?eng:uk;
 const endpoint="/api/modules/catalog";
 const [info,setInfo]=useState(null),[expanded,setExpanded]=useState(false),[busy,setBusy]=useState(""),[problem,setProblem]=useState(false);
 const live=useRef(false),poll=useRef(0),seq=useRef(0);
 const read=async()=>{
  const request=++seq.current;
  try{
   const d=await GET(endpoint,{quiet:true,timeout:10000});
   if(!d||!Array.isArray(d.entries)||!Number.isInteger(d.revision))throw Error("bad catalog");
   if(live.current&&seq.current===request)setInfo(d);
   return d;
  }catch{if(live.current&&seq.current===request)setProblem(true);return null;}
 };
 useEffect(()=>{live.current=true;read();return()=>{live.current=false;seq.current++;clearInterval(poll.current);};},[]);
 const status=info?.pending?T("Очікуємо підключення","Awaiting connection"):info?.connection==="native"?T("Доступ додано","Access added"):info?.connection==="public"?T("Публічний каталог","Public catalog"):T("Не підключено","Not connected");
 const run=async(op,row)=>{
  if(busy)return;
  setBusy(op);setProblem(false);
  try{
   if(op==="connect"||op==="disconnect"){
    if(op==="disconnect"&&!await confirmBox(T("Від’єднати GitHub?","Disconnect GitHub?"),T("Збережені перевірені модулі залишаться доступними.","Verified cached modules will remain available."),T("Від’єднати","Disconnect")))return;
    await POST(endpoint+"/"+op,{confirm:true},{quiet:true,timeout:10000});
    // Native modal may remain open while the user enters credentials. Recheck
    // local status for a bounded interval, without calling network refresh.
    clearInterval(poll.current);
    let n=0;
    poll.current=setInterval(async()=>{const d=await read();if(++n>=20||d?.connection===(op==="connect"?"native":"disconnected"))clearInterval(poll.current);},1500);
    await read();
   }else{
    if(!info)return;
    const payload={op,revision:info.revision,...(op==="download"?{id:row.id,version:row.version}:{})};
    const result=await POST(endpoint,payload,{quiet:true,timeout:20000});
    if(!result||!Array.isArray(result.entries))throw Error("bad catalog response");
    if(live.current)setInfo(result);
    if(result.ok===false)setProblem(true);
    if(op==="download"&&result.ok!==false)await loadModules();
   }
  }catch{if(live.current)setProblem(true);await read();}
  finally{if(live.current)setBusy("");}
 };
 const err=info?.error;
 const explanation=err==="github-connection-needed"?T("Підключіть GitHub для доступу до приватного каталогу.","Connect GitHub to access the private catalog."):
   err==="network-unavailable"?T("Мережа недоступна. Уже перевірені модулі залишаються доступними.","Network unavailable. Verified cached modules remain available."):
   err==="package-integrity"?T("Не вдалося перевірити цілісність модуля. Завантаження не встановлено.","Module integrity could not be verified. Nothing was installed."):
   T("Не вдалося оновити каталог. Спробуйте перевірити статус.","Could not update the catalog. Try checking the status.");
 return html`<div class="card modules-remote">
  <div class="modules-remote-head">
   <span class="modules-mark"><${Icon} name="cloud" size=${20}/></span>
   <div class="grow"><b>GitHub</b><div class="modules-meta">${T("Каталог модулів","Module catalog")}</div></div>
   <span class=${cx("badge",info?.connection==="native"&&"ok")} aria-live="polite">${info?status:T("Статус невідомий","Status unknown")}</span>
   <button type="button" class="btn sm ghost" aria-expanded=${expanded} onClick=${()=>setExpanded(x=>!x)}>${expanded?T("Згорнути","Collapse"):T("Каталог","Catalog")} <${Icon} name=${expanded?"chevron-up":"chevron-down"} size=${14}/></button>
  </div>
  ${expanded&&html`<div class="modules-remote-body">
    <p>${T("GitHub-каталог оновлюється лише за вашим запитом. Завантажені модулі спочатку перевіряються, а потім їх можна встановити зі списку.","The GitHub catalog refreshes only on request. Downloaded modules are verified before becoming available to install.")}</p>
    <div class="row wrap">
      ${info?.connection==="disconnected"&&html`<button type="button" class="btn sm" disabled=${!!busy||!!info.pending||info.nativeDialogAvailable===false} onClick=${()=>run("connect")}>${T("Підключити GitHub","Connect GitHub")}</button>`}
      ${info?.connection==="native"&&html`<button type="button" class="btn sm ghost" disabled=${!!busy} onClick=${()=>run("disconnect")}>${T("Від’єднати","Disconnect")}</button>`}
      <button type="button" class="btn sm" disabled=${!!busy||!info} onClick=${()=>run("refresh")}><${Icon} name="refresh-cw" size=${14} class=${busy==="refresh"?"spin":""}/>${T("Перевірити каталог","Check catalog")}</button>
      <button type="button" class="btn sm ghost" disabled=${!!busy} onClick=${()=>{setProblem(false);read();}}>${T("Оновити статус","Check status")}</button>
    </div>
    ${info?.nativeDialogAvailable===false&&info?.connection==="disconnected"&&html`<p>${T("Підключення GitHub доступне у вікні Hub для Windows.","GitHub connection is available in the Hub Windows app.")}</p>`}
    ${problem&&html`<div class="modules-remote-error" role="alert"><${Icon} name="triangle-alert" size=${14}/>${explanation}</div>`}
    ${info?.commit&&html`<p class="modules-remote-rev">${T("Перевірена версія каталогу","Verified catalog revision")}: <code>${String(info.commit).slice(0,12)}</code></p>`}
    ${info?.entries?.length?html`<div class="modules-remote-list">${info.entries.map(row=>html`<div class="modules-remote-row" key=${row.id+":"+row.version}><div class="grow"><b>${moduleTitle(modules.find(m=>m.id===row.id),lang)||row.id}</b><span class="modules-meta">${row.id} · ${row.version}</span></div>
       ${row.cached?html`<span class="badge ok">${T("Перевірено","Verified")}</span>`:html`<button type="button" class="btn sm" disabled=${!!busy} onClick=${()=>run("download",row)}><${Icon} name="arrow-down-to-line" size=${14}/>${T("Завантажити","Download")}</button>`}</div>`)}</div>`:html`<p class="modules-remote-rev">${T("Завантаженого каталогу ще немає.","No downloaded catalog yet.")}</p>`}
  </div>`}
 </div>`;
}
