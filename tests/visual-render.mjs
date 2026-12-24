/* Real local Core/Edge visual verification; no desktop capture, provider or personal browser.
 * Run on Windows from Core:
 *   node tests/visual-render.mjs all dark
 *   node tests/visual-render.mjs [home|field|appearance|modules|models|remote|updates|thermal|draft|real-catalog] [dark|light]
 * The local pilot receives an ephemeral key over stdin. A new private headless Edge is controlled over
 * anonymous CDP pipes; all requests outside that pilot's exact origin are blocked. Real-catalog mode
 * launches the signed local OpenCode inspector only, with no model generation or real account.
 * Screenshots of the app viewport are saved to ignored tests/session-visual-output; temporary profiles
 * and registry data live in unique tests/session-visual-<random> directories and are removed in finally.
 */
import fs from "node:fs/promises";import path from "node:path";import crypto from "node:crypto";
import {fileURLToPath} from "node:url";import {spawn} from "node:child_process";import {once} from "node:events";import assert from "node:assert/strict";
const ROOT=path.resolve(path.dirname(fileURLToPath(import.meta.url)),".."), tests=path.join(ROOT,"tests"),out=path.join(tests,"session-visual-output");
const mode=process.argv[2]??"all",theme=process.argv[3]??"dark",uid="visual-"+crypto.randomBytes(6).toString("hex"),sandbox=path.join(tests,"session-"+uid);
assert(["all","home","appearance","modules","models","thermal","telegram","local","remote","draft","sidebar","picker","contrast","updates","real-catalog","field"].includes(mode)&&["dark","light"].includes(theme));await fs.mkdir(sandbox);await fs.mkdir(out,{recursive:true});
if(mode==="local"){const dir=path.join(sandbox,"modules","local","local.focus-panel");await fs.mkdir(dir,{recursive:true});await fs.copyFile(path.join(ROOT,"docs","examples","local-focus-panel.json"),path.join(dir,"module.json"))}
const key=crypto.randomBytes(32).toString("hex"),sleep=ms=>new Promise(r=>setTimeout(r,ms));
let host,browser;
const success=[];
async function until(fn,ms=6000){const end=Date.now()+ms;let v;while(Date.now()<end){v=await fn();if(v)return v;await sleep(40)}throw Error("Timed out waiting for page state");}
try{
 host=spawn(path.join(ROOT,"bin","python.exe"),["-I","-S","-B",path.join(ROOT,"pilot.py"),"--test",uid,"--test-stdin"],{cwd:ROOT,windowsHide:true,stdio:["pipe","pipe","pipe"]});
 host.stdin.write(key+"\n");let banner="",hostErrors="";host.stdout.on("data",x=>banner+=x);host.stderr.on("data",x=>hostErrors+=x);
 await until(()=>{if(host.exitCode!==null)throw Error("Synthetic host failed before startup");return /^http:\/\/127\.0\.0\.1:\d+\/\s/.test(banner)});
 const base=new URL(banner.trim().split(/\s+/)[0]);assert.equal(base.hostname,"127.0.0.1");
 const edge=path.join(process.env["ProgramFiles(x86)"]||"C:\\Program Files (x86)","Microsoft","Edge","Application","msedge.exe");
 browser=spawn(edge,["--headless=new","--remote-debugging-pipe","--no-first-run","--no-default-browser-check","--disable-extensions","--disable-background-networking","--disable-component-update","--disable-sync","--disable-default-apps","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1","--user-data-dir="+path.join(sandbox,"browser"),"about:blank"],{windowsHide:true,stdio:["ignore","ignore","ignore","pipe","pipe"]});
 const pipe=browser.stdio[3],pending=new Map();let counter=0,buf="",sid,errors=[];
 const send=(method,params={},sessionId)=>new Promise((resolve,reject)=>{const id=++counter;const alarm=setTimeout(()=>{pending.delete(id);reject(Error("CDP timeout: "+method))},7000);pending.set(id,{accept:o=>{clearTimeout(alarm);o.error?reject(Error(method+": "+o.error.message)):resolve(o.result)}});pipe.write(JSON.stringify({id,method,params,...(sessionId?{sessionId}:{})})+"\0")});
 browser.stdio[4].on("data",c=>{buf+=c.toString();for(let sep;(sep=buf.indexOf("\0"))>=0;){const raw=buf.slice(0,sep);buf=buf.slice(sep+1);if(!raw)continue;const m=JSON.parse(raw);
  if(pending.has(m.id)){pending.get(m.id).accept(m);pending.delete(m.id)}
  if(m.method==="Runtime.exceptionThrown")errors.push(m.params.exceptionDetails.exception?.description||m.params.exceptionDetails.text);
  if(m.method==="Fetch.requestPaused"){
   const {requestId,request}=m.params;let allowed=false;try{allowed=new URL(request.url).origin===base.origin}catch{}
   if(allowed){const headers=Object.entries(request.headers).filter(([k])=>k.toLowerCase()!=="x-hub-launch").map(([name,value])=>({name,value:String(value)}));headers.push({name:"X-Hub-Launch",value:key});send("Fetch.continueRequest",{requestId,headers},sid).catch(()=>{})}
   else send("Fetch.failRequest",{requestId,errorReason:"BlockedByClient"},sid).catch(()=>{});
  }
 }});
 const {targetId}=await send("Target.createTarget",{url:"about:blank"});sid=(await send("Target.attachToTarget",{targetId,flatten:true})).sessionId;
 const c=(name,params={})=>send(name,params,sid);
 const evalJS=async expr=>{const a=await c("Runtime.evaluate",{expression:expr,returnByValue:true,awaitPromise:true});if(a.exceptionDetails)throw Error("Page evaluation failed: "+a.exceptionDetails.text);return a.result.value};
 const waitJS=expr=>until(()=>evalJS(expr));
 const check=(name,yes)=>{assert(yes,name);success.push(name)};
 await Promise.all([c("Runtime.enable"),c("Page.enable"),c("Fetch.enable",{patterns:[{urlPattern:"*",requestStage:"Request"}]})]);
 async function size(w,h){await c("Emulation.setDeviceMetricsOverride",{width:w,height:h,deviceScaleFactor:1,mobile:false});await sleep(100)}
 const snap=async(name)=>{await evalJS("document.fonts.ready.then(()=>true)");await sleep(1170);const {data}=await c("Page.captureScreenshot",{format:"png",fromSurface:true,captureBeyondViewport:false});const f=path.join(out,name+".png");await fs.writeFile(f,Buffer.from(data,"base64"));console.log("PAGE "+f)};
 await size(1360,850);await c("Page.navigate",{url:base.href});
 await waitJS("!!document.querySelector('.hub-prompt-input') && !!document.querySelector('.nav-item.active')");
 await evalJS("document.documentElement.dataset.theme="+JSON.stringify(theme));
 check("Home opens first",await evalJS("document.querySelector('main h1').textContent.includes('почнемо')"));
 check("Dotted field is singular",await evalJS("document.querySelectorAll('#hub-field').length===1"));
 check("Dark/light accepted",await evalJS("document.documentElement.dataset.theme")==theme);
 check("No horizontal overflow on desktop",await evalJS("document.documentElement.scrollWidth<=innerWidth && document.querySelector('main').scrollWidth<=document.querySelector('main').clientWidth+1"));
 await snap("home-"+theme);
 if(mode==="sidebar"||mode==="picker"){
  await waitJS("!!document.querySelector('#side-workspace .side-empty')");
  check("Sidebar starts with genuine empty workspace",await evalJS("document.querySelector('.side-empty').textContent==='Ще немає чатів'"));
  await evalJS("document.querySelector('.hub-prompt-strip >button').click();true");await waitJS("location.hash==='#chat' && document.querySelector('dialog').open");
  const noAuto=await evalJS("(async()=>{const d=await(await fetch('/engine',{method:'POST',headers:{'Content-Type':'application/json','X-Hub':'pilot'},body:JSON.stringify({op:'overview'})})).json();return !d.connected && d.sessions.length===0})()");
  check("Workspace shortcut only opens settings; it does not start the engine",noAuto);
  await evalJS("document.querySelector('dialog').close();location.hash='home';true");await waitJS("!!document.querySelector('.hub-prompt-input')");
  check("Home composer has no browser resize grip",await evalJS("getComputedStyle(document.querySelector('.hub-prompt-input')).resize==='none'"));
  await evalJS("document.querySelector('.home-options summary').click();true");check("Options opens a small real menu",await evalJS("document.querySelector('.home-options').open && !!document.querySelector('.home-option-item')"));
  await snap("home-workspace-options-"+theme);
  await evalJS("document.querySelector('.home-option-item').click();true");await waitJS("location.hash==='#modules' && !!document.querySelector('.module-card')");
  await waitJS("document.querySelector('dialog').open && document.querySelector('.module-details h3')?.textContent==='Тест схожості моделі'");
  check("Home option opens the real module details without installing it",true);

  await evalJS("location.hash='chat';true");await waitJS("[...document.querySelectorAll('main button')].some(b=>b.textContent==='Підключити імітатор')");
  await evalJS("[...document.querySelectorAll('main button')].find(b=>b.textContent==='Підключити імітатор').click();true");
  await waitJS("[...document.querySelectorAll('main button')].some(b=>b.textContent==='Нова сесія')");
  await evalJS("[...document.querySelectorAll('main button')].find(b=>b.textContent==='Нова сесія').click();true");
  await waitJS("document.querySelector('dialog').open && [...document.querySelectorAll('dialog button')].some(b=>b.textContent==='Створити')");
  await evalJS("[...document.querySelectorAll('dialog button')].find(b=>b.textContent==='Створити').click();true");
  await waitJS("!!document.querySelector('.chat textarea')");await sleep(700);
  await evalJS("location.hash='home';true");await waitJS("!!document.querySelector('.side-session') && !!document.querySelector('.home-session-row')");
  check("One real fixture session appears in sidebar and Home",await evalJS("document.querySelectorAll('.side-session').length===1 && document.querySelector('.side-session').title===document.querySelector('.home-session-row').title"));
  await snap("home-workspace-session-"+theme);
  await evalJS("document.querySelector('.side-work-toggle').click();true");check("Workspace collapses",await evalJS("document.querySelector('.side-sessions').hidden"));
  await evalJS("document.querySelector('.side-work-toggle').click();true");await waitJS("!!document.querySelector('.side-session')");
  await evalJS("document.querySelector('.side-session').click();true");await waitJS("location.hash==='#chat' && !!document.querySelector('.chat textarea')");
  check("Sidebar opens existing fixture chat without sending",await evalJS("document.querySelectorAll('.bubble').length===0"));
  if(mode==="picker"){
   const clickT=async(sel,x)=>{const expr="[...document.querySelectorAll("+JSON.stringify(sel+" button")+")].find(b=>b.textContent.trim()==="+JSON.stringify(x)+")";await waitJS("!!"+expr);await evalJS(expr+".click();true")};
   await clickT("main","Параметри сесії");await waitJS("!!document.querySelector('dialog .stack') && document.querySelector('dialog').open");await snap("chat-session-options-"+theme);
   await clickT("dialog","Знайти модель…");await waitJS("!!document.querySelector('dialog .chat-pick-results .chat-pick-result')");
   check("Model picker shows live fixture rows",true);await snap("chat-model-picker-"+theme);
   await size(600,730);await sleep(300);check("Compact model picker fits drawer",await evalJS("document.querySelector('dialog').scrollWidth<=document.querySelector('dialog').clientWidth+1"));
   await size(1360,850);await evalJS("document.querySelector('dialog').close();true");
   await evalJS("const box=document.querySelector('main textarea');box.value='/format';box.dispatchEvent(new Event('input'));true");
   await clickT("main","Надіслати");await waitJS("!!document.querySelector('.bubble .chat-code')");
   check("Structured formatted response comes from simulator only",true);await snap("chat-formatted-response-"+theme);
  }

 }
 if(mode==="contrast"){
  for(const themeName of ["light","warm","graphite","dark"]){
   await evalJS("location.hash='settings';true");await waitJS("!!document.querySelector('.theme-choice')");
   await evalJS("document.querySelector('.theme-choice[data-value="+themeName+"]').click();true");
   await waitJS("document.documentElement.dataset.theme==="+JSON.stringify(themeName));
   await evalJS("location.hash='home';true");await waitJS("!!document.querySelector('.hub-prompt-input')");
   const pair=await evalJS("[getComputedStyle(document.querySelector('.hub-prompt-input'),'::placeholder').color,getComputedStyle(document.querySelector('.hub-prompt-card')).backgroundColor]");
   const L=c=>{const a=c.match(/[0-9.]+/g).slice(0,3).map(n=>Number(n)/255).map(x=>x<=0.04045?x/12.92:((x+.055)/1.055)**2.4);return a[0]*.2126+a[1]*.7152+a[2]*.0722};
   const [hi,lo]=pair.map(L).sort((x,y)=>y-x);const contrast=(hi+.05)/(lo+.05);
   check("Actual prompt contrast "+themeName+" "+contrast.toFixed(2)+" to 1",contrast>=4.5);
  }
 }
 if(mode==="draft"){
  await evalJS("document.querySelector('.hub-prompt-input').value='Ізольована чернетка Core';document.querySelector('.hub-prompt-input').dispatchEvent(new Event('input'));true");
  await waitJS("document.querySelector('.hub-draft-hint')?.textContent==='Чернетку збережено'");
  await c("Page.reload");await waitJS("document.querySelector('.hub-prompt-input')?.value==='Ізольована чернетка Core'");
  check("Private Home draft survives a reload",true);
  await evalJS("document.querySelector('.hub-send').click();true");await waitJS("location.hash==='#chat' && !!document.querySelector('.chat')");
  check("Home handoff does not erase the saved draft before acknowledgment",await evalJS("hubHome.takeDraft()==='Ізольована чернетка Core' && hubHome.ackDraft('неправильна')===false"));
  const rawHome=async()=>evalJS("(async()=>{const r=await fetch('/engine',{method:'POST',headers:{'Content-Type':'application/json','X-Hub':'pilot'},body:JSON.stringify({op:'readHomeDraft'})});return (await r.json()).text})()");
  check("Original draft remains protected during handoff",await rawHome()==='Ізольована чернетка Core');
  await evalJS("location.hash='home';true");await waitJS("!!document.querySelector('.hub-prompt-input')");
  await evalJS("const b=document.querySelector('.hub-prompt-input');b.value+=' +';b.dispatchEvent(new Event('input'));true");await waitJS("document.querySelector('.hub-draft-hint')?.textContent==='Чернетку збережено'");
  check("A late acknowledgment cannot clear a newer edit",await evalJS("hubHome.ackDraft('Ізольована чернетка Core')===false"));

  await evalJS("location.hash='modules';true");await waitJS("!!document.querySelector('.module-card')");
  const ov=await evalJS("(async()=>{const r=await fetch('/engine',{method:'POST',headers:{'Content-Type':'application/json','X-Hub':'pilot'},body:JSON.stringify({op:'overview'})});const d=await r.json();return {connected:d.connected,sessions:d.sessions?.length,hasCurrent:Object.hasOwn(d,'current')}})()");
  check("Changing routes never sends or starts a session",ov.connected===false&&ov.sessions===0);
  check("Overview response excludes chat content",ov.hasCurrent===false);
  await evalJS("location.hash='home';true");await waitJS("document.querySelector('.hub-prompt-input')?.value==='Ізольована чернетка Core +'");
  await evalJS("document.querySelector('.hub-prompt-input').value='';document.querySelector('.hub-prompt-input').dispatchEvent(new Event('input'));true");await waitJS("document.querySelector('.hub-draft-hint')?.textContent==='Чернетку збережено'");
  await c("Page.reload");await waitJS("!!document.querySelector('.hub-prompt-input')");await sleep(500);
  check("Explicitly clearing draft stays cleared",await evalJS("document.querySelector('.hub-prompt-input').value===''"));
 }
 if(mode==="updates"){
  await evalJS("location.hash='settings';true");await waitJS("!!document.querySelector('.engine-update-box .remote-summary')");
  await evalJS("document.querySelector('.engine-update-box .remote-summary').click();true");await waitJS("!!document.querySelector('.update-policy')");
  check("Loads actual engine update preferences",await evalJS("document.querySelector('.update-policy').value==='manual' && document.querySelector('.update-policy').options.length===4 && /^OpenCode [0-9]+[.][0-9]+/.test(document.querySelector('.update-version strong').textContent)"));
  check("No action for an unprepared release",await evalJS("![...document.querySelectorAll('.update-actions button')].some(b=>['Застосувати','Підготувати','Відкотити'].includes(b.textContent))"));
  await snap("settings-opencode-updates-"+theme);
 }
 if(mode==="remote"){
  await evalJS("location.hash='modules';true");await waitJS("!!document.querySelector('.remote-summary')");
  await evalJS("document.querySelector('.remote-summary').click();true");await waitJS("!!document.querySelector('.remote-meta .tag')");
  check("Remote catalog starts genuinely disconnected",await evalJS("document.querySelector('.remote-meta .tag').textContent==='Немає підключення'"));
  await evalJS("[...document.querySelectorAll('.remote-catalog button')].find(b=>b.textContent==='Перевірити каталог')?.click();true");
  await waitJS("document.querySelector('.remote-catalog [role=status]')?.textContent.includes('захищене підключення')");
  check("User action explains required GitHub connection",true);
  check("Panel never asks for a token",await evalJS("document.querySelectorAll('.remote-catalog input').length===0"));
  await snap("modules-private-"+theme);
 }
 if(mode==="local"){
  await evalJS("location.hash='modules';true");await waitJS("!!document.querySelector('.tabs')");
  await evalJS("[...document.querySelectorAll('.tabs button')].find(b=>b.textContent==='Локальні').click();true");
  const b="[...document.querySelectorAll('.module-card')].find(c=>c.querySelector('h3').textContent==='Робочі налаштування')?.querySelector('.module-actions .primary')";
  for(const label of ['Увімкнути','Відкрити']){await waitJS(b+"?.textContent==="+JSON.stringify(label));await evalJS(b+"?.click();true")}
  await waitJS("!!document.querySelector('.hub-local-workspace [data-ctl=summary]')");
  check("Author module declarative fields render, without author JS",await evalJS("document.querySelectorAll('.hub-local-workspace [data-ctl=duration]').length===2 && document.querySelectorAll('main h1').length===1"));
  await evalJS("document.querySelector('[data-ctl=summary]').click();true");await waitJS("document.querySelector('[data-ctl=summary]')?.getAttribute('aria-checked')==='true'");
  await evalJS("document.querySelector('[data-ctl=duration][data-option=long]').click();true");await waitJS("document.querySelector('[data-ctl=duration][data-option=long]')?.getAttribute('aria-pressed')==='true'");
  const sizes=await evalJS("[...document.querySelectorAll('.lws-row')].map(el=>Math.round(el.getBoundingClientRect().height))");
  console.log("LOCAL-ROW-HEIGHTS",sizes.join(","));check("Desktop module controls stay compact",sizes.length===3&&sizes.every(h=>h>=32&&h<100));
  await snap("local-author-panel-"+theme);
  await c("Page.reload");await waitJS("document.querySelector('[data-ctl=duration][data-option=long]')?.getAttribute('aria-pressed')==='true' && document.querySelector('[data-ctl=summary]')?.getAttribute('aria-checked')==='true'");
  check("Author fields persist across frontend restart",true);
  await evalJS("location.hash='home';true");await waitJS("!!document.querySelector('.local-home-card')");
  check("Home reflects real saved field choices",await evalJS("document.querySelector('.local-home-card').textContent.includes('Довга') && document.querySelector('.local-home-card').textContent.includes('Увімкнено')"));
  await snap("local-author-home-"+theme);
 }
 if(mode==="telegram"){
  await evalJS("location.hash='modules';true");await waitJS("!!document.querySelector('.module-card')");
  const b="[...document.querySelectorAll('.module-card')].find(c=>c.querySelector('h3').textContent==='Чат-бот Telegram')?.querySelector('.module-actions .primary')";
  for(const label of ['Встановити','Увімкнути','Відкрити']){await waitJS(b+"?.textContent==="+JSON.stringify(label));await evalJS(b+"?.click();true")}
  await waitJS("!!document.querySelector('.tg-work .tg-hero h1')");
  check("Telegram preview is clearly labelled, no API credentials",await evalJS("document.querySelectorAll('.tg-work input').length===0 && document.querySelectorAll('.tg-work nav button').length===3 && document.querySelectorAll('main h1').length===1"));
  await snap("telegram-overview-"+theme);
  await evalJS("document.querySelector('.tg-work button[data-section=moderation]').click();true");
  await waitJS("location.hash.endsWith('/moderation') && !!document.querySelector('.tg-work [data-sample]')");
  check("Active native sidebar reflects inner tab",await evalJS("document.querySelector('.module-subnav [aria-current=page]')?.dataset.tgKey==='moderation'"));
  await evalJS("document.querySelector('.tg-work [data-sample]').click();true");await waitJS("!!document.querySelector('.tg-work [data-result=ignored]')");
  await snap("telegram-moderation-"+theme);
  await evalJS("document.querySelector('.tg-work [data-result=ignored]').click();true");await waitJS("!!document.querySelector('.tg-work [data-action=reset]')");
  check("A sample moderation choice can be reset locally",true);
  await evalJS("document.querySelector('.nav-sub-item[data-tg-key=settings]').click();true");await waitJS("location.hash.endsWith('/settings') && !!document.querySelector('.tg-work [data-filter=all]')");
  await snap("telegram-settings-"+theme);
  await evalJS("document.querySelector('.nav-sub-item[data-tg-key=moderation]').click();true");await waitJS("!!document.querySelector('.tg-work [data-action=reset]')");
  check("Changing native subitems keeps the local moderation exercise",true);
  await evalJS("document.querySelector('.nav-sub-item[data-tg-key=settings]').click();true");await waitJS("!!document.querySelector('.tg-work [data-filter=all]')");
  await size(620,740);await sleep(550);check("Narrow Telegram pane fits",await evalJS("document.querySelector('main').scrollWidth<=document.querySelector('main').clientWidth+1"));
  await snap("telegram-settings-compact-"+theme);await size(1360,850);
  check("Three navigable sidebar subitems",await evalJS("document.querySelectorAll('.module-subnav .nav-sub-item').length===3"));
  await evalJS("document.querySelector('.module-nav-toggle').click();true");check("Sidebar group collapses without leaving the route",await evalJS("document.querySelector('.module-subnav').hidden && location.hash.endsWith('/settings')"));
  await evalJS("document.querySelector('.module-nav-toggle').click();true");check("The second click reopens the same Telegram sidebar",await evalJS("!document.querySelector('.module-subnav').hidden && document.querySelector('.module-nav-toggle').getAttribute('aria-expanded')==='true'"));
 }
 if(mode==="thermal"){
  await evalJS("location.hash='modules';true");await waitJS("!!document.querySelector('.module-card')");
  const b="[...document.querySelectorAll('.module-card')].find(c=>c.querySelector('h3').textContent==='Температури')?.querySelector('.module-actions .primary')";
  for(const label of ['Встановити','Увімкнути','Відкрити']){await waitJS(b+"?.textContent==="+JSON.stringify(label));await evalJS(b+"?.click();true")}
  await waitJS("!!document.querySelector('.thmod-card[data-device=cpu]') && !!document.querySelector('.thmod-card[data-device=gpu]')");
  check("Thermal module opens without a fake reading",await evalJS("[...document.querySelectorAll('.thmod-value span')].every(e=>e.textContent==='—') && document.querySelectorAll('main h1').length===1"));
  await snap("thermal-disconnected-"+theme);
  await evalJS("document.querySelector('button[data-section=settings]').click();document.querySelector('button[data-setting=unit][data-value=F]').click();true");await waitJS("document.querySelector('.thmod-save')?.textContent==='Збережено'");
  check("Saving preferences keeps active Settings tab",await evalJS("document.querySelector('button[data-section=settings]').getAttribute('aria-pressed')==='true' && document.querySelector('button[data-setting=unit][data-value=F]').getAttribute('aria-pressed')==='true'"));
  await snap("thermal-settings-"+theme);
  await c("Page.reload");await waitJS("document.querySelector('.thmod-value small')?.textContent==='°F'");
  check("Temperature preferences survive reload",true);
  await evalJS("location.hash='modules';true");await waitJS("!!document.querySelector('.module-card')");
  await evalJS("[...document.querySelectorAll('.module-card')].find(c=>c.querySelector('h3').textContent==='Температури').querySelector('.module-actions .text').click();true");
  const rm="[...document.querySelectorAll('dialog button')].find(e=>e.textContent==='Видалити з Hub')";
  await evalJS(rm+"?.click();true");await waitJS("document.querySelector('dialog h2')?.textContent==='Видалити модуль?'");await evalJS(rm+"?.click();true");await waitJS(b+"?.textContent==='Встановити'");
  check("Uninstall removes the navigation entry",await evalJS("![...document.querySelectorAll('nav .nav-item')].some(b=>b.title==='Температури')"));
 }
 if(mode==="models"||mode==="all"){
  await evalJS("location.hash='models';true"); await waitJS("!!document.querySelector('.models-empty .btn')");
  check("Models page exists before optional modules are installed",await evalJS("document.querySelector('main h1').textContent==='Моделі' && document.querySelector('.models-engine-head .module-status').textContent==='Вимкнено' && !document.querySelector('.hub-similarity-slot')"));
  await snap("models-disconnected-"+theme);
  await evalJS("location.hash='modules';true");await waitJS("!!document.querySelector('.module-card')");
  const mButton=label=>"[...document.querySelectorAll('.module-card')].find(c=>c.querySelector('h3').textContent==='Тест схожості моделі')?.querySelector('.module-actions .primary')?.textContent==="+JSON.stringify(label);
  const pick="[...document.querySelectorAll('.module-card')].find(c=>c.querySelector('h3').textContent==='Тест схожості моделі')?.querySelector('.module-actions .primary').click();true";
  await waitJS(mButton("Встановити"));await evalJS(pick);await waitJS(mButton("Увімкнути"));await evalJS(pick);await waitJS(mButton("Відкрити"));await evalJS(pick);
  await waitJS("!!document.querySelector('.hub-similarity-slot input[type=radio]') && !!document.querySelector('.models-empty .btn')");
  check("Optional comparison is below the confirmed connection panel",await evalJS("document.querySelector('.models-engine').getBoundingClientRect().bottom<=document.querySelector('.hub-similarity-slot').getBoundingClientRect().top+1 && document.querySelectorAll('nav .nav-item[aria-label=Моделі]').length===1"));
  await snap("models-optional-"+theme);
  await evalJS("document.querySelector('.hub-similarity-slot input[value=\"1\"]').click();document.querySelector('footer .language-jump').click();true");
  await waitJS("document.documentElement.lang==='en' && document.querySelector('main h1').textContent==='Models'");
  check("Changing language retains comparison mode",await evalJS("document.querySelector('.hub-similarity-slot input[value=\"1\"]').checked"));
  await evalJS("document.querySelector('footer .language-jump').click();location.hash='home';true");await waitJS("!!document.querySelector('.hub-prompt-input')");
 }
 if(mode==="field" || mode==="all"){
  const pixelID=()=>evalJS(`(async()=>{const c=document.querySelector("#hub-field"),d=c.getContext("2d").getImageData(0,0,c.width,c.height).data;return [...new Uint8Array(await crypto.subtle.digest("SHA-256",d))].join(",")})()`);
  for(const scale of [1,1.25,1.5,2]){
   await c("Emulation.setDeviceMetricsOverride",{width:1360,height:850,deviceScaleFactor:scale,mobile:false});
   await c("Input.dispatchMouseEvent",{type:"mouseMoved",x:30,y:100});
   await evalJS("dispatchEvent(new Event('resize'));true");await sleep(180);
   check("Canvas matches display scale "+scale+"×",await evalJS("Math.abs(document.querySelector('#hub-field').width/document.querySelector('#hub-field').getBoundingClientRect().width - "+scale+")<0.01"));
   const start=await pixelID();
  let i=0;for(const [x,y] of [[270,60],[1260,680],[410,340],[770,517],[280,640],[1280,80],[500,453],[1160,651],[655,460]]){
   await c("Input.dispatchMouseEvent",{type:"mouseMoved",x,y});if(++i%3===0)await sleep(28)
  }
  await sleep(100);check("Dots displace at "+scale+"×",start!==await pixelID());
  await c("Input.dispatchMouseEvent",{type:"mouseMoved",x:30,y:100});await sleep(100);
  check("No stale pixels after fast moves at "+scale+"×",start===await pixelID());
  }
  await size(1360,850);
 }
 if(mode==="modules" || mode==="all"){
  await evalJS("location.hash='modules';true");await waitJS("!!document.querySelector('.module-card .module-info')");
  check("Compact module cards with real version and state",await evalJS("[...document.querySelectorAll('.module-card')].every(x=>x.querySelector('.module-info small')?.textContent.includes('v') && x.querySelector('.module-status') && x.querySelector('.module-actions button'))"));
  await snap("modules-compact-"+theme);
  await evalJS("document.querySelector('.module-actions .text').click();true");await waitJS("document.querySelector('dialog').open && !!document.querySelector('.module-slot-list span')");
  check("Module detail drawer is right-aligned",await evalJS("Math.abs(document.querySelector('dialog').getBoundingClientRect().right-innerWidth)<2"));
  await snap("module-details-"+theme);
  await c("Page.bringToFront");await c("Input.dispatchKeyEvent",{type:"keyDown",key:"Escape",code:"Escape",windowsVirtualKeyCode:27,nativeVirtualKeyCode:27});await c("Input.dispatchKeyEvent",{type:"keyUp",key:"Escape",code:"Escape",windowsVirtualKeyCode:27,nativeVirtualKeyCode:27});
  await waitJS("!document.querySelector('dialog').open");check("Drawer closes with Escape",true);
  await evalJS("document.querySelector('.remote-summary').click();true");await waitJS("!!document.querySelector('.remote-catalog[open] .remote-body p') && document.querySelector('.remote-body').childElementCount>=2");
  check("Remote panel avoids browser credentials",await evalJS("document.querySelectorAll('.remote-catalog input').length===0 && !document.querySelector('.remote-catalog').textContent.includes('Bearer ')"));
  await evalJS("location.hash='home';true");await waitJS("!!document.querySelector('.hub-prompt-input')");
 }
 if(mode==="all"){
  await evalJS("document.querySelector('.hub-prompt-input').value='Зберегти чернетку';document.querySelector('.hub-prompt-input').dispatchEvent(new Event('input'));true");
  check("Draft control enabled",await evalJS("!document.querySelector('.hub-send').disabled"));
  await evalJS("document.querySelector('.hub-send').click();true");await waitJS("location.hash==='#chat' && !!document.querySelector('.chat h1')");
  check("Continue changes route without sending",await evalJS("document.querySelectorAll('.bubble').length===0"));
  await evalJS("location.hash='modules';true");await waitJS("!!document.querySelector('main .tabs')");
  check("Module search labelled",await evalJS("!!document.querySelector('.search input[aria-label]')"));await snap("modules-"+theme);
  await evalJS("location.hash='home';true");await waitJS("!!document.querySelector('.hub-prompt-input')");
  check("Home retains unsent draft",await evalJS("document.querySelector('.hub-prompt-input').value")==="Зберегти чернетку");
  await size(640,740); await sleep(1170); console.log("COMPACT",await evalJS("JSON.stringify({w:innerWidth,main:[document.querySelector('main').clientWidth,document.querySelector('main').scrollWidth],over:[...document.querySelectorAll('main *')].filter(x=>x.getBoundingClientRect().right>innerWidth+1).map(x=>x.tagName+'.'+x.className).slice(0,8)})"));check("Compact width fits",await evalJS("document.querySelector('main').scrollWidth<=document.querySelector('main').clientWidth+1"));await snap("home-compact-"+theme);
  await c("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"reduce"}]});
  check("Reduced motion",await evalJS("getComputedStyle(document.querySelector('.hub-home-composer')).animationName==='none'"));
 }
 if(mode==="appearance"||mode==="all"){
  await size(1360,850);await c("Emulation.setEmulatedMedia",{features:[]});
  await evalJS("location.hash='settings';true");await waitJS("!!document.querySelector('.settings-group button[data-value=graphite]')");
  const choose=async(k,val)=>{const q='button[data-pref='+k+'][data-value='+val+']';await evalJS('document.querySelector('+JSON.stringify(q)+').click();true');await waitJS('document.querySelector('+JSON.stringify(q)+')?.getAttribute("aria-pressed")==="true"');await waitJS('(async()=>{const j=await(await fetch("/state")).json();return j.preferences?.['+JSON.stringify(k)+']==='+JSON.stringify(val)+'})()')};
  await choose("theme","graphite");await choose("accent","teal");await snap("settings-graphite-teal");
  check("Nine accent controls",await evalJS("document.querySelectorAll('button[data-pref=accent]').length===9"));
  await choose("language","en");check("English works",await evalJS("document.documentElement.lang==='en' && document.querySelector('main h1').textContent==='Settings'"));
  await c("Page.reload");await waitJS("document.querySelector('.settings-page h1')?.textContent==='Settings' && document.documentElement.dataset.theme==='graphite' && document.documentElement.dataset.accent==='teal'");
  check("Preferences persist across reload",true);
  await choose("theme","warm");await choose("accent","mono");await snap("settings-warm-en");
  await size(540,720);await sleep(300);
  check("Narrow settings fit",await evalJS("document.querySelector('main').scrollWidth<=document.querySelector('main').clientWidth+1 && [...document.querySelectorAll('.set-row button')].every(b=>b.getBoundingClientRect().right<=innerWidth)"));
  await choose("theme","dark");await choose("language","uk");await choose("accent","blue");
  const gear=await evalJS("document.querySelector('footer .gear').title");check("Settings button UA name",gear==="Налаштування");
  await c("Page.bringToFront");await c("Emulation.setFocusEmulationEnabled",{enabled:true});await evalJS("document.querySelector('button[data-pref=theme][data-value=light]').focus();true");check("Theme choice focusable",await evalJS("document.activeElement?.dataset.value==='light'"));
  await c("Input.dispatchKeyEvent",{type:"keyDown",key:"Enter",code:"Enter",text:"\r",unmodifiedText:"\r",windowsVirtualKeyCode:13,nativeVirtualKeyCode:13});await c("Input.dispatchKeyEvent",{type:"keyUp",key:"Enter",code:"Enter",windowsVirtualKeyCode:13,nativeVirtualKeyCode:13});
  await waitJS("document.documentElement.dataset.theme==='light'");
  check("Theme usable by keyboard",true);
 }

 if(mode==="real-catalog"){
  const buttonClick=(scope,contains)=>`[...document.querySelectorAll(${JSON.stringify(scope+" button")})].find(b=>${contains})?.click();true`;
  await evalJS("location.hash='chat';true");await waitJS("!!document.querySelector('.chat-start')");
  await evalJS(buttonClick("main","b.textContent.trim()==='Локальний OpenCode'"));
  await until(()=>evalJS("!!document.querySelector('.engine-workbench .discovery-list') && document.querySelector('.engine-workbench').innerText.includes('Описи інтеграцій ·')"),80000);
  check("Signed catalog opened with real local sections",true);
  check("Read-only engine, no composer",await evalJS("document.querySelectorAll('.chat textarea').length===0"));
  await snap("opencode-catalog-"+theme);
  await evalJS(buttonClick(".engine-workbench","b.textContent.trim().startsWith('Агенти ·')"));
  await waitJS("document.querySelector('dialog').open && !!document.querySelector('dialog input[type=search]')");
  check("Agent catalog search",true);
  await snap("opencode-agents-"+theme);
  await evalJS("document.querySelector('dialog').close();true");
 }

 check("No uncaught page errors",errors.length===0);
 console.log("PASS "+success.length+" · "+success.join(" | "));
 await send("Browser.close").catch(()=>{});
}finally{
 if(host&&host.exitCode===null)host.stdin.end();
 if(browser?.exitCode===null){await Promise.race([once(browser,"exit"),sleep(2500)]);if(browser.exitCode===null)browser.kill()}
 if(host?.exitCode===null){await Promise.race([once(host,"exit"),sleep(2500)]);if(host.exitCode===null)host.kill()}
 assert(path.dirname(sandbox)===tests && /^session-visual-[0-9a-f]{12}$/.test(path.basename(sandbox)));
 await fs.rm(sandbox,{recursive:true,force:true,maxRetries:8,retryDelay:150});
}
