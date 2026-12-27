import {html,useState,useRef,useEffect,Icon,cx,nav,confirmBox,toast,GET,POST} from "../lib.js";
import {useLang} from "../i18n.js";
import {useModules,moduleTitle,moduleEnabled,localModules,loadModules,moduleAction,targetPin} from "../module-registry.js";
import {Mark,SkyMark,TgMark} from "../sidebar-nav.js";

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
const source=(m,L)=>m.id==="hub.pet"?(L.title==="Modules"?"Verified local package":"Перевірений локальний пакет"):m.source==="builtin"?L.builtin:m.source==="local"?L.localSource:L.external;
const routeFor=m=>homeRoutes[m.id]||(m.routes?.includes("/module/"+m.id)?"/module/"+m.id:null);
function ModuleMark({m}){
 return html`<span class=${cx("modules-mark",m.id==="hub.telegram"&&"mod-tg",m.id==="hub.mistralember"&&"mod-me",m.id==="hub.skyline"&&"mod-sky",m.id==="hub.temperatures"&&"mod-th")}>${m.id==="hub.mistralember"?html`<${Mark}/>`:m.id==="hub.skyline"?html`<${SkyMark}/>`:m.id==="hub.telegram"?html`<${TgMark}/>`:html`<${Icon} name=${signs[m.id]||"blocks"} size=${22}/>`}</span>`;
}
function Status({m,L}){
 const restart=m.runtimeState?.endsWith("pending-restart");
 if(m.id==="hub.pet"&&(m.artifactState==="damaged"||(!m.installed&&m.artifactSourceState==="damaged")))
   return html`<span class="badge warn">${L.title==="Modules"?"Package damaged":"Пакет пошкоджено"}</span>`;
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
 const state=useModules(),catalog=useCatalog(lang),mods=unifiedModules(state.snapshot?.modules||[],catalog.info,lang);
 const [filter,setFilter]=useState("all"),[search,setSearch]=useState(""),[detail,setDetail]=useState(selectedId||""),[doing,setDoing]=useState("");
 const [localError,setLocalError]=useState(false),[folderMenu,setFolderMenu]=useState(false);
 const busy=state.writing||!!doing||state.pending||!!catalog.busy||!!catalog.info?.pending;
 const target=useRef(null),folderRef=useRef(null);
 const T=(uk,en)=>lang==="en"?en:uk;
 useEffect(()=>{if(!folderMenu)return;const close=e=>{if(!folderRef.current?.contains(e.target))setFolderMenu(false);};
   const key=e=>{if(e.key==="Escape"){setFolderMenu(false);folderRef.current?.querySelector("button")?.focus();}};
   document.addEventListener("pointerdown",close);document.addEventListener("keydown",key);
   return()=>{document.removeEventListener("pointerdown",close);document.removeEventListener("keydown",key);};},[folderMenu]);
 useEffect(()=>{if(selectedId){setFilter("all");setSearch("");setDetail(selectedId);}},[selectedId]);
 useEffect(()=>{if(selectedId&&target.current){const f=requestAnimationFrame(()=>target.current?.scrollIntoView({block:"nearest",behavior:"instant"}));return()=>cancelAnimationFrame(f);}},[selectedId,mods.length]);
 const skipped=Array.isArray(state.snapshot?.rejected)?state.snapshot.rejected.filter(id=>typeof id==="string"):[];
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
 const openLocal=async()=>{
   if(busy)return;
   setFolderMenu(false);setDoing("local-folder");setLocalError(false);
   try{await POST("/api/modules/local/open",{confirm:true},{quiet:true,timeout:10000});}
   catch{setLocalError(true);}finally{setDoing("");}
 };
 const refresh=async()=>{
   if(busy)return;
   setLocalError(false);
   const ok=await catalog.run("refresh");
   if(ok)toast(T("Список оновлено","List refreshed"),"ok");
 };
 const download=async(m)=>{
   if(busy||!m.remoteOffer)return;
   setDoing(m.id);
   try{const ok=await catalog.run(m.remoteOffer.kind==="firstParty"?"first-party-download":"download",m.remoteOffer);
     if(ok)toast(T("Пакет перевірено. Тепер можна встановити.","Package verified. Install when ready."),"ok");
   }finally{setDoing("");}
 };
 const choosePet=async()=>{
   if(busy)return;
   setFolderMenu(false);setDoing("pet-source");setLocalError(false);
   try{
     const answer=await POST("/api/modules/pet-source/select",{confirm:true},{timeout:610000});
     if(answer.selected){await loadModules();setFilter("all");setSearch("");setDetail("hub.pet");}
   }catch{setLocalError(true);}finally{setDoing("");}
 };
 return html`<div class="page modules-page"><div class="page-inner">
   <div class="page-head"><div class="grow"><h1 class="page-title">${L.title}</h1><div class="page-sub">${L.sub}</div></div>
     <div class="modules-head-tools">
       <span class=${cx("modules-catalog-status",catalog.offline&&"warn")} role="status" aria-label=${catalog.status} title=${catalog.status} data-catalog-state=${catalog.offline?"offline":catalog.missing?"empty":catalog.busy?"checking":"ready"}><${Icon} name=${catalog.offline?"triangle-alert":"cloud"} size=${15}/></span>
       <button type="button" class="btn" data-module-refresh="" disabled=${busy} onClick=${refresh}><${Icon} name="refresh-cw" size=${15} class=${state.pending||catalog.busy?"spin":""}/>${L.refresh}</button>
       <div class="modules-folder" ref=${folderRef}>
        <button type="button" class="btn modules-folder-button" data-module-folder="" aria-expanded=${folderMenu} aria-label=${T("Папка модулів","Modules folder")} title=${T("Папка модулів","Modules folder")} disabled=${busy} onClick=${()=>setFolderMenu(v=>!v)}><${Icon} name="folder-open" size=${17}/></button>
        ${folderMenu&&html`<div class="card modules-folder-menu">
         <button type="button" class="btn ghost" data-module-open-folder="" onClick=${openLocal}><${Icon} name="folder-open" size=${15}/>${T("Відкрити локальні модулі","Open local modules")}</button>
         ${state.snapshot?.installMode==="public"&&html`<button type="button" class="btn ghost" data-module-pick-folder="" onClick=${choosePet}><${Icon} name="package" size=${15}/>${T("Вибрати пакет…","Select package…")}</button>`}
         ${catalog.info?.private===true&&catalog.info.connection==="disconnected"&&catalog.info.nativeDialogAvailable!==false&&html`<button type="button" class="btn ghost" onClick=${()=>{setFolderMenu(false);catalog.run("connect");}}>${T("Підключити GitHub","Connect GitHub")}</button>`}
         ${catalog.info?.private===true&&catalog.info.connection==="native"&&html`<button type="button" class="btn ghost" onClick=${()=>{setFolderMenu(false);catalog.run("disconnect");}}>${T("Від’єднати GitHub","Disconnect GitHub")}</button>`}
        </div>`}
       </div>
     </div></div>
   <div class="card modules-toolbar">
     <div class="seg" role="group" aria-label=${L.title}>${["all","installed","local"].map(f=>html`<button key=${f} type="button" class=${cx(filter===f&&"on")} data-module-filter=${f} aria-pressed=${filter===f} onClick=${()=>{setFilter(f);setDetail("");}}>${L[f]} <span class="modules-count">${f==="all"?mods.length:f==="installed"?mods.filter(x=>x.installed).length:mods.filter(x=>x.source==="local").length}</span></button>`)}</div>
     <label class="search modules-search"><${Icon} name="search" size=${15}/><input type="search" class="input" aria-label=${L.search} placeholder=${L.search} value=${search} onInput=${e=>setSearch(e.target.value)}/></label>
   </div>
   ${state.error&&html`<div class="card pad warn-card" role="alert"><${Icon} name="triangle-alert" size=${17}/><span class="grow">${L.noRegistry}</span><button type="button" class="btn sm" disabled=${busy} onClick=${loadModules}>${L.refresh}</button></div>`}
   ${state.snapshot?.unavailableSources?.includes("local")&&html`<div class="card pad warn-card" role="status" data-module-source-unavailable="local"><${Icon} name="folder-open" size=${17}/><span>${lang==="en"?"The local modules folder is unavailable. Installed modules are still available.":"Папка локальних модулів недоступна. Встановлені модулі залишаються доступними."}</span></div>`}
   ${skipped.length>0&&html`<div class="card pad warn-card" data-module-rejected=""><${Icon} name="triangle-alert" size=${17}/><details class="grow">
     <summary>${lang==="en"?"Module sources skipped":"Пропущені джерела модулів"} (${skipped.length})</summary>
     <p>${lang==="en"?"The sources below could not be verified. Check their manifests or versions, then refresh the list.":"Ці джерела не пройшли перевірку. Перегляньте їхні маніфести або версії та оновіть список."}</p>
     <ul>${skipped.map(id=>html`<li key=${id}><code>${id}</code></li>`)}</ul></details></div>`}
   ${localError&&html`<div class="card pad warn-card" role="alert"><${Icon} name="triangle-alert" size=${17}/>${L.error}</div>`}
   ${state.snapshot?.restartRequired&&html`<div class="card pad warn-card" role="status"><${Icon} name="refresh-cw" size=${16}/><span>${L.restartHint}</span></div>`}
   ${!state.snapshot&&!state.error&&!mods.length?html`<div class="card modules-placeholder" aria-live="polite"><${Icon} name="loader-circle" class="spin" size=${18}/>${L.loading}</div>`:html`

     ${!filtered.length&&state.snapshot&&html`<div class="card empty"><span class="em-icon"><${Icon} name="package" size=${24}/></span>${filter==="local"&&!search?L.localEmpty:!search&&filter==="all"?(catalog.offline?T("Каталог недоступний. Оновіть список пізніше.","Catalog unavailable. Refresh later."):catalog.busy?T("Перевіряємо каталог…","Checking catalog…"):T("Доступних модулів поки немає","No modules available yet")):L.noResults}</div>`}
     <div class="modules-grid">
       ${filtered.map(m=>{
         const active=detail===m.id, path=routeFor(m), stateOp=!m.installed?"install":m.enabled?"disable":"enable";
         return html`<article key=${m.id} ref=${selectedId===m.id?target:null} class="card modules-card glow" data-module-id=${m.id}>
           <div class="modules-card-head">
             <${ModuleMark} m=${m}/>
             <div class="grow">
              <h2 title=${moduleTitle(m,lang)}>${moduleTitle(m,lang)}</h2>
              <div class="modules-meta"><span>${m.remoteOnly?L.external:source(m,L)}</span><span aria-hidden="true">·</span><span class="mono">${m.installedVersion||m.availableVersion||m.version||"—"}</span></div>
             </div>
             <${Status} m=${m} L=${L}/>
           </div>
           <p class="modules-description">${tr(m.description,lang)|| (m.remoteOnly?T("Пакет із перевіреного каталогу. Завантажте, щоб переглянути опис і дозволи.","Verified catalog package. Download to view its description and permissions."):"")}</p>
           <div class="modules-card-actions">
             <button type="button" class="btn sm ghost" aria-expanded=${active} onClick=${()=>setDetail(active?"":m.id)}>${active?L.hide:L.details}<${Icon} name=${active?"chevron-up":"chevron-down"} size=${13}/></button>
             <span class="grow"></span>
             ${m.installed&&moduleEnabled(state.snapshot,m.id)&&path&&html`<button type="button" class="btn sm ghost" data-module-action="open" onClick=${()=>nav(path)}>${L.open}<${Icon} name="chevron-right" size=${13}/></button>`}
             ${m.remoteDownload&&html`<button type="button" class=${cx("btn sm",!m.installed&&!m.actions?.includes("install")&&"primary")} data-module-action="download" disabled=${busy} onClick=${()=>download(m)}><${Icon} name="arrow-down-to-line" size=${14}/>${T("Завантажити","Download")}</button>`}
             <${Action} m=${m} op=${stateOp} L=${L} busy=${busy||state.error} run=${run} primary=${!(m.installed&&m.enabled)}/>
           </div>
           ${active&&html`<div class="modules-detail">
             <dl><dt>${L.identity}</dt><dd class="mono">${m.id}</dd>
             <dt>${L.version}</dt><dd>${m.installedVersion||m.version||"—"}</dd>
             ${m.updateAvailable&&m.availableVersion&&m.availableVersion!==m.remoteOffer?.version&&html`<dt>${L.availableVersion}</dt><dd>${m.availableVersion}</dd>`}
             ${m.remoteOffer&&html`<dt>${L.availableVersion}</dt><dd>${m.remoteOffer.version}</dd>`}
             <dt>${L.permission}</dt><dd>${m.remoteOnly?T("Після завантаження","After download"):(m.permissions||[]).length?m.permissions.map(x=>x==="module.storage"?L.storage:String(x)).join(", "):L.none}</dd></dl>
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

function RegistryNotice({state,L}){
 if(state.error)return html`<div class="card pad warn-card" role="alert"><${Icon} name="triangle-alert" size=${17}/><span class="grow">${L.noRegistry}</span><button type="button" class="btn sm" disabled=${state.pending||state.writing} onClick=${loadModules}>${L.refresh}</button></div>`;
 return html`<div class="card modules-placeholder" role="status"><${Icon} name="loader-circle" class="spin" size=${18}/>${L.loading}</div>`;
}
export function LocalModulePage({id}){
 const lang=useLang(),L=labels(lang==="en"),state=useModules();
 const m=localModules(state.snapshot).find(x=>x.id===id);
 const [error,setError]=useState(false),[pending,setPending]=useState("");
 if(!m&&(!state.snapshot||state.error))return html`<div class="page modules-page"><div class="page-inner"><${RegistryNotice} state=${state} L=${L}/></div></div>`;
 if(!m)return html`<${DisabledModule} id=${id}/>`;
 const set=async(field,value)=>{
  if(state.writing||pending||state.error)return;
  setPending(field.id);setError(false);
  try{await moduleAction(m.id,"setting",{manifestHash:m.manifestHash,field:field.id,value});toast(L.saved,"ok");}
  catch{setError(true);}finally{setPending("");}
 };
 return html`<div class="page modules-page"><div class="page-inner">
   <div class="page-head"><div class="grow"><h1 class="page-title">${moduleTitle(m,lang)}</h1><div class="page-sub">${tr(m.description,lang)}</div></div><button type="button" class="btn" onClick=${()=>nav("/modules/"+m.id)}><${Icon} name="settings" size=${15}/>${L.manage}</button></div>
   ${state.error&&html`<${RegistryNotice} state=${state} L=${L}/>`}
   ${!state.error&&error&&html`<div class="card pad warn-card" role="alert">${L.error}</div>`}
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


/** Native verified metadata only. Remote offers do not affect registry activation. */
function compareVersions(a,b){
 const left=String(a||"").split(".").map(Number),right=String(b||"").split(".").map(Number);
 for(let i=0;i<3;i++){const delta=(left[i]||0)-(right[i]||0);if(delta)return delta;}
 return 0;
}
export function unifiedModules(registry,info,lang){
 const map=new Map((registry||[]).map(m=>[m.id,{module:m,offer:null}]));
 const offers=[];
 if(/^[a-f0-9]{40}$/.test(info?.commit||""))for(const row of info.entries||[]){
   if(/^local\.[a-z][a-z0-9-]{0,39}$/.test(row?.id||"")&&/^(0|[1-9][0-9]{0,5})(\.(0|[1-9][0-9]{0,5})){2}$/.test(row.version||"")&&/^[a-f0-9]{64}$/.test(row.sha256||"")&&Number.isInteger(row.size)&&row.size>0&&typeof row.cached==="boolean")
     offers.push({...row,kind:"catalog"});
 }
 if(info?.firstParty?.status==="verified")for(const row of info.firstParty.offers||[]){
   if(row?.id==="hub.pet"&&row.version==="1.0.0"&&/^[a-f0-9]{40}$/.test(row.commit||"")&&/^[a-f0-9]{64}$/.test(row.manifestHash||"")&&Number.isInteger(row.size)&&row.size>0)
     offers.push({...row,kind:"firstParty"});
 }
 for(const offer of offers){
   const entry=map.get(offer.id)||{module:null,offer:null};
   if(!entry.offer||compareVersions(offer.version,entry.offer.version)>0)entry.offer=offer;
   map.set(offer.id,entry);
 }
 return [...map.values()].map(({module,offer})=>{
   // Exact native registry rows alone may carry actions, routes, installed and enabled flags.
   const title=typeof offer?.title==="string"?offer.title:tr(offer?.title,lang);
   const description=typeof offer?.description==="string"?offer.description:tr(offer?.description,lang);
   const m=module||{id:offer.id,title:{[lang]:title||offer.id},description:{[lang]:description||""},source:"github",version:offer.version,installed:false,enabled:false,actions:[]};
   // Cached normal packages become actionable only through the native registry; a selected
   // first-party package similarly needs a native registry row, not a fabricated Install.
   const download=offer&&(offer.kind==="firstParty"?!module||(!module.installed&&!module.actions?.includes("install"))||module.artifactState==="damaged"||(!module.installed&&module.artifactSourceState==="damaged"):
      !offer.cached&&(!module?.installedVersion||compareVersions(offer.version,module.installedVersion)>0));
   return {...m,remoteOffer:offer,remoteOnly:!module,remoteDownload:!!download};
 });
}
function useCatalog(lang){
 const T=(uk,en)=>lang==="en"?en:uk, endpoint="/api/modules/catalog";
 const [info,setInfo]=useState(null),[busy,setBusy]=useState(""),[problem,setProblem]=useState(false);
 const live=useRef(false),poll=useRef(0),seq=useRef(0),inflight=useRef(false),latest=useRef(null),lastPending=useRef(false);
 const stopPoll=()=>{clearTimeout(poll.current);poll.current=0;};
 const accept=d=>{if(!d||!Array.isArray(d.entries)||!Number.isInteger(d.revision))throw Error("bad catalog");
   if(live.current){latest.current=d;lastPending.current=!!d.pending;setInfo(d);setProblem(d.ok===false);}return d;};
 const read=async()=>{
   const request=++seq.current;
   try{const d=await GET(endpoint,{quiet:true,timeout:10000});
     if(live.current&&seq.current===request)return accept(d);
   }catch{if(live.current&&seq.current===request)setProblem(true);}
   return null;
 };
 const monitor=()=>{stopPoll();if(!live.current||!lastPending.current)return;
   poll.current=setTimeout(async()=>{poll.current=0;const d=await read();if(d?.pending&&live.current)monitor();},1500);};
 const run=async(op,row,initial=null)=>{
   if(inflight.current)return false;
   inflight.current=true;setBusy(op);setProblem(false);seq.current++;stopPoll();
   try{
     if(op==="connect"||op==="disconnect"){
       if(op==="disconnect"&&!await confirmBox(T("Від’єднати GitHub?","Disconnect GitHub?"),T("Перевірені копії збережуться.","Verified copies are retained."),T("Від’єднати","Disconnect")))return false;
       await POST(endpoint+"/"+op,{confirm:true},{quiet:true,timeout:10000});
       if(!live.current)return false;
       const d=await read();if(d?.pending&&live.current)monitor();
       return !!d;
     }
     let current=initial||latest.current||await read();
     if(!current)throw Error("catalog status unavailable");
     if(op==="first-party-download"){
       const result=await POST(endpoint+"/first-party/download",{confirm:true,id:row.id,version:row.version,commit:row.commit,manifestHash:row.manifestHash},{quiet:true,timeout:60000});
       if(result?.ok===false||result?.error)throw Error("download rejected");
       if(live.current)await read();
     }else{
       const payload={op,revision:current.revision,...(op==="download"?{id:row.id,version:row.version}:{})};
       const result=await POST(endpoint,payload,{quiet:true,timeout:op==="download"?20000:45000});
       if(live.current){seq.current++;accept({...current,...result});}
       if(result?.ok===false)throw Error("catalog action rejected");
       if(result?.ok===true&&(op==="refresh"||op==="auto-refresh"))window.dispatchEvent(new Event("hub-notifications-changed"));
     }
     // Refresh always includes registry; Download never performs Install.
     await loadModules();
     return true;
   }catch{
     if(live.current){await read();setProblem(true);if(lastPending.current)monitor();}
     if(op!=="auto-refresh")await loadModules();
     return false;
   }finally{inflight.current=false;if(live.current)setBusy("");}
 };
 useEffect(()=>{live.current=true;read().then(d=>{
   if(!live.current||!d)return;
   if(d.private===false&&d.connection==="public"&&(d.autoEligible===true||d.firstParty?.autoEligible===true))run("auto-refresh",null,d);
   else if(d.pending)monitor();
 });return()=>{live.current=false;seq.current++;stopPoll();};},[]);
 const missing=!info?.commit&&info?.firstParty?.status!=="verified"&&(info?.error==="catalog-index-missing"||info?.firstParty?.status==="absent");
 const offline=(!missing&&(problem||info?.ok===false))||["unavailable","damaged","rate-limited"].includes(info?.firstParty?.status);
 const status=busy==="auto-refresh"||busy==="refresh"?T("Перевірка каталогу","Checking catalog"):
   info?.pending?T("Очікуємо підключення","Awaiting connection"):
   missing&&!offline?T("Каталог ще порожній","Catalog not published"):
   offline?T("Каталог недоступний","Catalog unavailable"):
   info?.connection==="disconnected"?T("Каталог не підключено","Catalog not connected"):
   info?.commit||info?.firstParty?.status==="verified"?T("Каталог перевірено","Catalog verified"):T("Каталог ще не перевірено","Catalog not checked");
 return {info,busy,run,status,offline,missing};
}
