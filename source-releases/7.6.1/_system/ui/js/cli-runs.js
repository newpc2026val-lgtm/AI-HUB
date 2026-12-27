// Only sessions and tasks created by this Hub are shown. No discovery of unrelated processes.
import {html,useState,useRef,useEffect,GET,POST,Icon,confirmBox,toast} from "./lib.js";
import {getLang} from "./i18n.js";
const L=(a,b)=>getLang()==="en"?b:a;
const safe=x=>typeof x==="string"&&x.length>0&&x.length<=180;
const short=s=>s.length>25?s.slice(0,12)+"…"+s.slice(-8):s;
export function CliRuns({active}){
 const [data,setData]=useState(null),[err,failed]=useState(false),[stopping,setStopping]=useState(""),[busy,b]=useState(false),ref=useRef({gen:0,alive:false,busy:false});
 const h=ref.current;
 async function load(quiet=false){if(!h.alive||h.busy)return;const g=h.gen;h.busy=true;if(!quiet)b(true);
  try{const v=await GET("/api/wb/cli/runs",{quiet:true,timeout:7000});if(v?.ok!==true||!Array.isArray(v?.runs)||!Array.isArray(v?.sessions))throw Error("unsupported");
   const all={runs:v.runs.filter(x=>safe(x?.id)).slice(0,120),sessions:v.sessions.filter(x=>safe(x?.id)).slice(0,120)};if(h.gen===g&&h.alive){setData(all);failed(false)}return all
  }catch{if(h.gen===g&&h.alive)failed(true);return null}finally{if(h.gen===g){h.busy=false;if(h.alive)b(false)}}}
 useEffect(()=>{h.alive=active;h.gen++;h.busy=false;if(!active)return;load();const t=setInterval(()=>{if(!document.hidden)load(true)},12000);
   return()=>{h.alive=false;h.gen++;h.busy=false;clearInterval(t)};
 },[active]);
 async function interrupt(run){if(stopping||!await confirmBox(L("Зупинити запит?","Stop this request?"),(run.model||"CodeBuddy CLI")+" · "+short(run.id),L("Зупинити","Stop"),true))return;
   setStopping(run.id);try{const r=await POST("/api/wb/cli/interrupt",{id:run.id,confirm:true},{quiet:true,timeout:10000});
    if(r?.ok!==true)throw Error("unconfirmed");toast(L("Запит на зупинку прийнято.","Stop request accepted."),"ok");await load(true)
   }catch{toast(L("CLI не підтвердив зупинку.","The CLI did not confirm the stop request."),"warn")}finally{setStopping("")}}
 return html`<div class="cli-runs" data-cli-runs=""><div class="prefs-subheading"><span>${L("Сеанси Hub","Hub sessions")}</span><button type="button" class="btn sm" disabled=${busy} onClick=${()=>load()}>${L("Оновити","Refresh")}</button></div>
 ${err?html`<p class="set-hint" role="status">${L("Не вдалося прочитати сеанси Hub.","Hub sessions could not be read.")}</p>`:!data?null:html`<div class="card set-card"><div class="set-row"><div class="grow"><div class="set-title">${L("Активні запити","Active requests")}</div><div class="set-hint">${data.runs.length?L("Тільки запити з цього Hub.","Only requests from this Hub."):L("Немає активних запитів.","No active requests.")}</div></div><span class="cli-run-count">${data.runs.length}</span></div>
 ${data.runs.map(run=>html`<div key=${run.id} class="set-row"><div class="grow"><div class="set-title">${String(run.model||"CodeBuddy CLI")}</div><div class="set-hint">${short(run.id)} · ${Math.max(0,Math.round(Number(run.elapsed_s)||0))} ${L("с","s")}</div></div><button type="button" class="btn sm" disabled=${!!stopping} onClick=${()=>interrupt(run)}>${L("Зупинити","Stop")}</button></div>`)}
 ${data.sessions.length>0&&html`<details class="cli-recent-sessions"><summary>${L("Збережені сеанси","Saved sessions")} · ${data.sessions.length}</summary>${data.sessions.map(s=>html`<div key=${s.id} class="set-row"><code>${short(s.id)}</code></div>`)}</details>`}</div>`}</div>`
}
