import { html, useState, useEffect, useRef, Icon, POST, GET, openModal, closeModal, toast } from "./lib.js";
import { getLang } from "./i18n.js";
const L=(uk,en)=>getLang()==="en"?en:uk;
let asking=false,selectionRunning=false,lastSelection=0;
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const announce=()=>window.dispatchEvent(new Event("hub-wb-auth-changed"));
const stateMessage=state=>state==="waiting" ? L("Завершіть вхід у відкритій офіційній сторінці. Hub чекає підтвердження CLI.","Complete sign-in on the official page. Hub is waiting for CLI confirmation.") :
  state==="checking"?L("Перевіряємо наявний вхід в офіційному CLI…","Checking existing official CLI sign-in…") :
  state==="needs_login"?L("CLI потребує входу. Відкрийте офіційний CLI та введіть /login.","The CLI requires sign-in. Open the official CLI and type /login.") :
  state==="unavailable"?L("Модуль перевірки або повний CLI відсутній. Можна відкрити офіційний CLI вручну.","The sign-in module or full CLI is unavailable. Open the official CLI manually.") :
  state==="unknown"?L("Не вдалося перевірити стан входу. Це не означає, що ви вийшли з акаунта.","Sign-in status could not be verified. This does not mean you are signed out.") :
  state==="cancelled"?L("Перевірку скасовано.","Sign-in check cancelled.") :
  state==="console"?L("У вікні офіційного CLI введіть /login. Потім перевірте стан тут.","Type /login in the official CLI. Then check status here.") :
  L("Вхід контролює офіційний CLI. Дані входу не переходять у Hub.","The official CLI manages sign-in. Hub does not receive sign-in credentials.");
function LoginDialog({onDone,initial="idle"}) {
  const [phase,setPhase]=useState(initial),[busy,setBusy]=useState(false),[error,setError]=useState("");
  const active=useRef(initial==="waiting"||initial==="checking");
  const done=st=>{active.current=false;announce();closeModal();onDone?.(st);};
  useEffect(()=>{
    if(phase!=="waiting"&&phase!=="checking")return;
    let live=true;let timer;
    const tick=async()=>{
      try{
        const st=await GET("/api/wb/cli/status",{quiet:true,timeout:5000});
        if(!live)return;
        const state=st.login?.state;
        if(state==="verified"&&st.logged_in===true){done(st);return;}
        if(state&&state!=="waiting"&&state!=="checking"){active.current=false;setPhase(state);announce();return;}
        if(state==="waiting")setPhase("waiting");
      }catch{}
      if(live)timer=setTimeout(tick,1100);
    };
    timer=setTimeout(tick,500);
    return()=>{live=false;clearTimeout(timer);};
  },[phase]);
  useEffect(()=>()=>{if(active.current){active.current=false;POST("/api/wb/cli/login/cancel",{}, {quiet:true}).catch(()=>{});}},[]);
  const start=async()=>{
    setBusy(true);setError("");
    try{
      const s=await POST("/api/wb/cli/select",{});
      active.current=!!s.running;setPhase(s.state||"unknown");
      if(s.state==="verified")done(s);
    }catch(e){setError(e?.message||L("Перевірка недоступна.","Sign-in unavailable."));}
    finally{setBusy(false);}
  };
  const manual=async()=>{setBusy(true);setError("");try{await POST("/api/wb/cli/login",{});setPhase("console");}catch(e){setError(e?.message||L("CLI недоступний.","CLI unavailable."));}finally{setBusy(false);}};
  const check=async()=>{setBusy(true);setError("");try{const st=await POST("/api/wb/cli/check",{}, {timeout:30000});if(st.logged_in===true){done(st);}else setPhase(st.logged_in===false?"needs_login":"unknown");}catch{setPhase("unknown");}finally{setBusy(false);announce();}};
  const running=phase==="checking"||phase==="waiting";
  return html`<div class="card pad" style="max-width:460px;width:92vw" role="dialog" aria-label=${L("Вхід у CodeBuddy CLI","CodeBuddy CLI sign-in")}>
    <div class="row" style="gap:10px;align-items:center;margin-bottom:12px"><img src="/ui/assets/workbuddy.png" width="32" height="32" alt=""/><b>${L("Вхід у CodeBuddy CLI","CodeBuddy CLI sign-in")}</b></div>
    <p class="muted" role="status">${stateMessage(phase)}</p>
    ${error?html`<p class="warn-card" role="alert">${error}</p>`:null}
    <div class="row" style="justify-content:flex-end;gap:6px;flex-wrap:wrap">
      <button class="btn sm ghost" onClick=${closeModal}>${running?L("Скасувати","Cancel"):L("Закрити","Close")}</button>
      <button class="btn sm" disabled=${busy||running} onClick=${check}>${L("Перевірити вхід","Check sign-in")}</button>
      <button class="btn sm" disabled=${busy||running} onClick=${manual}>${L("Відкрити офіційний CLI","Open official CLI")}</button>
      <button class="btn sm accent" disabled=${busy||running} onClick=${start}>${L("Увійти через браузер","Sign in via browser")}</button>
    </div></div>`;
}
export function wbLoginFlow(onDone,initial="idle") {
  if(asking)return;
  asking=true;
  openModal(()=>html`<${LoginDialog} initial=${initial} onDone=${st=>{asking=false;onDone?.(st);}}/>`,()=>{asking=false;});
}
// This entrypoint is invoked only on actual provider/model picker clicks, never by useEffect.
export async function wbSelectLogin() {
  if(asking||selectionRunning||Date.now()-lastSelection<15000)return;
  selectionRunning=true;
  try{
    const start=await POST("/api/wb/cli/select",{}, {quiet:true,timeout:12000});
    let state=start.state;
    const until=Date.now()+32000;
    while(state==="checking"&&Date.now()<until) {
      await wait(450);
      const st=await GET("/api/wb/cli/status",{quiet:true,timeout:5000});
      state=st.login?.state||"unknown";
      if(state==="verified"&&st.logged_in===true){announce();return;}
    }
    announce();
    if(state==="verified"||state==="cancelled")return;
    if(state==="waiting"||state==="checking"||state==="needs_login")wbLoginFlow(undefined,state);
    else toast(stateMessage(state),"warn",6000);
  }catch{toast(stateMessage("unknown"),"warn",5000);}
  finally{selectionRunning=false;lastSelection=Date.now();}
}
