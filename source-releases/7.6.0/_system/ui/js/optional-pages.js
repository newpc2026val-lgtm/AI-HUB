// Core slot loaders: no optional runtime imported before verified registry activation.
import {html,useState,useLayoutEffect,Loader,Empty} from "./lib.js";
import {getLang} from "./i18n.js";
import {useModules,moduleEnabled} from "./module-registry.js";
import {optionalUiEnabled} from "./picker.js";

function lazyOptional(id,load,name,{quiet=false,room=false}={}){
 let Page=null,pending=null;
 const get=()=>pending||(pending=load().then(x=>{
   if(typeof x[name]!=="function")throw Error("Missing module entrypoint");
   Page=x[name];return Page;
 }).catch(e=>{pending=null;throw e}));
 return function Slot(props){
   const {snapshot}=useModules();
   const allowed=room?optionalUiEnabled(snapshot,"rooms"):moduleEnabled(snapshot,id);
   const [status,setStatus]=useState(Page?"ready":"loading");
   useLayoutEffect(()=>{
     if(!allowed||Page)return;
     let active=true;setStatus("loading");
     get().then(()=>{if(active)setStatus("ready")},()=>{if(active)setStatus("failed")});
     return ()=>{active=false};
   },[allowed,status==="retry"]);
   if(!allowed)return null;
   if(Page)return html`<${Page} ...${props}/>`;
   if(quiet)return null;
   const en=getLang()==="en";
   if(status==="failed")return html`<div class="page" role="alert"><${Empty} icon="package" title=${en?"Module files unavailable":"Файли модуля недоступні"}><button class="btn sm" onClick=${()=>setStatus("retry")}>${en?"Retry":"Спробувати ще раз"}</button></${Empty}></div>`;
   return html`<div class="page" role="status"><${Loader} label=${en?"Opening module…":"Відкриваємо модуль…"}/></div>`;
 };
}
export const ThermalSettings=lazyOptional("hub.temperatures",()=>import("./thermal-settings.js"),"ThermalSettings");
export const DesktopPage=lazyOptional("hub.temperatures",()=>import("./desktop-nav.js"),"DesktopPage");
export const TelegramPage=lazyOptional("hub.telegram",()=>import("./telegram-nav.js"),"TelegramPage");
export const CompassPage=lazyOptional("hub.skyline",()=>import("./compass-nav.js"),"CompassPage");
export const EmberPage=lazyOptional("hub.mistralember",()=>import("./ember-nav.js"),"EmberPage");
export const BenchmarkCard=lazyOptional("hub.model-similarity",()=>import("./benchmark.js"),"BenchmarkCard");
export const ModelHint=lazyOptional("hub.model-similarity",()=>import("./benchmark.js"),"ModelHint",{quiet:true});
export const HomeLinks=lazyOptional("hub.rooms",()=>import("./agent-access.js"),"HomeLinks",{quiet:true,room:true});
export const TunnelCard=lazyOptional("hub.rooms",()=>import("./agent-access.js"),"TunnelCard",{room:true});

function useStyle(enabled,path,before){
 useLayoutEffect(()=>{
   if(!enabled)return;
   const link=document.createElement("link");
   link.rel="stylesheet";link.href=path;link.onerror=()=>link.remove();
   document.head.insertBefore(link,document.querySelector(before)||null);
   return ()=>link.remove();
 },[enabled,path,before]);
}
export function useOptionalStyles(snapshot){
 useStyle(moduleEnabled(snapshot,"hub.temperatures"),"/ui/thermal.css",'link[href^="/ui/desktop-core.css"]');
 useStyle(moduleEnabled(snapshot,"hub.model-similarity"),"/ui/dubias.css",'link[href^="/ui/orbit-core.css"]');
 useStyle(optionalUiEnabled(snapshot,"rooms"),"/ui/rooms.css",'link[href^="/ui/orbit-core.css"]');
}
