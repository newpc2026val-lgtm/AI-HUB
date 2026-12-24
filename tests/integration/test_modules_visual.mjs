// App-only visual QA on an isolated local HTTP fixture. No real hub/API/profile.
// Writes screenshots only to the explicitly supplied staging QA directory.
import fs from "node:fs";
import path from "node:path";
import http from "node:http";
import {spawn} from "node:child_process";
import crypto from "node:crypto";
import assert from "node:assert/strict";
import {fileURLToPath} from "node:url";

const stage=path.resolve(path.dirname(fileURLToPath(import.meta.url)),"..","..");
const old=path.resolve(stage,"..","..","..");
const qa=path.join(stage,"qa","modules-visual");
if(!stage.endsWith(path.join("_updates","7.5.0","work"))||!old.endsWith("AI Sync Hub Rebuilt"))throw Error("wrong stage");
fs.mkdirSync(qa,{recursive:true});
const profile=path.join(qa,"edge-test-profile-"+crypto.randomBytes(5).toString("hex"));
const key="visual-fixture-no-real-key";
let revision=0,theme="dark",language="uk",registry=[],startup={},posts=[],errors=[];
const root=path.join(stage,"_system","modules","builtin");
for(const d of fs.readdirSync(root).sort()){
 const raw=fs.readFileSync(path.join(root,d,"module.json"));
 const m=JSON.parse(raw);const pin=crypto.createHash("sha256").update(raw).digest("hex");
 startup[m.id]=true;
 registry.push({...m,source:"builtin",installed:true,enabled:true,installedVersion:m.version,availableVersion:m.version,manifestHash:pin,versions:[{version:m.version,manifestHash:pin,source:"builtin"}],settings:{}});
}
const demo=JSON.parse(fs.readFileSync(path.join(stage,"docs","examples","local-focus-panel.json"),"utf8"));
const pin=crypto.createHash("sha256").update(JSON.stringify(demo)).digest("hex");
registry.push({...demo,source:"local",routes:["/module/"+demo.id],installed:false,enabled:false,installedVersion:null,availableVersion:demo.version,manifestHash:pin,versions:[{version:demo.version,manifestHash:pin,source:"local"}],settings:{}});
function snapshot(){
 const mods=registry.map(m=>{
   const actions=m.installed?(m.enabled?["disable","uninstall"]:["enable","uninstall"]):["install"];
   if(m.source==="local"&&m.installed&&m.enabled)actions.push("setting");
   const native=m.source==="builtin"&&m.id!=="hub.model-similarity";
   const effectiveEnabled=m.enabled&&(native?startup[m.id]:true);
   const runtimeState=native&&m.enabled!==startup[m.id]?(m.enabled?"enable-pending-restart":"disable-pending-restart"):m.enabled?"available":"disabled";
   return {...m,actions,effectiveEnabled,runtimeState};
 });
 const restartRequiredIds=mods.filter(m=>m.runtimeState.includes("pending-restart")).map(m=>m.id);
 return {revision,modules:mods,restartRequiredIds,restartRequired:restartRequiredIds.length>0};
}
function fixtureState(){return {version:"7.4.13",settings:{theme,accent:"blue",language},llm:{arena_models:[],providers:[]},exec:{running:[],queued:[]},extension:{},tunnel:{url:""},bridge:{},questions:[],chats:[],sounds:[],selectable_folders:[],approvals:[],crew:[]};}
const MIME={".html":"text/html; charset=utf-8",".js":"text/javascript; charset=utf-8",".css":"text/css; charset=utf-8",".svg":"image/svg+xml",".png":"image/png",".woff2":"font/woff2",".ico":"image/x-icon",".json":"application/json"};
const servers=[];
function json(res,v,status=200){res.writeHead(status,{"Content-Type":"application/json","Cache-Control":"no-store"});res.end(JSON.stringify(v));}
async function start(ui,staged){
 const server=http.createServer(async(req,res)=>{
   try{
     const u=new URL(req.url,"http://127.0.0.1"),p=u.pathname;
     if(p==="/"||p.startsWith("/ui/")){
       const rel=p==="/"?"index.html":decodeURIComponent(p.slice(4));
       const file=path.resolve(ui,rel);
       if(!file.startsWith(ui+path.sep)||!MIME[path.extname(file)]||!fs.existsSync(file)||!fs.statSync(file).isFile()){res.writeHead(404);return res.end();}
       let body=fs.readFileSync(file);
       if(path.extname(file)===".html")body=Buffer.from(body.toString("utf8").replaceAll("__BUILD__","fixture").replace("<head>","<head><script>localStorage.setItem('hub5:orbit:cinema:1','true');localStorage.setItem('hub5:lang',JSON.stringify("+JSON.stringify(language)+"));localStorage.setItem('hub5:theme54',JSON.stringify("+JSON.stringify(theme)+"));document.documentElement.dataset.desktopThermal='1';</script>"));
       res.writeHead(200,{"Content-Type":MIME[path.extname(file)],"Cache-Control":"no-store"});return res.end(body);
     }
     if(req.headers["x-hub-key"]!==key)return json(res,{detail:"unauthorized fixture"},401);
     if(p==="/api/modules"&&staged){
       if(req.method==="GET")return json(res,snapshot());
       let data="";for await(const c of req)data+=c;const b=JSON.parse(data);posts.push(b);
       const m=registry.find(r=>r.id===b.id);if(!m||b.revision!==revision)return json(res,{detail:"stale"},409);
       if(b.op==="disable")m.enabled=false;
       else if(b.op==="enable")m.enabled=true;
       else if(b.op==="install"){if(m.source==="local"&&b.manifestHash!==pin)return json(res,{detail:"pin"},400);m.installed=true;m.enabled=true;m.installedVersion=m.version;}
       else if(b.op==="setting"){if(b.manifestHash!==pin)return json(res,{detail:"pin"},400);m.settings[b.field]=b.value;}
       else if(b.op==="uninstall"){m.installed=false;m.enabled=false;m.installedVersion=null;}
       else return json(res,{detail:"unknown"},400);
       revision++;return json(res,snapshot());
     }
     if(p==="/api/modules/catalog")return json(res,{ok:true,error:null,connection:"disconnected",private:true,revision:0,entries:[],retained:0,commit:null});
     if(p==="/api/v5/events"){res.writeHead(200,{"Content-Type":"text/event-stream"});return res.end(": fixture\n\n");}
     if(p==="/api/v5/ui/state")return json(res,fixtureState());
     if(p==="/api/v5/ui/build")return json(res,{build:"fixture"});
     if(p.startsWith("/api/")&&req.method==="GET")return json(res,{providers:[],items:[],selected:[],pc:[],arena:[],rooms:[],messages:[],steps:[],contacts:[],events:[],tests:[],logs:[],files:[],history:[],tools:[],sides:[],turns:[],arena_models:[],chats:[]});
     // No fixture action other than module actions and no network relay.
     if(p.startsWith("/api/"))return json(res,{detail:"fixture intentionally blocks write"},403);
     res.writeHead(404);res.end();
   }catch(e){res.writeHead(500);res.end("fixture failure");}
 });
 await new Promise(ok=>server.listen(0,"127.0.0.1",ok));servers.push(server);return "http://127.0.0.1:"+server.address().port;
}
const urls=await Promise.all([start(path.join(old,"_system","ui"),false),start(path.join(stage,"_system","ui"),true)]);
const edge="C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
const child=spawn(edge,["--headless=new","--disable-gpu","--disable-background-networking","--disable-component-update","--disable-sync","--disable-extensions","--no-first-run","--no-default-browser-check","--disable-breakpad","--disable-features=OptimizationHints,MediaRouter,Translate","--remote-debugging-pipe","--user-data-dir="+profile,"about:blank"],{stdio:["ignore","ignore","pipe","pipe","pipe"],windowsHide:true});
let seq=0,buffer="",closed=false;const waiters=new Map();
child.stderr.on("data",()=>{});child.on("exit",()=>{closed=true;for(const w of waiters.values())w.reject(Error("browser exited"));});
child.stdio[4].setEncoding("utf8");
child.stdio[4].on("data",d=>{buffer+=d;for(let i;(i=buffer.indexOf("\0"))>=0;){const raw=buffer.slice(0,i);buffer=buffer.slice(i+1);try{const m=JSON.parse(raw);if(m.id){const w=waiters.get(m.id);if(w){clearTimeout(w.timer);waiters.delete(m.id);m.error?w.reject(Error(m.error.message)):w.resolve(m.result);}}else if(m.method==="Fetch.requestPaused"){const r=m.params.request.url,allowed=urls.some(x=>r.startsWith(x+"/"))||/^(about:blank|data:|blob:)/.test(r);send(allowed?"Fetch.continueRequest":"Fetch.failRequest",{requestId:m.params.requestId,...(!allowed?{errorReason:"BlockedByClient"}:{})},m.sessionId).catch(()=>{});}else if(m.method==="Runtime.exceptionThrown"){errors.push(m.params.exceptionDetails.text+" "+(m.params.exceptionDetails.exception?.description||""));}}catch{}}});
function send(method,params={},sessionId){
 if(closed)return Promise.reject(Error("browser closed"));
 const id=++seq;
 return new Promise((resolve,reject)=>{const timer=setTimeout(()=>{waiters.delete(id);reject(Error("timeout "+method));},15000);waiters.set(id,{resolve,reject,timer});child.stdio[3].write(JSON.stringify({id,method,params,...(sessionId?{sessionId}:{})})+"\0");});
}
const pause=ms=>new Promise(r=>setTimeout(r,ms));
let checks=0;
const pass=(name)=>{checks++;console.log("PASS",name)};
async function page(url,w=1360,h=860){
 const {targetId}=await send("Target.createTarget",{url:"about:blank"});const {sessionId:s}=await send("Target.attachToTarget",{targetId,flatten:true});
 const c=(m,p)=>send(m,p,s);
 await c("Runtime.enable",{});await c("Page.enable",{});await c("Fetch.enable",{patterns:[{urlPattern:"*"}]});
 await c("Emulation.setDeviceMetricsOverride",{width:w,height:h,deviceScaleFactor:1,mobile:false});
 // Stable actual render, no animations/race during pixel comparison.
 await c("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"reduce"}]});
 const evaluate=async expression=>{const r=await c("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value;};
 const expect=async(expr,name)=>{const end=Date.now()+7000;while(Date.now()<end){try{if(await evaluate(expr)){pass(name);return}}catch{}await pause(70);}throw Error(name+" not satisfied");};
 async function shot(name,selector){const clip=selector?await evaluate("(()=>{const r=document.querySelector("+JSON.stringify(selector)+").getBoundingClientRect();return{x:r.x,y:r.y,width:r.width,height:r.height,scale:1}})()"):null;const r=await c("Page.captureScreenshot",{format:"png",captureBeyondViewport:false,...(clip?{clip}:{})});const data=Buffer.from(r.data,"base64");fs.writeFileSync(path.join(qa,name+".png"),data);return data;}
 await c("Page.navigate",{url:url+"/?k="+key+"#/"});
 await expect("!!document.querySelector('.home-composer') && document.fonts.status==='loaded'","Home loaded");
 await pause(900);
 return {c,evaluate,expect,shot,close:()=>send("Target.closeTarget",{targetId})};
}
const selectorString=s=>JSON.stringify(s);
const click=async(p,sel)=>p.evaluate("document.querySelector("+selectorString(sel)+").click()");
const navigate=async(p,r)=>p.evaluate("location.hash="+JSON.stringify("#"+r));
const initGeometry=()=>Array.from(document.querySelectorAll(".hero,.home-composer,.home-below,.home-card")).map(e=>{const r=e.getBoundingClientRect();return [e.className,r.x,r.y,r.width,r.height,getComputedStyle(e).color,getComputedStyle(e).backgroundColor]});
try{
 const a=await page(urls[0]),b=await page(urls[1]);
 await b.expect("!!document.querySelector('[data-row=\"/modules\"]')","Modules sidebar present");
 const layoutA=await a.evaluate("("+initGeometry+")()"),layoutB=await b.evaluate("("+initGeometry+")()");
 assert.deepEqual(layoutA,layoutB);pass("old and staged Home geometry & computed colors identical");
 const txtA=await a.evaluate("document.querySelector('.home-page').innerText"),txtB=await b.evaluate("document.querySelector('.home-page').innerText");
 assert.equal(txtA,txtB);pass("Home text identical");
 assert.equal(await b.evaluate("document.querySelectorAll('[data-module-home-slot]').length"),0);pass("default Home unchanged: no custom card");
 await a.c("Page.bringToFront",{});await a.evaluate("document.activeElement?.blur()");await pause(500);const pngA=await a.shot("baseline-home-dark",".main");
 await b.c("Page.bringToFront",{});await b.evaluate("document.activeElement?.blur()");await pause(500);const pngB=await b.shot("staged-home-dark",".main");
 console.log("Home main PNG exact bytes",pngA.equals(pngB));
 await b.shot("staged-home-full-dark");
 await a.close();
 await click(b,"[data-row='/modules']");
 await b.expect("document.querySelectorAll('.modules-card').length===6","real Modules page + six fixture rows");
 await pause(400);await b.shot("modules-dark");
 await b.expect("document.querySelector('.modules-remote')?.innerText.includes('Не підключено')","remote catalog honestly disconnected");
 await b.evaluate("document.querySelector('.modules-remote-head button').click()");
 await b.expect("!!document.querySelector('.modules-remote-body') && document.querySelector('.modules-remote-body').innerText.includes('Підключити GitHub')","explicit remote connect control visible");
 await b.shot("modules-catalog-dark");
 await b.evaluate("document.querySelector('.modules-remote-head button').click()");
 const btn=(id,op)=>"[data-module-id='"+id+"'] [data-module-action='"+op+"']";
 await click(b,btn("hub.telegram","disable"));
 await b.expect("!document.querySelector('[aria-label=\"Чат-бот Telegram\"]')","disable removes Telegram sidebar");
 await b.expect("document.querySelector('.modules-page [role=status]')?.innerText.includes('Перезапустіть')","native restart notice shown");
 await navigate(b,"/telegram/overview");await b.expect("!document.querySelector('[data-telegram-pane]')&&!!document.querySelector('.modules-page .empty')","disabled native route blocked");
 await navigate(b,"/modules");await b.expect("!!document.querySelector('[data-module-id=\"hub.telegram\"] [data-module-action=\"enable\"]')","enable action available");
 await click(b,btn("hub.telegram","enable"));await b.expect("!!document.querySelector('[aria-label=\"Чат-бот Telegram\"]')","enable restores existing nav at startup-enabled state");
 await click(b,btn("hub.model-similarity","disable"));
 await b.expect("!!document.querySelector('[data-module-id=\"hub.model-similarity\"] [data-module-action=\"enable\"]')","similarity disabled");
 await navigate(b,"/models/dubias");await b.expect("!!document.querySelector('.prov-grid')&&!document.querySelector('#dubias-native')","Models catalogue retained, similarity hidden");
 await navigate(b,"/");await b.expect("!!document.querySelector('.home-composer')","back Home");
 await b.evaluate("Array.from(document.querySelectorAll('.strip-btn')).find(e=>e.innerText.includes('Опції')).click()");
 await b.expect("document.body.innerText.includes('Керувати модулями')","Home options show module management when test disabled");
 await b.evaluate("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))");
 await navigate(b,"/modules");await b.expect("!!document.querySelector('[data-module-id=\"local.focus-panel\"] [data-module-action=\"install\"]')","local example offered, not auto-installed");
 await click(b,btn("local.focus-panel","install"));
 await b.expect("!!document.querySelector('[data-row=\"/module/local.focus-panel\"]')","local install immediately adds sidebar");
 assert(posts.some(p=>p.id==="local.focus-panel"&&p.op==="install"&&p.manifestHash===pin&&p.targetVersion===demo.version));pass("explicit local install pins manifest version");
 await navigate(b,"/module/local.focus-panel");await b.expect("!!document.querySelector('.modules-field button[role=switch]')","real declarative panel");
 await click(b,".modules-field button[role=switch]");await b.expect("document.querySelector('.modules-field button[role=switch]').getAttribute('aria-checked')==='true'","local toggle saved from response");
 await b.evaluate("(()=>{const e=document.querySelector('.modules-choice');e.value='fast';e.dispatchEvent(new Event('change',{bubbles:true}));})()");
 await b.expect("document.querySelector('.modules-choice').value==='fast'","local choice selected");
 assert(posts.some(p=>p.op==="setting"&&p.field==="pace"&&p.value==="fast"));pass("setting sent to exact module field");
 await b.shot("local-panel-dark");await navigate(b,"/");
 await b.expect("document.querySelector('[data-module-home-slot]')?.innerText.includes('Швидкий')","opt-in Home displays actually saved value");
 await b.shot("home-local-slot-dark");
 await navigate(b,"/settings");await b.expect("!!document.querySelector('[data-module-settings-slot]')","local settings entry added");
 await navigate(b,"/modules");await b.expect("!!document.querySelector('[data-module-filter=local]')","filter tab present");
 await click(b,"[data-module-filter=local]");await b.expect("document.querySelectorAll('.modules-card').length===1","local filter compact");
 await click(b,"[data-module-filter=all]");
 await b.expect("document.querySelectorAll('.modules-card').length===6","all filter");
 await b.c("Emulation.setDeviceMetricsOverride",{width:760,height:740,deviceScaleFactor:1,mobile:false});
 await pause(250);
 await b.expect("Array.from(document.querySelectorAll('.modules-card,.modules-toolbar')).every(e=>e.scrollWidth<=e.clientWidth+1)","760px no module cards horizontal overflow");
 await b.shot("modules-narrow");
 await b.close();
 theme="warm";language="en";const c=await page(urls[1]);
 await navigate(c,"/modules");await c.expect("document.querySelector('.page-title')?.innerText==='Modules' && document.documentElement.dataset.theme==='warm'","English warm theme");
 await c.shot("modules-warm-en");await c.close();
 assert.equal(errors.length,0,errors.slice(0,3).join("\n"));pass("no unhandled renderer errors");
 console.log(JSON.stringify({checks,profile,qa,posts:posts.length}));
}finally{
 try{await send("Browser.close",{});}catch{}
 await pause(350);if(!closed)child.kill();
 for(const server of servers){server.closeAllConnections?.();server.close();}
}
