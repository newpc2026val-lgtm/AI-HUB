// Notifications contain only the native host's verified catalog/release ledger.
import {html,useState,useEffect,Icon,GET,POST,nav,cx} from "./lib.js";
import {getLang,useLang} from "./i18n.js";
const API="/api/hub/notifications";
const L=(uk,en)=>getLang()==="en"?en:uk;
const subscribers=new Set();
let current={ok:true,items:[],unread:0,overflow:0,releaseCheckDue:false},problem=false,started=false,loaded=false,queue=Promise.resolve();
function emit(){for(const cb of subscribers)cb();}
function accept(d){
 if(!d||!Array.isArray(d.items)||d.items.length>128||!Number.isInteger(d.unread)||d.unread<0||!Number.isInteger(d.overflow)||d.overflow<0||
 d.items.some(x=>!x||typeof x.id!=="string"||!["module","release"].includes(x.kind)||typeof x.version!=="string"||typeof x.read!=="boolean"||!Number.isInteger(x.at)))throw Error("invalid notification ledger");
 current=d;loaded=true;problem=d.ok===false;emit();
}
function enqueue(task){const run=queue.then(task,task).catch(()=>{problem=true;emit();});queue=run;return run;}
function refresh(allowRelease=false){return enqueue(async()=>{
 const d=await GET(API,{quiet:true,timeout:9000});accept(d);
 if(allowRelease&&d.ok===true&&d.releaseCheckDue===true){accept(await POST(API+"/release/check",{},{quiet:true,timeout:14000}));}
});}
function markVisibleRead(){
 const ids=current.items.filter(x=>!x.read).map(x=>x.id),overflow=current.overflow;
 if(!ids.length&&!overflow)return;
 return enqueue(async()=>accept(await POST(API+"/read",{ids,overflow},{quiet:true,timeout:9000})));
}
const catalogChanged=()=>refresh(false);
function useLedger(start=false){
 const [,tick]=useState(0);useLang();
 useEffect(()=>{
  const update=()=>tick(x=>x+1);subscribers.add(update);
  if(start){
   window.addEventListener("hub-notifications-changed",catalogChanged);
   if(!started){started=true;refresh(true);}
  }
  return()=>{subscribers.delete(update);if(start)window.removeEventListener("hub-notifications-changed",catalogChanged);};
 },[start]);
 return {view:current,problem};
}
function timestamp(at){
 if(!Number.isFinite(at)||at<=0)return "";
 return new Intl.DateTimeFormat(getLang()==="en"?"en-GB":"uk-UA",{month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"}).format(new Date(at*1000));
}

function NotificationRows({view}){
 const visit=item=>{
   const route=item.kind==="module"&&typeof item.module==="string"&&/^(local\.[a-z0-9][a-z0-9-]{0,62}|hub\.[a-z0-9][a-z0-9-]{0,62}|github\.[a-z0-9][a-z0-9-]{0,62})$/.test(item.module)?"/modules/"+item.module:item.kind==="module"?"/modules":"/settings";
   nav(route);
 };
 return html`<div class="card notification-list">
   ${view.items.map(item=>html`<button key=${item.id} type="button" data-notification-id=${item.id} class=${cx("notification-item",!item.read&&"notification-new")} onClick=${()=>visit(item)}>
    <span class="notification-mark"><${Icon} name=${item.kind==="module"?"package":"download"} size=${19}/></span>
    <span class="notification-copy"><b>${item.kind==="module"?L("Новий модуль або версія","New module or version"):L("Новий випуск Hub","New Hub release")}</b>
      <span>${item.kind==="module"?item.module+" · "+item.version:"AI Sync Hub "+item.version}</span>
      ${item.kind==="release"&&html`<small>${L("Метадані випуску, не перевірка інсталятора.","Release metadata, not installer verification.")}</small>`}
    </span><span class="notification-row-end"><small>${timestamp(item.at)}</small>${!item.read&&html`<i class="notification-unread-dot" aria-label=${L("Непрочитано","Unread")}></i>`}<${Icon} name="chevron-right" size=${15}/></span>
   </button>`)}
   ${view.overflow>0&&html`<div class="notification-overflow">${L("Інші підтверджені сповіщення: ","Additional verified notifications: ")}${view.overflow}</div>`}
  </div>`;
}
let previousRoute="/";
export function NotificationPage(){
 const {view,problem:failed}=useLedger();
 useEffect(()=>{
   // Only entries visible at the time the owner opened this page are acknowledged.
   // A later refresh or a catalog/release event must retain any newly arrived unread items.
   markVisibleRead();refresh(true);
 },[]);
 const back=()=>nav(previousRoute==="/notifications"?"/":previousRoute);
 const count=view.unread;
 return html`<div class="page notifications-page"><div class="page-inner">
   <div class="page-head"><div class="grow"><h1 class="page-title">${L("Сповіщення","Notifications")}</h1><div class="page-sub">${L("Нові модулі та випуски AI Sync Hub.","New modules and AI Sync Hub releases.")}</div></div>
    <div class="notification-page-tools">
     ${count>0&&html`<button type="button" class="btn" data-notification-mark-read="" onClick=${markVisibleRead}><${Icon} name="check" size=${15}/>${L("Прочитати всі","Mark all read")}</button>`}
     <button type="button" class="btn icon-only notification-back" data-notification-back="" title=${L("Назад","Back")} aria-label=${L("Назад","Back")} onClick=${back}><${Icon} name="arrow-left" size=${17}/></button>
    </div>
   </div>
   ${view.items.length||view.overflow?html`<${NotificationRows} view=${view}/>`:html`<div class="card notification-empty" role="status">
     <span class="notification-empty-icon"><${Icon} name=${!loaded&&!failed?"loader-circle":"bell"} class=${!loaded&&!failed?"spin":""} size=${25}/></span>
     <b>${failed?L("Сповіщення недоступні","Notifications unavailable"):!loaded?L("Завантаження сповіщень…","Loading notifications…"):L("Немає сповіщень","No notifications")}</b>
     <small>${failed?L("Не вдалося прочитати журнал. Спробуйте пізніше.","The ledger could not be read. Try again later."):L("Тут з’являться нові модулі й підтверджені випуски Hub.","New modules and verified Hub releases will appear here.")}</small>
    </div>`}
   ${failed&&(view.items.length>0||view.overflow>0)&&html`<p class="notification-note" role="status">${L("Не вдалося прочитати сповіщення. Попередні підтверджені записи збережено.","Could not read notifications. Previous verified records are preserved.")}</p>`}
   ${!failed&&view.releaseError&&html`<p class="notification-note" role="status">${L("Перевірка випусків зараз недоступна.","Release check is temporarily unavailable.")}</p>`}
 </div></div>`;
}
export function NotificationBell({route}){
 const {view}=useLedger(true),active=route==="/notifications";
 const label=L("Сповіщення","Notifications")+(view.unread?L(", непрочитаних: ",", unread: ")+view.unread:"");
 const open=()=>{
   if(active)return;
   previousRoute=typeof route==="string"&&route.startsWith("/")?route:"/";
   nav("/notifications");
 };
 return html`<button type="button" class=${cx("notification-bell",active&&"active")} data-notification-bell="" aria-current=${active?"page":undefined} aria-label=${label} title=${label} onClick=${open}>
  <${Icon} name="bell" size=${17}/>${view.unread>0&&html`<i class="notification-unread-dot" aria-hidden="true"></i>`}
 </button>`;
}
