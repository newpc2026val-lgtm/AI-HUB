/* Synthetic UI contract fixture only. Imports no SDK and never leaves the page. */
const testHarness=(()=>{
 let prefs={theme:"dark",accent:"blue",language:"uk"};
 const shellState=()=>({core:"0.3.0",order:[],items:[],revision:1,issues:[],preferences:prefs});
 const events=[], logs=[], records=new Map();let mode="synthetic",on=false,chosen=null,serial=0,lag=null,lost=false;
 const savedDrafts=new Map();let older=true,readGrant=null,lastSid=null,projectInfo={state:"not-requested"};let workspace=null,oauth={integrationID:"",methods:[],attempt:null,connectedCount:0};
 let home="Чернетка з Головної",taken=0;const acks=[];globalThis.hubHome={takeDraft(){taken++;const v=home;home="";return v},ackDraft(x){acks.push(x)}};
 const duplicate="shared";const catalog={providers:[{id:"alpha",name:"Alpha",activation:"enabled"},{id:"beta",name:"Beta",activation:"enabled"}],
  models:[{id:"echo-test",providerID:"alpha",name:"Echo",enabled:true,variants:["economy","standard"]},{id:duplicate,providerID:"alpha",name:"Shared A",enabled:true},
  {id:duplicate,providerID:"beta",name:"Shared B",enabled:true}],agents:[{id:"plan",name:"Plan",mode:"primary",description:"Roadmap inspection"},{id:"build",name:"Build",mode:"subagent",hidden:true,description:"Build support"}],
  commands:[{name:"init"}],skills:[{name:"manual"}],mcp:[],integrations:Array.from({length:95},(_,i)=>({id:"integration-"+i,name:"Integration "+i}))};
 function add(id,title,model){records.set(id,{id,title,model,status:"idle",messages:[],pending:[],queue:[],active:false});return id}
 function snapshot(){
  const online=on,real=mode==="opencode-offline";
  return {sessionPage:{hasMore:mode==="opencode-workspace"&&older,loaded:records.size,limitReached:false},project:projectInfo,readGrant,engine:mode,api:"1",contract:"2.6.7",connected:on,status:online?"ready":"disconnected",reconnects:0,
   catalog:online?(mode==="opencode-workspace"?{...catalog,models:catalog.models.map(m=>({...m,readyForHub:true}))}:catalog):{providers:[],models:[]},workspace,connection:structuredClone(oauth),capabilities:{canChooseReadFile:online&&mode==="opencode-workspace",canAllowTools:online&&(mode==="synthetic"||records.get(chosen)?.toolPolicy==="chosen-file"),canOAuth:online&&!real,canChooseWorkspace:!online,canPrompt:online&&!real,canCreate:online&&!real,canManageSessions:online&&!real,discover:online},
   discovery:{workspace:real?"isolated":"synthetic",state:on?"ready":"disconnected",errors:{}},
   sessions:[...records.values()].map(({title,id,model,status})=>({id,title,model,status})),selected:chosen,current:records.get(chosen)||null}
 }
 const response=(data,ok=true)=>({ok,json:async()=>structuredClone(data)});
 async function route(path,o){
  if(path==="/state")return response(shellState());
  if(path==="/action"){const e=JSON.parse(o.body);if(e.op==="preferences"){prefs=e.preferences;return response(shellState())}throw Error("unexpected shell action")}
  if(path==="/ready")return response({});
  if(path!=="/engine")throw Error("Unrecognized fixture path");
  const req=JSON.parse(o.body);if(req.op!=="state")events.push(req);
  switch(req.op){
   case "state":break;
   case "readDraft":{
    if(!req.sid)return response({selected:lastSid});
    const d=savedDrafts.get(req.sid)||{text:"",files:[],copies:{}};
    if(req.fileId)return response({copy64:d.copies[req.fileId]});
    return response({text:d.text,files:d.files.map(f=>({...f,stored:Object.hasOwn(d.copies,f.id)}))});
   }
   case "saveDraft":{
    let d=savedDrafts.get(req.sid)||{text:"",files:[],copies:{}};
    if(req.kind==="copy"){if(!req.confirm)return response({},false);d.copies[req.fileId]=req.copy64}
    else {d.text=req.text;d.files=req.files}
    savedDrafts.set(req.sid,d);return response({saved:true});
   }
   case "rememberSession":lastSid=req.sid;return response({saved:true});
   case "loadMoreSessions":if(!older||req.workspaceId!==workspace.id)return response({},false);older=false;add("old-42","Давніший план",{id:"shared",providerID:"beta"});break;
   case "chooseReadFile":if(!req.confirm||req.workspaceId!==workspace?.id)return response({},false);readGrant={id:"demo-one-file",label:"demo.md"};break;
   case "reply":{const r=records.get(req.sid);if(req.decision==="once"&&(!req.confirm||req.workspaceId!==workspace?.id||!r.pending?.[0]?.canAllowOnce))return response({},false);r.pending=[];break}
   case "revokeReadFile":if(!req.confirm||req.workspaceId!==workspace?.id)return response({},false);records.get(req.sid).toolPolicy="none";break;
   case "chooseWorkspace":workspace={id:"test-selection",label:"Demo workspace"};break;
   case "connectionMethods":
    oauth={integrationID:req.integrationID,methods:[{id:"device",type:"oauth",label:"Device flow",canBegin:true}],attempt:null,connectedCount:0};break;
   case "beginOAuth":
    if(req.confirm!==true||req.methodID!=="device")return response({error:"confirmation"},false);
    oauth.attempt={status:"pending",host:"example.invalid",instructions:"Synthetic status only.",canOpen:true,simulation:mode==="synthetic"};break;
   case "openOAuth":if(req.confirm!==true)return response({error:"confirmation"},false);break;
   case "pollOAuth":oauth.attempt.status="complete";oauth.connectedCount=1;break;
   case "cancelOAuth":oauth.attempt.status="cancelled";break;
   case "connect":
    on=true;mode=req.engine;records.clear();chosen=null;
    if(mode==="synthetic"){
     chosen=add("s1","Огляд модуля",{id:"echo-test",providerID:"alpha"});
     add("s2","План для чату",{id:duplicate,providerID:"beta"});
    }else if(mode==="opencode-workspace"){
     lastSid=add("returning-session","Повернення",{id:duplicate,providerID:"beta"});
     savedDrafts.set(lastSid,{text:"Локальна чернетка з минулого запуску",files:[{id:"remembered",name:"my-demo.md",size:14}],copies:{}});
    }
    break;
   case "create":chosen=add("new"+(++serial),req.title,req.model);if(req.agent)records.get(chosen).agent=req.agent;if(req.confirmTools&&req.readGrantId===readGrant?.id)Object.assign(records.get(chosen),{toolPolicy:"chosen-file",readFileLabel:readGrant.label});break;
   case "sessionDiff":Object.assign(records.get(req.sid),{filesState:"ready",files:[{file:"modules/demo.txt",additions:2,deletions:1,status:"modified"}]});break;
   case "projectInfo":projectInfo={state:"ready",name:"Demo workspace",registered:true,vcs:"git",worktrees:["demo-branch"]};break;
   case "switchModel":records.get(req.sid).model=req.model;break;
   case "switchAgent":records.get(req.sid).agent=req.agent;break;
   case "rename":records.get(req.sid).title=req.title;break;
   case "select":chosen=req.sid;break;
   case "disconnect":on=false;records.clear();chosen=null;break;
   case "discover":break;
   case "prompt":{
    if(lag){const gate=lag;lag=null;await gate}
    if(mode==="opencode-workspace"&&req.confirm!==true)return response({error:"confirmation"},false);
    const row=records.get(chosen);
    const canned=req.text==="/format";
    const answer=canned?{type:"assistant",text:"План підготовлено. Нижче фрагмент і дворядкова зміна.\n~~~js\nconst modules = hub.modules.filter(m => m.enabled);\n~~~\n~~~diff\n@@ modules @@\n-  enabled: false\n+  enabled: true\n~~~",parts:[{type:"tool",label:"Read",status:"completed"}]}:{type:"assistant",text:"Тестова відповідь · "+req.text};
    row.messages.push({type:"user",text:req.text},answer);row.status="succeeded";
    if(lost){lost=false;return response({error:"timeout"},false)}
    break;
   }
   default:throw Error("Unsupported fixture operation: "+req.op);
  }
  return response(snapshot());
 }
 return {events,logs,route,waitFor(p){lag=p},loseAck(){lost=true},countTaken:()=>taken,homeAcks:()=>acks.slice(),setHome:x=>home=x,hasHome:()=>!!home,snapshot,
    longHistory(){const r=records.get(chosen);r.messages=Array.from({length:1200},(_,i)=>({type:i%2===0?"user":"assistant",text:"Повідомлення "+i+" · Довга історія"}));r.status="succeeded"},
    changeStatus(){records.get(chosen).status="ack"},
    requestRead(allow=true){records.get(chosen).pending=[{id:"file-read-1",action:allow?"read":"write",resources:[allow?"demo.md":"other.md"],canAllowOnce:allow}]}};
})();
globalThis.fetch=testHarness.route;

