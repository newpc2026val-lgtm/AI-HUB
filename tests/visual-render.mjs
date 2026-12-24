/* App content only, synthetic local Core host. No desktop screenshots, personal profile or network.
 * node tests/visual-render.mjs [home|all] [dark|light]. Outputs stay in ignored tests/session-visual-output.
 */
import fs from "node:fs/promises";import path from "node:path";import crypto from "node:crypto";
import {fileURLToPath} from "node:url";import {spawn} from "node:child_process";import {once} from "node:events";import assert from "node:assert/strict";
const ROOT=path.resolve(path.dirname(fileURLToPath(import.meta.url)),".."), tests=path.join(ROOT,"tests"),out=path.join(tests,"session-visual-output");
const mode=process.argv[2]??"all",theme=process.argv[3]??"dark",uid="visual-"+crypto.randomBytes(6).toString("hex"),sandbox=path.join(tests,"session-"+uid);
assert(["all","home","appearance","real-catalog"].includes(mode)&&["dark","light"].includes(theme));await fs.mkdir(sandbox);await fs.mkdir(out,{recursive:true});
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
