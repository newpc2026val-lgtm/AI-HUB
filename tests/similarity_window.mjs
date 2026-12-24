// Test actual Core HTML/JS on Windows in a new disposable, headless Edge profile.
// Only this app page is imaged, never a screen, browser history, or personal profile.
import fs from "node:fs/promises";
import path from "node:path";
import crypto from "node:crypto";
import {spawn} from "node:child_process";
import {fileURLToPath} from "node:url";
import readline from "node:readline";
import {once} from "node:events";
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),".."), tests=path.join(root,"tests");
const live=process.argv.includes("--public-reference"),shots=process.argv.includes("--snap"),thermal=process.argv.includes("--thermal");
const sleep=n=>new Promise(r=>setTimeout(r,n));
const check=(x,msg)=>{if(!x)throw Error(msg)};
async function wait(fn,label,ms=25000){
 const end=Date.now()+ms;while(Date.now()<end){const r=await fn();if(r)return r;await sleep(100)}
 throw Error("Timeout: "+label);
}
const sid=crypto.randomBytes(8).toString("hex"),session=path.join(tests,"session-simui-"+sid),
 profile=path.join(tests,"edge-simui-"+sid),art=path.join(root,"runtime","qa-artifacts");
await fs.mkdir(session);await fs.mkdir(profile);
const env={};for(const k of ["SYSTEMROOT","SystemRoot","WINDIR","SystemDrive","ProgramFiles","ProgramFiles(x86)","PATH","COMSPEC"])
 if(process.env[k])env[k]=process.env[k];
Object.assign(env,{TEMP:profile,TMP:profile,USERPROFILE:profile,LOCALAPPDATA:profile,APPDATA:profile});
let backend,edge,cdp,browser;
async function cleanup(dir,prefix){
 const real=await fs.realpath(dir);
 check(path.dirname(real).toLowerCase()===tests.toLowerCase()&&path.basename(real)===prefix+sid,"test-root safety check");
 check(!(await fs.lstat(real)).isSymbolicLink(),"profile link");await fs.rm(real,{recursive:true,force:true,maxRetries:20,retryDelay:150});
}
function connectPipe(proc){
 const pending=new Map(),events=new Map();let seq=0,session="",buf="";const send=(method,params={},target=session)=>new Promise((res,rej)=>{
   const id=++seq,t=setTimeout(()=>{pending.delete(id);rej(Error("CDP timeout: "+method))},8000);
   pending.set(id,r=>{clearTimeout(t);r.error?rej(Error(r.error.message)):res(r.result)});
   proc.stdio[3].write(JSON.stringify({id,method,params,...(target?{sessionId:target}:{})})+"\0");
 });
 proc.stdio[4].on("data",c=>{buf+=c.toString();for(let n;(n=buf.indexOf("\0"))>=0;){
   const raw=buf.slice(0,n);buf=buf.slice(n+1);if(!raw)continue;const m=JSON.parse(raw);
   if(pending.has(m.id)){pending.get(m.id)(m);pending.delete(m.id)}
   if(m.sessionId===session&&events.has(m.method))events.get(m.method)(m.params).catch(()=>{});
 }});
 return {ready:async()=>{const {targetId}=await send("Target.createTarget",{url:"about:blank"});session=(await send("Target.attachToTarget",{targetId,flatten:true})).sessionId;},
   call:send,on:(event,fn)=>events.set(event,fn),close:()=>{}};
}