window.addEventListener("load",async()=>{
 const pass=[],record=(ok,k)=>{if(!ok)throw Error(k);pass.push(k)};
 async function wait(k,fn){for(let i=0;i<150;i++){const v=fn();if(v)return v;await new Promise(r=>setTimeout(r,16))}throw Error(k)}
 const one=(s,base=document)=>base.querySelector(s);
 const button=(s,base=document)=>Array.from(base.querySelectorAll("button")).find(e=>e.textContent.trim()===s);
 const click=async(s,base=document)=>{const b=await wait("button: "+s,()=>button(s,base));if(b.disabled)throw Error("disabled: "+s);b.click();await Promise.resolve()};
 const value=(e,v)=>{e.value=v;e.dispatchEvent(new Event(e.tagName==="SELECT"?"change":"input",{bubbles:true}))};
 const current=(q)=>one("main "+q),box=()=>current("textarea");
 const engineCall=(op)=>testHarness.events.filter(e=>e.op===op);
 const nextButton=async(s,base=document)=>{const e=await wait("visible: "+s,()=>button(s,base));return e};
 const dialog=one("dialog");
 try{
  await wait("shell",()=>button("Підключити імітатор",one("main")));
  record(!engineCall("connect").length,"no automatic engine launch");
  await click("Підключити імітатор",one("main"));
  await wait("session",()=>box());
  record(box().value==="Чернетка з Головної","home draft transferred, not sent");
  record(!engineCall("prompt").length,"draft does not send");
  await click("Параметри сесії",one("main"));await click("Змінені файли",dialog);
  record(dialog.innerText.includes("ще не запитували")&&!engineCall("sessionDiff").length,"opening change view does not inspect workspace contents");
  await click("Оновити список змін",dialog);await wait("change summary",()=>dialog.open&&dialog.innerText.includes("modules/demo.txt"));
  record(dialog.innerText.includes("+2 / −1")&&!dialog.innerText.includes("patch"),"read-only session diff shows relative names and counts, no raw file text");
  await click("Назад",dialog);await click("Про проєкт",dialog);await click("Оновити інформацію",dialog);
  await wait("project status",()=>dialog.open&&dialog.innerText.includes("demo-branch"));
  record(dialog.innerText.includes("git")&&!engineCall("prompt").length,"explicit project summary reads only metadata, not a provider prompt");
  await click("Назад",dialog);
  const changesBefore=engineCall("switchModel").length;
  await click("Знайти модель…",dialog);const psearch=one("input[type=search]",dialog);
  value(psearch,"SHARED");
  record(dialog.querySelectorAll(".chat-pick-result").length===2,"case-insensitive model picker distinguishes identical IDs across providers");
  value(one('select[aria-label="Фільтр провайдера"]',dialog),"beta");
  record(dialog.querySelectorAll(".chat-pick-result").length===1&&dialog.innerText.includes("Shared B"),"provider filter scopes model search");
  psearch.dispatchEvent(new KeyboardEvent("keydown",{key:"ArrowDown",bubbles:true}));const selected=document.activeElement;
  record(selected.matches("button.chat-pick-result")&&selected.textContent.includes("Shared B"),"picker keyboard down moves to the filtered result");
  selected.click();record(dialog.getAttribute("aria-label")==="Параметри сесії"&&one('select[aria-label="Провайдер"]',dialog).value==="beta"&&engineCall("switchModel").length===changesBefore,"selecting candidate only stages it until confirm");
  await click("Знайти агента…",dialog);
  value(one("input[type=search]",dialog),"build");record(dialog.querySelector(".chat-pick-result")?.disabled===true,"hidden or subagent-only row cannot be applied as primary");
  one("input[type=search]",dialog).dispatchEvent(new KeyboardEvent("keydown",{key:"Escape",bubbles:true,cancelable:true}));
  record(dialog.getAttribute("aria-label")==="Параметри сесії","Escape returns to session options without mutating session");
  value(one('select[aria-label="Провайдер"]',dialog),"alpha");value(one('select[aria-label="Модель"]',dialog),"echo-test");
  record(hubChatSession.brandKey("vendor/claude-opus")==="claude"&&hubChatSession.brandKey("deepseek-r1")==="deepseek"&&hubChatSession.brandKey("made-up-provider")===null,"known local family mark only; unknown model keeps neutral icon");
  value(one('select[aria-label="Варіант моделі"]',dialog),"economy");await click("Змінити модель",dialog);
  await wait("variant applied",()=>!dialog.open&&engineCall("switchModel").length);
  record(engineCall("switchModel")[0].model.variant==="economy"&&engineCall("switchModel")[0].model.providerID==="alpha","engine-reported variant and exact provider/model applied without a new session");
  await click("Параметри сесії",one("main"));await click("Змінити агента",dialog);await wait("agent applied",()=>!dialog.open);
  record(engineCall("switchAgent")[0].agent==="plan"&&!engineCall("prompt").length,"changing the active session agent does not send a prompt");
  // Only in-memory synthetic File objects; never shows an OS picker or reads a real file.
  const attachedPayload="**Довідка**\n<em>plain text only</em>";
  let syntheticReads=0;
  const baseRead=File.prototype.arrayBuffer;
  File.prototype.arrayBuffer=function(){if(this.name==="fixture.md")syntheticReads++;return baseRead.call(this)};
  const stage=(contents,name)=>{
   const file=new File([contents],name,{type:"text/plain"}), dt=new DataTransfer();
   dt.items.add(file);const input=current("input.attach-local-file");input.files=dt.files;
   input.dispatchEvent(new Event("change",{bubbles:true}));
  };
  stage(attachedPayload,"fixture.md");
  await click("Параметри сесії",one("main"));value(one('select[aria-label="Провайдер"]',dialog),"beta");await click("Змінити модель",dialog);await wait("changed while staged",()=>!dialog.open&&current(".chat-attachment-item"));
  record(current(".chat-attachment-item").textContent.includes("fixture.md")&&box().value==="Чернетка з Головної"&&syntheticReads===0&&!engineCall("prompt").length,"switching models retains staged file and draft without reading or sending");
  record(!engineCall("prompt").length&&syntheticReads===0&&box().value==="Чернетка з Головної","file selection only stages local name, no content read or send");
  await click("Переглянути локально",one("main"));await wait("text attachment preview",()=>dialog.open&&one(".chat-file-preview",dialog));
  record(syntheticReads===1&&one(".chat-file-preview",dialog).textContent===attachedPayload&&!dialog.querySelector("em")&&!engineCall("prompt").length,"explicit preview reads locally and renders inert file text");
  await click("Назад",dialog);value(current(".chat-tools select"),"s2");await wait("empty second stage",()=>testHarness.snapshot().selected==="s2"&&!current(".chat-attachment-item"));
  value(current(".chat-tools select"),"s1");await wait("first stage restored",()=>current(".chat-attachment-item"));
  record(current(".chat-attachment-item").innerText.includes("fixture.md")&&syntheticReads===1,"staged attachment isolated per session; switching does not reread");
  await click("Переглянути локально",one("main"));await click("Додати до чернетки",dialog);
  record(!current(".chat-attachment-item")&&box().value.endsWith(attachedPayload)&&!engineCall("prompt").length&&syntheticReads===1,"user manually adds exact text to draft; it still is not sent");
  stage("z".repeat(1800),"long.txt");await click("Переглянути локально",one("main"));await wait("long preview",()=>dialog.open&&one(".chat-file-preview",dialog));
  record(button("Додати до чернетки",dialog).disabled&&one(".chat-file-preview",dialog).textContent.length===1800,"oversized combined draft is rejected without truncation");
  dialog.close();await click("Прибрати",one("main"));stage("not supported","picture.png");
  record(!current(".chat-attachment-item")&&!engineCall("prompt").length,"unsupported file kinds stay out of the draft");
  stage(new Uint8Array([0,255]),"binary.txt");await click("Переглянути локально",one("main"));
  await wait("invalid text warning",()=>one(".attachment-status")?.innerText.includes("Не вдалось"));
  record(!dialog.open&&!engineCall("prompt").length,"undecodable local files are not rendered and never sent");
  await click("Прибрати",one("main"));
  File.prototype.arrayBuffer=baseRead;
  const body=hubChatContent.messageBody({type:"assistant",text:"<img src=x onerror=boom>\n~~~js\nconst safe = '<img>';\n~~~\n~~~diff\n@@ position @@\n-lost\n+found\n~~~",
   parts:[{type:"tool",label:"read",status:"completed",input:"hidden-input"},{type:"tool",label:"fake",status:"unknown"},{type:"html",raw:"hidden-input"}]});
  record(body.querySelectorAll(".chat-code pre>code").length===2&&body.querySelectorAll(".chat-diff-add,.chat-diff-remove,.chat-diff-hunk").length===3,"fenced code and unified diff shown in distinct code blocks");
  record(!body.querySelector("img,script,iframe")&&body.querySelector(".chat-prose").textContent.includes("<img")&&body.querySelector("code").textContent.includes("<img>"),"model and code markup is inert text, never DOM");
  record(body.querySelectorAll(".chat-tool-status").length===1&&!body.textContent.includes("hidden-input")&&!body.textContent.includes("fake"),"only typed tool labels and known statuses rendered; never arguments");
  record(hubChatContent.messageBody({type:"assistant",text:"~~~js\nλ( ).x"}).querySelector("code").textContent==="λ( ).x","unfinished streaming fence keeps all Unicode text");
  value(box(),"Чернетка A");
  await click("Знайти сесію",one("main"));const search=one("input",dialog);
  value(search,"ПЛАН beta");
  record(dialog.querySelectorAll(".session-result").length===1,"search combines case-insensitive name and provider");
  search.dispatchEvent(new KeyboardEvent("keydown",{key:"Enter",bubbles:true}));
  await wait("select",()=>testHarness.snapshot().selected==="s2"&&box().value==="");
  value(box(),"Чернетка B");
  value(current(".chat-tools select"),"s1");await wait("draft restored",()=>box().value==="Чернетка A");
  record(box().value==="Чернетка A","per-session drafts survive switch");
  await click("Нова сесія",one("main"));
  const name=one(".session-name",dialog);name.value="Матриця модулів";
  const prov=one('select[aria-label="Провайдер"]',dialog);
  value(prov,"beta");const model=one('select[aria-label="Модель"]',dialog);
  record(model.options.length===1&&model.selectedOptions[0].text==="Shared B","models filtered by provider");
  await click("Створити",dialog);await wait("created",()=>testHarness.snapshot().current?.title==="Матриця модулів"&&!dialog.open);
  const [create]=engineCall("create");
  record(create.model.providerID==="beta"&&create.model.id==="shared","provider/model pair disambiguates equal IDs");
  let release;testHarness.waitFor(new Promise(r=>{release=r}));
  value(box(),"Перший запит");await click("Надіслати",one("main"));value(box(),"Наступна чернетка");release();
  await wait("ack",()=>current(".bubble.assistant"));
  record(box().value==="Наступна чернетка","typing during pending ACK survives");
  testHarness.loseAck();value(box(),"Запит без підтвердження");await click("Надіслати",one("main"));
  await wait("uncertain",()=>current(".chat-warning"));
  record(button("Надіслати",one("main")).disabled,"lost ACK blocks identical duplicate");
  box().dispatchEvent(new KeyboardEvent("keydown",{key:"Enter",bubbles:true}));
  record(engineCall("prompt").length===2,"no automatic retry after ambiguous ACK");
  await click("Я перевірив історію · розблокувати повтор",one("main"));
  record(!button("Надіслати",one("main")).disabled,"explicit unlock after history review");
  // The fixture contains markup-like input to ensure text nodes, never HTML injection.
  value(box(),"<b>Тест видимості</b>");await click("Надіслати",one("main"));
  await wait("escape",()=>[...one("main").querySelectorAll(".bubble.user .body")].some(x=>x.textContent.includes("<b>")));
  record(!current(".bubble.user .body b"),"provider and user text is plain text");
  await click("Підключення",one("main"));await click("Підключити провайдера",dialog);
  value(one("input[type=search]",dialog),"integration-42");
  await click("Переглянути способи входу",dialog);await wait("methods",()=>button("Продовжити",dialog));
  record(engineCall("beginOAuth").length===0,"inspecting sign-in methods does not begin OAuth");
  await click("Продовжити",dialog);record(!engineCall("beginOAuth").length,"start requires separate review");
  await click("Підготувати вхід",dialog);await wait("pending",()=>button("Імітувати відкриття",dialog));
  record(!engineCall("openOAuth").length&&!engineCall("pollOAuth").length,"no automatic browser or background polling");
  await click("Імітувати відкриття",dialog);await click("Підтвердити імітацію",dialog);
  await wait("opened",()=>engineCall("openOAuth").length===1&&button("Перевірити стан",dialog));
  await click("Перевірити стан",dialog);await wait("oauth complete",()=>dialog.innerText.includes("Вхід підтверджено"));
  record(engineCall("beginOAuth")[0].confirm===true&&engineCall("openOAuth")[0].confirm===true&&engineCall("pollOAuth").length===1,"OAuth stages explicitly initiated (simulation)");
  dialog.close();await click("Підключення",one("main"));await click("Від’єднати",dialog);
  record(dialog.innerText.includes("Тестові сесії та їхні чернетки буде очищено"),"disconnect discloses data loss");
  await click("Назад",dialog);record(!engineCall("disconnect").length,"cancel disconnect has no side effect");
  await click("Підключення",one("main"));await click("Від’єднати",dialog);await click("Від’єднати",dialog);
  await wait("disconnected",()=>button("Локальний OpenCode",one("main")));
  await click("Локальний OpenCode",one("main"));
  await wait("real state",()=>current(".discovery-list"));
  record(!box()&&!button("Нова сесія",one("main")),"offline real mode has no generation controls");
  await click("Агенти · 2",one("main"));
  value(one("input[type=search]",dialog),"build");
  record(dialog.querySelectorAll(".discovery-row").length===1&&dialog.innerText.includes("Build"),"agents list searchable without invoking an agent");
  dialog.querySelector("summary").click();
  record(dialog.querySelector("details[open]")?.innerText.includes("Прихований агент")&&dialog.innerText.includes("Build support"),"agent details show explicit hidden flag and mode");
  value(one("select",dialog),"integrations");value(one("input[type=search]",dialog),"");
  record(dialog.innerText.includes("не кількість підключених акаунтів")&&dialog.querySelectorAll("summary").length===40,"integration descriptions, not connected accounts; bounded result page");
  await click("Показати ще",dialog);
  record(dialog.querySelectorAll("summary").length===80,"incremental catalog pagination");
  value(one("input[type=search]",dialog),"integration-92");
  record(dialog.querySelectorAll("summary").length===1&&dialog.innerText.includes("Integration 92"),"search covers beyond loaded rows");
  value(one("select",dialog),"tools");value(one("input[type=search]",dialog),"");
  record(dialog.innerText.includes("Кількість невідома")&&dialog.innerText.includes("не надає"),"unsupported tool listing is unknown, not zero");
  value(one("select",dialog),"mcp");value(one("input[type=search]",dialog),"");
  record(dialog.innerText.includes("Немає записів"),"empty catalog is explicit");
  dialog.close();await click("Межі доступу",one("main"));
  record(dialog.innerText.includes("Ізольована робоча папка")&&dialog.innerText.includes("Вимкнено"),"read-only scope and workspace explained in settings");
  await click("Назад",dialog);record(dialog.getAttribute("aria-label")==="Підключення","settings back navigation");
  dialog.close();await click("Оновити каталог",one("main"));await wait("refreshed",()=>engineCall("discover").length===1);
  record(engineCall("prompt").length===3,"discovery never sends a prompt");
  const detach=async()=>{await click("Підключення",one("main"));await click("Від’єднати",dialog);await click("Від’єднати",dialog);await wait("disconnected",()=>button("Робочий проєкт",one("main")))};
  await detach();
  const launched=engineCall("connect").length;
  testHarness.setHome("Резервна чернетка Головної");
  await click("Робочий проєкт",one("main"));await click("Вибрати папку",dialog);
  await wait("selected folder",()=>dialog.open&&dialog.innerText.includes("Demo workspace"));
  record(engineCall("chooseWorkspace").length===1&&engineCall("connect").length===launched,"folder selection is not engine launch");
  await click("Переглянути підключення",dialog);
  record(engineCall("connect").length===launched,"folder connection waits for explicit confirmation");
  await click("Підключити папку",dialog);await wait("workspace connected",()=>button("Нова сесія",one("main")));
  await wait("reopened project session",()=>box()?.value==="Локальна чернетка з минулого запуску"&&current(".chat-attachment-item"));
  record(box().value.includes("минулого запуску")&&current(".chat-attachment-item").innerText.includes("my-demo.md")&&!engineCall("readDraft").some(x=>x.fileId),"reconnecting selected project restores known session, draft and only file metadata; no implicit file content read");
  await click("Знайти сесію",one("main"));value(one("input[type=search]",dialog),"давніший");
  record(!dialog.querySelector(".session-result"),"no invented older sessions before explicit pagination");
  await click("Завантажити давніші сесії",dialog);
  await wait("older scoped page",()=>dialog.open&&dialog.querySelector(".session-result"));
  record(dialog.querySelector("input[type=search]").value==="давніший"&&dialog.querySelector(".session-result").innerText.includes("Давніший план"),"loading older workspace sessions preserves the actual search and current session");
  dialog.close();
  record(testHarness.hasHome()&&!testHarness.homeAcks().length,"restored project draft takes priority; pending Home text remains intact");
  const wc=engineCall("connect").at(-1);
  record(wc.engine==="opencode-workspace"&&wc.confirm===true&&wc.workspaceId==="test-selection","workspace launch binds opaque selection, not a raw path");
  await click("Нова сесія",one("main"));
  const agent=one('select[aria-label="Агент сесії"]',dialog);
  record(agent?.options.length===1&&agent.value==="plan","hidden and subagent-only choices excluded");
  const beforePick=engineCall("chooseReadFile").length;
  await click("Обрати один файл…",dialog);
  record(dialog.innerText.includes("не читає вмісту")&&engineCall("chooseReadFile").length===beforePick,"file grant review never opens the picker automatically");
  await click("Вибрати текстовий файл",dialog);
  await wait("grant returned",()=>dialog.open&&dialog.innerText.includes("demo.md")&&button("Створити",dialog));
  record(engineCall("chooseReadFile").at(-1).confirm===true&&!engineCall("reply").length,"choosing one file does not grant any tool request");
  await click("Створити",dialog);await wait("project textarea",()=>box()&&!dialog.open);
  const createProject=engineCall("create").at(-1);
  record(createProject.agent==="plan"&&createProject.workspaceId==="test-selection","session binds chosen agent and workspace");
  await wait("private draft restored",()=>current(".chat-storage-status")?.textContent.includes("збережено"));
  await wait("Home secured in project",()=>testHarness.homeAcks().includes("Резервна чернетка Головної"));
  record(box().value==="Резервна чернетка Головної"&&engineCall("saveDraft").some(x=>x.text===box().value),"Home draft is copied to empty project session, acknowledged only after the host saves it");
  stage("local sample","kept.md");await click("Переглянути локально",one("main"));
  await wait("waiting for copy review",()=>one(".chat-file-preview",dialog));
  record(!engineCall("saveDraft").some(e=>e.kind==="copy"),"previewing a file alone never persists its contents");
  await click("Зберегти локальну копію",dialog);
  await wait("saved explicit content",()=>engineCall("saveDraft").some(e=>e.kind==="copy")&&dialog.open&&!button("Зберегти локальну копію",dialog));
  const rp=engineCall("saveDraft").find(e=>e.kind==="copy");
  record(rp.confirm===true&&atob(rp.copy64)==="local sample","private attachment copy requires an explicit separate action");
  dialog.close();await click("Прибрати",one("main"));
  record(createProject.confirmTools===true&&createProject.readGrantId==="demo-one-file","session is bound to the picked opaque file grant");
  testHarness.requestRead(false);await wait("denied request",()=>current(".permission"));
  record(!button("Переглянути запит",one("main")),"other paths or write requests never offer permission");
  await click("Відхилити",one("main"));await wait("rejected wrong path",()=>!current(".permission"));
  testHarness.requestRead(true);await wait("read prompt",()=>button("Переглянути запит",one("main")));
  await click("Переглянути запит",one("main"));
  record(dialog.innerText.includes("demo.md")&&dialog.innerText.includes(createProject.model.providerID+" / "+createProject.model.id)&&!engineCall("reply").some(x=>x.decision==="once"),"exact file and provider displayed before each read; no automatic answer");
  await click("Дозволити це читання",dialog);await wait("one read",()=>!dialog.open&&engineCall("reply").some(x=>x.decision==="once"));
  record(engineCall("reply").at(-1).confirm===true&&engineCall("reply").at(-1).workspaceId==="test-selection","only the explicitly reviewed read is approved");
  await click("Відкликати доступ",one("main"));record(!engineCall("revokeReadFile").length,"viewing revoke does not mutate the session");
  await click("Заборонити читання",dialog);await wait("revoked",()=>!button("Відкликати доступ",one("main")));
  record(engineCall("revokeReadFile").at(-1).confirm===true,"future file access revoked explicitly");
  const previous=engineCall("prompt").length;
  value(box(),"Перевірка без мережі");await click("Надіслати",one("main"));
  record(dialog.open&&dialog.innerText.includes("Demo workspace")&&dialog.innerText.includes(createProject.model.providerID+" / "+createProject.model.id)&&engineCall("prompt").length===previous,"provider, model and project reviewed before sending");
  await click("Назад до чернетки",dialog);record(box().value==="Перевірка без мережі"&&engineCall("prompt").length===previous,"cancel actual-model confirmation preserves draft");
  await click("Надіслати",one("main"));await click("Підтвердити надсилання",dialog);
  await wait("mock workspace ACK",()=>engineCall("prompt").length===previous+1&&!dialog.open);
  record(engineCall("prompt").at(-1).confirm===true,"only explicitly confirmed prompt sent to fixture");
  record(current(".bubble.assistant")?.firstChild.textContent==="Асистент","history with no per-message model does not falsely attribute earlier turns to the newly selected model");
  if(document.body.dataset.scene==="workspace"){
   value(box(),"Поясни структуру цієї сесії.");await click("Надіслати",one("main"));await wait("confirm preview",()=>button("Підтвердити надсилання",dialog));
  }else {await detach();await click("Локальний OpenCode",one("main"));await wait("return inspect",()=>current(".discovery-list"));}
  if(document.body.dataset.scene==="workspace"){ /* Final preview leaves review open, never sends. */ }
  else if(document.body.dataset.scene==="catalog"){
   await click("Увесь каталог",one("main"));value(one("select",dialog),"agents");
  }else{
   await click("Підключення",one("main"));await click("Від’єднати",dialog);await click("Від’єднати",dialog);
   await wait("disconnect before snapshot",()=>button("Підключити імітатор",one("main")));
   await click("Підключити імітатор",one("main"));await wait("fixture before snapshot",()=>box());
   value(box(),document.body.dataset.scene==="formatted"?"/format":"Перевір інтерфейс нового чату.");await click("Надіслати",one("main"));await wait("preview bubble",()=>current(".bubble.assistant"));
   value(box(),"Наступний крок: перевірити пошук сесій");
   const beforeHistoryPrompts=engineCall("prompt").length;
   if(["chat","history","picker"].includes(document.body.dataset.scene)){
    testHarness.longHistory();await wait("bounded long history",()=>current(".chat-older"));
    record(one("main").querySelectorAll(".bubble").length===60&&current('.bubble[data-position="1199"]'),"1200-message history initially renders only the most recent 60");
    const visible=current('.bubble[data-position="1179"]');
    const old=current(".chat-older");old.click();await wait("older history",()=>one("main").querySelectorAll(".bubble").length===120);
    record(visible===current('.bubble[data-position="1179"]')&&visible.classList.contains("chat-seen"),"older slice preserves existing message nodes and does not replay animations");
    const transcript=current(".transcript");transcript.scrollTop=45;const oldY=transcript.scrollTop;
    testHarness.changeStatus();await wait("updated phase",()=>current(".phase").textContent.includes("Прийнято"));
    record(Math.abs(current(".transcript").scrollTop-oldY)<2&&current('.bubble[data-position="1179"]')===visible,"status/stream refresh keeps scroll position and stable message nodes");
    if(document.body.dataset.scene==="history"){current(".transcript").scrollTop=current(".transcript").scrollHeight}
    document.querySelector(".language-jump").click();await wait("English",()=>button("Session options",one("main")));
    await click("Session options",one("main"));await click("Find a model…",dialog);
    record(dialog.getAttribute("aria-label")==="Choose a model"&&one('select[aria-label="Provider filter"]',dialog),"English session picker switches without reopening engine");
    const key=one("input[type=search]",dialog);key.value="Shared";key.dispatchEvent(new Event("input"));key.dispatchEvent(new KeyboardEvent("keydown",{key:"ArrowDown",bubbles:true}));
    document.activeElement.dispatchEvent(new KeyboardEvent("keydown",{key:"End",bubbles:true,cancelable:true}));
    record(document.activeElement===Array.from(dialog.querySelectorAll(".chat-pick-result:not(:disabled)")).at(-1)&&!current(".chat-warning"),"English keyboard End selects final visible candidate");
    record(!!dialog.querySelector(".chat-pick-result")&&dialog.scrollWidth<=dialog.clientWidth+2&&document.documentElement.scrollWidth<=innerWidth,"picker stays inside viewport at actual test width");
    dialog.close();document.querySelector(".language-jump").click();await wait("Ukrainian restored",()=>button("Параметри сесії",one("main")));
    record(engineCall("prompt").length===beforeHistoryPrompts&&box().value==="Наступний крок: перевірити пошук сесій","history, language, and model picker preserve draft without sending");
   }
   if(["session","picker"].includes(document.body.dataset.scene)){await click("Параметри сесії",one("main"));if(document.body.dataset.scene==="picker")await click("Знайти модель…",dialog)}
   if(document.body.dataset.scene==="formatted"){
    record(current(".bubble.assistant .chat-tool-status")&&current(".bubble.assistant .chat-diff-add"),"synthetic transcript displays code, diff and a non-executable tool event");
   }
   if(document.body.dataset.scene==="oauth"){
    await click("Підключення",one("main"));await click("Підключити провайдера",dialog);
    await click("Переглянути способи входу",dialog);await click("Продовжити",dialog);await click("Підготувати вхід",dialog);
    await wait("oauth preview",()=>button("Імітувати відкриття",dialog));
   }
  }
  record(document.documentElement.scrollWidth<=innerWidth,"no horizontal overflow");
  await document.fonts.ready;
  document.body.dataset.testResult="pass:"+pass.length;
  document.body.dataset.checks=JSON.stringify(pass);
 }catch(e){document.body.dataset.testResult="fail:"+String(e.message).slice(0,140);document.body.dataset.checks=JSON.stringify(pass)}
});
