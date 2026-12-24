// Offline 7.5.0 regression: actual Rebuilt UI in separate headless Edge profiles.
// Static program assets only; no user profile, API keys, CLI, native sensors or provider calls.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import http from 'node:http';
import {spawn} from 'node:child_process';
import * as assert from 'node:assert/strict';
const work=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const baseline=path.resolve(work,'../../..');
assert.equal(path.basename(baseline),'AI Sync Hub Rebuilt');
assert.equal(path.basename(work),'work');
assert.equal(path.basename(path.dirname(work)),'7.5.0');
const args=new Set(process.argv.slice(2)), showcase=args.has('--showcase'), onlyBaseline=args.has('--baseline-only'), shots=args.has('--screenshots');
const exe='C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
assert.ok(fs.existsSync(exe),'Installed Edge unavailable');
const delay=ms=>new Promise(r=>setTimeout(r,ms));
const assets=path.join(work,'tests','artifacts');
fs.mkdirSync(assets,{recursive:true});
assert.equal(fs.realpathSync(assets).toLowerCase(),assets.toLowerCase());
const temp=fs.mkdtempSync(path.join(assets,'module-parity-'));
const manifest = [
 ['hub.temperatures','Temperatures','Температури',['/desktop/thermal','/desktop/thermal/settings']],
 ['hub.mistralember','MistralEmber','MistralEmber',['/mistralember/home','/mistralember/models','/mistralember/prompts','/mistralember/activity','/mistralember/settings']],
 ['hub.telegram','Telegram Chatbot','Чат-бот Telegram',['/telegram/overview','/telegram/moderation','/telegram/settings']],
 ['hub.skyline','Skyline','Skyline',['/sky/control','/sky/browser','/sky/memory','/sky/options']],
 ['hub.model-similarity','Model similarity','Тест схожості моделі',['/models/dubias']],
];
const descriptions={"hub.temperatures":{"uk":"Наявні показники CPU/GPU, панелі та налаштування.","en":"Existing CPU/GPU readings, panels and settings."},"hub.telegram":{"uk":"Наявні панелі огляду, модерації та налаштувань.","en":"Existing overview, moderation and settings panels."},"hub.mistralember":{"uk":"Наявна інтеграція MistralEmber з її моделями та налаштуваннями.","en":"Existing MistralEmber integration, models and settings."},"hub.skyline":{"uk":"Наявні інструменти керування, браузера і пам’яті.","en":"Existing control, browser and memory tools."},"hub.model-similarity":{"uk":"Наявний тест у нижній частині сторінки «Моделі».","en":"Existing test at the end of the Models page."}};
const moduleRows=manifest.map(([id,en,uk,routes])=>({id,source:'builtin',enabled:true,installed:true,effectiveEnabled:true,actions:['disable'],title:{uk,en},description:descriptions[id],routes,settings:{},version:'1.0.0',installedVersion:'1.0.0',manifestHash:'qa-fixture',availableVersions:['1.0.0'],updateAvailable:false,permissions:[]}));
const fixtures = (lang) => {
  const state={revision:1,modules:structuredClone(moduleRows)};
  const data={version:"7.4.13", settings:{theme:"dark",language:lang,accent:"mono"}, llm:{arena_models:[]}, exec:{running:[],queued:[]}, extension:{}, tunnel:{url:""},bridge:{},questions:[], chats:[{id:"qa-chat",name:"Synthetic chat",engine:{provider:"arena-agent"},arena:{},folder_names:[],agent_seen_ago:null}],sounds:[],selectable_folders:[],approvals:[]};
  return '<script>('+mock.toString()+')('+JSON.stringify({lang,state,data})+')</script>';
};
function mock({lang,state,data}) {
  localStorage.clear();sessionStorage.clear();
  localStorage.setItem('hub5:lang',lang);
  localStorage.setItem('hub5:orbit:cinema:1','true');
  localStorage.setItem('hub5:theme54','"dark"');
  document.documentElement.dataset.desktopThermal='1';
  addEventListener('DOMContentLoaded',()=>{document.documentElement.dataset.desktopThermal='1'});
  const audit=window.qa={calls:[],errors:[],blocked:[],state};
  addEventListener('error',e=>audit.errors.push(String(e.message)));
  addEventListener('unhandledrejection',e=>audit.errors.push(String(e.reason)));
  window.EventSource=class{close(){}};
  window.open=()=>{audit.blocked.push('window.open');return null};
  window.fetch=async(raw,opts={})=>{
    const url=new URL(String(raw),location.href);
    const method=String(opts.method||'GET').toUpperCase(),route=url.pathname;
    audit.calls.push([method,route]);
    const res=(obj,status=200)=>new Response(JSON.stringify(obj),{status,headers:{'Content-Type':'application/json'}});
    if(url.origin!==location.origin){audit.blocked.push('external fetch');return res({detail:'offline fixture'},403)}
    if(route==='/api/v5/events'){
      const body=new ReadableStream({start(ctrl){opts.signal?.addEventListener('abort',()=>ctrl.close(),{once:true})}});
      return new Response(body,{headers:{'Content-Type':'text/event-stream'}})
    }
    if(route==='/api/modules'){
      if(method==='GET')return res(state);
      if(method==='POST'){
        const body=JSON.parse(opts.body||'{}');
        const id=body.id||body.moduleId||body.module_id||body.module, action=body.action||body.op;
        const m=state.modules.find(x=>x.id===id);
        if(!m||!['enable','disable','install','uninstall'].includes(action))return res({detail:'unknown QA action',state},400);
        if(action==='disable'){m.enabled=false;m.effectiveEnabled=false;m.actions=['enable'];}
        if(action==='enable'){m.enabled=true;m.effectiveEnabled=true;m.actions=['disable'];}
        if(action==='uninstall'){m.enabled=false;m.installed=false;}
        if(action==='install'){m.enabled=true;m.installed=true;}
        state.revision++;
        return res({...state,ok:true,snapshot:state,state});
      }
    }
    if(route==='/api/v5/connectors/refresh'&&method==='POST')return res({ok:true,command:'synthetic'});
    if(method!=='GET'){audit.blocked.push(method+' '+route);return res({detail:'QA forbids writes outside module fixture'},403)}
    if(route==='/api/v5/ui/state')return res({...data,modules:state.modules,moduleRegistry:state,module_registry:state});
    if(route==='/api/v5/ui/build')return res({build:'fixture',code:'fixture'});
    if(route==='/api/v5/models')return res({providers:[{id:'arena',name:'Arena QA',site:'https://example.invalid',logged:false,guest:false}]});
    if(route==='/api/wb/overview')return res({present:false,account:{},checkin:{}});
    if(route==='/api/wb/billing')return res({account:{},credits:{},checkin:{}});
    if(route==='/api/wb/models')return res({models:[],catalog:[],cli:{found:false},gateway:{configured:false}});
    return res({items:[],selected:[],pc:[],arena:[],rooms:[],messages:[],steps:[],contacts:[],events:[],tests:[],logs:[],providers:[],files:[],history:[],tools:[],sides:[],turns:[],arena_models:[],chats:[],skills:[],models:[],connectors:[],experts:[],data:[],id:'qa-chat',name:'Synthetic chat',chat:data.chats[0]});
  };
}
const mime={'.js':'text/javascript;charset=utf-8','.css':'text/css;charset=utf-8','.html':'text/html;charset=utf-8','.svg':'image/svg+xml','.png':'image/png','.ico':'image/x-icon','.woff2':'font/woff2','.woff':'font/woff','.ttf':'font/ttf','.json':'application/json'};
let checks=0;
const chk=(x,n)=>{assert.ok(x,n);checks++};
async function until(fn,label,ms=12000){
 const end=Date.now()+ms; let val;
 while(Date.now()<end){val=await fn();if(val)return val;await delay(70)}
 throw Error('Timeout: '+label+'; last='+JSON.stringify(val))
}
async function fixtureServer(root,lang){
 const ui=fs.realpathSync(path.join(root,'_system','ui')),errors=[],calls=[];
 const server=http.createServer((req,res)=>{
  const p=new URL(req.url,'http://localhost').pathname;calls.push(p);
  try{
   if(p==='/'||p==='/ui/'||p==='/ui/index.html'){
    let html=fs.readFileSync(path.join(ui,'index.html'),'utf8').replaceAll('__BUILD__','fixture');
    html=html.replace('<head>','<head>'+fixtures(lang));
    res.writeHead(200,{'Content-Type':mime['.html'],'Cache-Control':'no-store','Content-Security-Policy':"connect-src 'self' data: blob:; img-src 'self' data: blob:; font-src 'self' data:; form-action 'none'; frame-src 'none'; object-src 'none'"});
    return res.end(html)
   }
   const name=decodeURIComponent(p).replace(/^\/ui\//,'');
   if(!p.startsWith('/ui/')||!mime[path.extname(name)]||!name||name.split(/[\\/]/).includes('..'))throw Error('not a static asset');
   const file=fs.realpathSync(path.join(ui,name));
   if(!file.toLowerCase().startsWith((ui+path.sep).toLowerCase()))throw Error('asset outside UI');
   res.writeHead(200,{'Content-Type':mime[path.extname(file)],'Cache-Control':'no-store'});
   res.end(fs.readFileSync(file));
  }catch(e){if(p!=='/favicon.ico')errors.push(p);res.writeHead(404);res.end()}
 });
 await new Promise((r,j)=>{server.on('error',j);server.listen(0,'127.0.0.1',r)});
 return {server,url:'http://127.0.0.1:'+server.address().port,calls,errors};
}
async function connectCDP(profile, server, name, width=1360,height=880) {
 const args=['--headless=new','--remote-debugging-port=0','--remote-debugging-address=127.0.0.1','--user-data-dir='+profile,'--no-first-run','--no-default-browser-check','--disable-background-networking','--disable-component-update','--disable-sync','--disable-extensions','--disable-gpu','--disable-features=OptimizationGuideModelDownloading,MediaRouter','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--window-size='+width+','+height,'about:blank'];
 const proc=spawn(exe,args,{windowsHide:true,stdio:'ignore'});
 let socket;
 try{
  const port=await until(()=>{try{return fs.readFileSync(path.join(profile,'DevToolsActivePort'),'utf8').split(/\r?\n/)[0]}catch{return null}},name+' CDP port');
  const page=await until(async()=>{try{return(await(await fetch('http://127.0.0.1:'+port+'/json/list')).json()).find(x=>x.type==='page')}catch{return null}},name+' page');
  socket=new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((r,j)=>{socket.onopen=r;socket.onerror=j});
  let id=0;const pending=new Map(), external=[];
  const rpc=(method,params={})=>new Promise((r,j)=>{
    const seq=++id;let tm=setTimeout(()=>{pending.delete(seq);j(Error('CDP '+method+' timeout'))},12000);
    pending.set(seq,[r,j,tm]);socket.send(JSON.stringify({id:seq,method,params}));
  });
  socket.onmessage=({data})=>{
    const m=JSON.parse(data);
    if(m.id){const k=pending.get(m.id);if(!k)return;pending.delete(m.id);clearTimeout(k[2]);m.error?k[1](Error(m.error.message)):k[0](m.result);return}
    if(m.method==='Fetch.requestPaused'){
      const {requestId,request}=m.params;
      let ok=false;try{const u=new URL(request.url);ok=u.origin===server.url||['data:','blob:','about:'].includes(u.protocol)}catch{}
      if(!ok)external.push(new URL(request.url).protocol);
      rpc(ok?'Fetch.continueRequest':'Fetch.failRequest',ok?{requestId}:{requestId,errorReason:'BlockedByClient'}).catch(()=>{});
    }
  };
  const js=async(expression)=>{
   const r=await rpc('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true,userGesture:true});
   if(r.exceptionDetails)throw Error('JS exception '+JSON.stringify(r.exceptionDetails));
   return r.result.value
  };
  await rpc('Runtime.enable');await rpc('Page.enable');await rpc('Fetch.enable',{patterns:[{urlPattern:'*'}]});
  await rpc('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false});
  await rpc('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]});
  await rpc('Page.navigate',{url:server.url+'/?k=synthetic-only#/'});
  await until(()=>js('!!document.querySelector(".home-composer textarea")'),name+' Home');
  return {rpc,js,external,close:async()=>{
    try{await rpc('Browser.close')}catch{};try{socket.close()}catch{}
    await Promise.race([new Promise(r=>proc.once('exit',r)),delay(2500)]);
    if(proc.exitCode===null)proc.kill();
  }};
 }catch(e){if(socket)socket.close();if(proc.exitCode===null)proc.kill();throw e}
}
const routines=[
 ['/', '.home-composer textarea'],
 ['/models','.prov-grid .prov-card'],
 ['/models/dubias','#dubias-native'],
 ['/rooms','.rooms-page'],
 ['/settings','.set-card'],
 ['/chat/qa-chat','.messages'],
 ['/wb','.page-title'],
 ['/wb/models','.page-title'],
 ['/desktop/thermal','[data-desktop-pane="thermal"]'],
 ['/desktop/thermal/settings','.page'],
 ...manifest[1][3].map(p=>[p,'[data-ember-panel="'+p.split('/').at(-1)+'"]']),
 ...manifest[2][3].map(p=>[p,'[data-telegram-pane="'+p.split('/').at(-1)+'"]']),
 ...manifest[3][3].map(p=>[p,'[data-compass-pane="'+p.split('/').at(-1)+'"]']),
 ['/telegram/rules','[data-telegram-pane="rules"]'], ['/memory','[data-compass-pane="memory"]'], ['/control','[data-compass-pane="control"]']
];
const query=s=>'!!document.querySelector('+JSON.stringify(s)+')';
const normal = String.raw`(()=>{
 const main=document.querySelector('main');
 const normalize=s=>String(s||'').replace(/\s+/g,' ').trim();
 const rects=[...main.querySelectorAll('.home-composer, .home-card, .prov-grid, .prov-card, .du-native, .set-card, .rooms-page, .messages, .me-slot, .page-head')].map(e=>{
   const b=e.getBoundingClientRect(),s=getComputedStyle(e);
   return [e.classList[0],Math.round(b.width*10)/10,Math.round(b.height*10)/10, s.backgroundColor,s.color,s.borderRadius,s.fontSize,s.display]
 });
 return {text:normalize(main.innerText),controls:[...main.querySelectorAll('button,input,textarea,select')].map(e=>[e.tagName,e.type||'',normalize(e.getAttribute('aria-label')||e.innerText||e.placeholder),!!e.disabled]),rects};
})()`;
async function nav(c,route,sel){
 await c.js('location.hash='+JSON.stringify(route));
 await until(()=>c.js(query(sel)),route+' '+sel);
 await delay(290);
}
async function snapshot(c,label){
 const sig=await c.js(normal);
 chk(sig&&Array.isArray(sig.controls),label+' stable main signature');
 return sig;
}
function same(a,b,label){
 try{assert.deepEqual(b,a);checks++}catch(e){
  // Avoid printing fixture key/text; cite only first divergent category.
  const fields=Object.keys(a).filter(k=>JSON.stringify(a[k])!==JSON.stringify(b[k]));
  throw Error('Visual/functional parity divergence '+label+' : '+fields.join(', '))
 }
}
async function runOne(root,lang,name,expected){
 const server=await fixtureServer(root,lang);let c;
 try{
  c=await connectCDP(path.join(temp,name),server,name);
  await c.js('document.fonts.ready.then(()=>true)');
  const captures={};
  // Real entry point: click old nav first, test baseline order with only Modules excluded.
  const sidebar=()=>c.js('Array.from(document.querySelectorAll(".hub-nav > [data-row], .hub-nav > .me-section > [data-row]")).map(x=>x.dataset.row).filter(x=>x!=="/modules")');
  captures.sidebar=await sidebar(); chk(captures.sidebar.includes('/models')&&captures.sidebar.includes('/desktop/thermal'),name+' old sidebar');
  if(expected)same(expected.sidebar,captures.sidebar,name+' unchanged navigation order');
  if(showcase){
    await c.js('document.querySelector(\'[data-row="/modules"]\').click()');
    await until(()=>c.js('document.querySelectorAll(".modules-card").length===5'),name+' five real builtin cards');
    await delay(350);
    const png=await c.rpc('Page.captureScreenshot',{format:'png',fromSurface:true,captureBeyondViewport:false});
    fs.writeFileSync(path.join(assets,'stage-uk-modules-clean.png'),Buffer.from(png.data,'base64'));
    console.log('PASS clean stage Modules render; synthetic public registry description only');return captures;
  }
  await c.js('document.querySelector(".home-composer textarea").value="Synthetic unsent draft";document.querySelector(".home-composer textarea").dispatchEvent(new Event("input",{bubbles:true}))');
  await c.js('document.querySelector(\'[data-row="/models"]\').click()');
  await until(()=>c.js(query('.prov-grid .prov-card')),name+' real sidebar Models click');
  await c.js('document.querySelector(\'[data-row="/"]\').click()');
  await until(()=>c.js(query('.home-composer textarea')),name+' real sidebar Home click');
  chk(await c.js('document.querySelector(".home-composer textarea").value')==='Synthetic unsent draft',name+' draft preserved');
  await c.js('document.querySelector(".home-composer textarea").value="";document.querySelector(".home-composer textarea").dispatchEvent(new Event("input",{bubbles:true}))');
  for(const [route,sel] of routines){
    await nav(c,route,sel);
    if(route.startsWith('/wb'))await until(()=>c.js('document.querySelector("main .page-title")?.textContent==="WorkBuddy"'),route+' WorkBuddy heading');
    captures[route]=await snapshot(c,name+' '+route);
    if(expected)same(expected[route],captures[route],name+' '+route);
    if(shots&&['/','/models','/wb/models'].includes(route)){
      const png=await c.rpc('Page.captureScreenshot',{format:'png',fromSurface:true,captureBeyondViewport:false});
      fs.writeFileSync(path.join(assets,name+'-'+(route==='/'?'home':route.replaceAll('/','-').slice(1))+'.png'),Buffer.from(png.data,'base64'));
    }
  }
  if(expected){
    await c.js('document.querySelector(\'[data-row="/modules"]\').click()');
    await until(()=>c.js(query('.modules-page')),name+' new Modules navigation');
    for(const [id,,,routes] of manifest){
      const selector='[data-module-id="'+id+'"]';
      const action=selector+' button[data-module-action="disable"]';
      await until(()=>c.js(query(action)),id+' disable action');
      await c.js('document.querySelector('+JSON.stringify(action)+').click()');
      await until(()=>c.js('!window.qa.state.modules.find(x=>x.id==='+JSON.stringify(id)+').enabled'),id+' fixture received disable');
      const navId=({'hub.temperatures':'/desktop/thermal','hub.mistralember':'mistralember','hub.telegram':'/telegram','hub.skyline':'/sky'})[id];
      if(navId)chk(await c.js('!Array.from(document.querySelectorAll(".hub-nav [data-row]")).some(x=>x.dataset.row==='+JSON.stringify(navId)+')'),id+' sidebar hidden');
      // Core pages remain, disabled module cannot mount even via a deep link.
      for(const route of routes){
        await c.js('location.hash='+JSON.stringify(route));await delay(500);
        const mounted=await c.js('!!document.querySelector(' + JSON.stringify(id==='hub.model-similarity'?'#dubias-native':id==='hub.temperatures'?'[data-desktop-pane],[data-thermal-settings]':id==='hub.mistralember'?'[data-ember-panel]':id==='hub.telegram'?'[data-telegram-pane]':'[data-compass-pane]') + ')');
        chk(!mounted,id+' blocked deep route '+route);
        if(id==='hub.model-similarity')chk(await c.js(query('.prov-grid')),id+' base Models catalog preserved');
      }
      for(const [route,sel] of routines.slice(0,1).concat(routines.slice(3,8)))await nav(c,route,sel);
      chk(await c.js(query('.page-title')),id+' WorkBuddy remains available');
      await nav(c,'/modules','.modules-page');
      const enable=selector+' button[data-module-action="enable"]';
      await until(()=>c.js(query(enable)),id+' enable action');
      await c.js('document.querySelector('+JSON.stringify(enable)+').click()');
      await until(()=>c.js('window.qa.state.modules.find(x=>x.id==='+JSON.stringify(id)+').enabled'),id+' enabled again');
      await nav(c,routes[0],routines.find(r=>r[0]===routes[0])[1]);
      await nav(c,'/modules','.modules-page');
      checks++;
    }
    const requests=await c.js('window.qa.calls');
    chk(requests.some(([m,p])=>m==='GET'&&p==='/api/modules'),name+' actual module GET');
    chk(requests.filter(([m,p])=>m==='POST'&&p==='/api/modules').length===manifest.length*2,name+' exact 10 explicit actions');
    if(shots){
      const png=await c.rpc('Page.captureScreenshot',{format:'png',fromSurface:true,captureBeyondViewport:false});
      fs.writeFileSync(path.join(assets,name+'-modules.png'),Buffer.from(png.data,'base64'));
    }
  }
  const audit=await c.js('({errors:qa.errors,blocked:qa.blocked})');
  // Network denials identify attempted unexpected third-party calls; no silent pass.
  chk(!audit.errors.length,name+' no uncaught JS errors '+JSON.stringify(audit.errors));
  chk(!audit.blocked.length,name+' no unsolicited writes or external fetch '+JSON.stringify(audit.blocked));
  chk(!c.external.length,name+' no external renderer requests');
  console.log('PASS',name,', '+routines.length+' actual route fixtures');
  return captures;
 }finally{if(c)await c.close();await new Promise(r=>server.server.close(r))}
}
try{
 if(showcase){await runOne(work,'uk','stage-showcase');}else for(const lang of ['uk','en']){
   const base=await runOne(baseline,lang,'baseline-'+lang);
   if(!onlyBaseline)await runOne(work,lang,'stage-'+lang,base);
 }
 console.log('PASS '+checks+' isolated actual-renderer checks on Windows. Enabled default UI parity and explicit module gating; no live native/provider verification.');
}finally{
 // Delete only this test-owned, verified ephemeral Edge profile root. Keep opt-in PNGs.
 if(fs.existsSync(temp)&&fs.realpathSync(temp).toLowerCase()===temp.toLowerCase()&&path.dirname(temp)===assets&&path.basename(temp).startsWith('module-parity-')){
  for(let i=0;i<12;i++){try{fs.rmSync(temp,{recursive:true,force:true});break}catch(e){if(i===11)throw e;await delay(250)}}
 }
}