try {
 const key=crypto.randomBytes(32).toString("hex");
 backend=spawn(path.join(root,"bin","python.exe"),["-I","-S","-B",path.join(root,"pilot.py"),"--test","simui-"+sid,"--test-stdin","--no-browser"],{cwd:root,env,windowsHide:true,stdio:["pipe","pipe","ignore"]});
 const stream=readline.createInterface({input:backend.stdout});const ready=once(stream,"line");
 backend.stdin.write(key+"\n");const [url]=await ready;check(/^http:\/\/127\.0\.0\.1:\d+\/$/.test(url),"loopback origin");
 const origin=new URL(url).origin;
 const head={"X-Hub-Launch":key,"X-Hub":"pilot","Origin":origin,"Content-Type":"application/json"};
 const ss=await fetch(url+"state",{headers:head});let state=await ss.json();
 for(const op of ["install","enable"]){const res=await fetch(url+"action",{method:"POST",headers:head,body:JSON.stringify({id:thermal?"hub.temperatures":"hub.model-similarity",op,revision:state.revision})});
 check(res.ok,"module "+op);state=await res.json()}
 const edgeExe=path.join(process.env["ProgramFiles(x86)"],"Microsoft","Edge","Application","msedge.exe");
 edge=spawn(edgeExe,["--headless=new","--no-first-run","--no-default-browser-check","--disable-sync","--disable-extensions",
 "--disable-component-update","--disable-background-networking","--disable-default-apps","--disable-domain-reliability","--disable-crash-reporter",
 "--metrics-recording-only","--remote-debugging-pipe",
 "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1","--user-data-dir="+profile,"about:blank"],
 {cwd:profile,windowsHide:true,stdio:["ignore","ignore","ignore","pipe","pipe"]});
 cdp=connectPipe(edge);await cdp.ready();
 await cdp.call("Page.enable");await cdp.call("Runtime.enable");
 await cdp.call("Emulation.setDeviceMetricsOverride",{width:1368,height:884,deviceScaleFactor:1,mobile:false});
 cdp.on("Fetch.requestPaused",async evt=>{
   const u=new URL(evt.request.url);
   if(u.origin!==origin)return cdp.call("Fetch.failRequest",{requestId:evt.requestId,errorReason:"BlockedByClient"});
   const headers=Object.entries(evt.request.headers).filter(([name])=>name.toLowerCase()!=="x-hub-launch").map(([name,value])=>({name,value}));
   headers.push({name:"X-Hub-Launch",value:key});await cdp.call("Fetch.continueRequest",{requestId:evt.requestId,headers});});
 await cdp.call("Fetch.enable",{patterns:[{urlPattern:"*"}]});
 await cdp.call("Page.addScriptToEvaluateOnNewDocument",{source:"Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{window.__testCopy=text}}});"});
 await cdp.call("Page.navigate",{url:url+(thermal?"#hub.temperatures":"#models")});
 async function ev(expression){
 const r=await cdp.call("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});
 if(r.exceptionDetails)throw Error("Page evaluation failed: "+(r.exceptionDetails.exception?.description||r.exceptionDetails.text));return r.result.value;
 }
 if(!thermal){await wait(()=>ev("!!document.querySelector('.du-new')"),"live Models view");
 await ev("document.querySelector('.du-native').scrollIntoView({block:'center'})");}
 async function shot(name){
   if(!shots)return;await sleep(900);
   const r=await cdp.call("Page.captureScreenshot",{format:"png",fromSurface:true,captureBeyondViewport:false});
   const data=Buffer.from(r.data,"base64");
   check(data.length>10000&&data.subarray(1,4).toString()==="PNG","PNG image");
   await fs.mkdir(art,{recursive:true});
   const dest=path.join(art,name+".png");await fs.writeFile(dest,data);console.log("APP_IMAGE "+dest+" "+data.length+" bytes");
 }
 if(thermal){
  await wait(()=>ev("document.querySelectorAll('.thmod-card').length===2"),"live thermal module");
  check(await ev("Array.from(document.querySelectorAll('.thmod-value span')).every(x=>x.textContent==='—')"),"missing sensor cannot invent values");
  check(await ev("document.querySelector('.thmod-status').textContent.includes('Джерело не підключено')"),"missing source communicated");
  await shot("temperatures-readings-dark");
  await ev("document.querySelector('[data-section=settings]').click();document.querySelector('[data-value=F]').click()");
  await wait(()=>ev("document.querySelector('[data-value=F]')?.getAttribute('aria-pressed')==='true'&&document.querySelector('.thmod-save')?.textContent==='Збережено'"),"Fahrenheit persisted ack");
  await ev("document.querySelector('[data-value=hide]').click()");
  await wait(()=>ev("document.querySelector('[data-value=hide]')?.getAttribute('aria-pressed')==='true'&&document.querySelector('.thmod-save')?.textContent==='Збережено'"),"graph hidden");
  await ev("document.documentElement.dataset.theme='light';document.documentElement.dataset.accent='teal'");
  await shot("temperatures-settings-light");
  const committed=await (await fetch(url+"state",{headers:head})).json();
  check(committed.items.find(x=>x.id==='hub.temperatures').settings.unit==='F',"actual registry persisted");
  await cdp.call("Page.reload");
  await wait(()=>ev("document.querySelectorAll('.thmod-card').length===2"),"restored after reload");
  check(await ev("document.querySelector('.thmod-value small').textContent==='°F'&&!document.querySelector('.thmod-chart')"),"previous selections after reload");
  await cdp.call("Emulation.setDeviceMetricsOverride",{width:680,height:840,deviceScaleFactor:1.25,mobile:false});
  check(await ev("document.body.scrollWidth<=innerWidth"),"thermal compact layout overflow");
  console.log("Thermal route: two honest unavailable readings; saved settings and restored after reload, no sensors or elevation. PASS");
 }else if(live){
  await ev("document.querySelector('.du-new').click()");
  await wait(()=>ev("document.querySelectorAll('.du-sample').length===3"),"three real prompts",40000);
  const dims=await ev("(()=>{const q=document.querySelector('.du-samples');return {count:q.children.length,cols:getComputedStyle(q).gridTemplateColumns,overflow:document.body.scrollWidth>innerWidth}})()");
  check(!dims.overflow&&dims.cols.split(" ").length===3,"three-column layout");await shot("similarity-three-dark");
  await ev("document.querySelector('.du-copy').click()");
  check(await ev("window.__testCopy === document.querySelector('.du-preview').textContent"),"copy includes full prompt");
  await ev("document.querySelector('.du-expand').click()");
  check(await ev("document.querySelector('.du-expand').getAttribute('aria-expanded')==='true'"),"expand");
  await ev("document.querySelector('.du-expand').click(); const m=document.querySelector('.du-mode input[value=\"1\"]');m.click(); document.querySelector('.du-new').click()");
  await wait(()=>ev("document.querySelectorAll('.du-sample').length===1"),"one real prompt");
  await ev("document.documentElement.dataset.theme='light';document.documentElement.dataset.accent='teal';document.querySelector('.du-native').scrollIntoView({block:'center'})");
  await shot("similarity-one-light");
  // Fabricated numbers stay in private local endpoint, not a model or account.
  await ev("(()=>{const a=document.querySelector('.du-sample textarea'),s=document.querySelector('.du-count').textContent,n=Number(s.split('/').at(-1).trim());a.value=Array.from({length:n},(_,i)=>String(1+((i*137+83)%355))).join(', ');a.dispatchEvent(new Event('input'));document.querySelector('.du-verify').click()})()");
  await wait(()=>ev("!!document.querySelector('.du-result')"),"local score result",50000);
  check(await ev("!document.querySelector('.du-score')"),"single mode no invented percentages");
  const mark=await ev("document.querySelector('.du-result-head > span').textContent");console.log("OFFICIAL RESULT UI: "+mark);
  await cdp.call("Emulation.setDeviceMetricsOverride",{width:680,height:840,deviceScaleFactor:1.25,mobile:false});
  check(await ev("document.body.scrollWidth<=innerWidth"),"compact view overflow");
 }else{check(await ev("document.querySelectorAll('.du-mode input').length===2"),"mode choices");await shot("similarity-ready-dark")}
 if(!thermal)console.log("Models route: installed, enabled, authenticated assets; app-only isolated headless Edge. PASS"); 
} finally{
 if(cdp){try{await cdp.call("Browser.close",{},"")}catch{};try{cdp.close()}catch{}}
 if(edge&&edge.exitCode===null){await Promise.race([once(edge,"exit"),sleep(3500)]);if(edge.exitCode===null)edge.kill()}
 if(backend){backend.stdin.end();if(backend.exitCode===null){await Promise.race([once(backend,"exit"),sleep(4500)]);if(backend.exitCode===null)backend.kill()}}
 await cleanup(profile,"edge-simui-");await cleanup(session,"session-simui-");
}
