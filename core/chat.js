"use strict";
const chatHost=(()=>{
 let page,view,poll,writing=false,reading=false,revision=0,last="",drafts=new Map(),notice="",chosenProvider="",chosenModel="",busyText="",lastPaintSid=null;
 const uncertain=new Map();let wake=null;
 const title=()=>t("Чат","Chat");
 const synthetic=()=>t("Синтетичний режим","Synthetic mode");
 const message=()=>t("Відповіді створює локальний імітатор. Сесії зникають після закриття вікна. Використовуйте лише тестовий текст.","A local simulator generates replies. Sessions disappear when you close the window. Use test text only.");
 const phases={
  stopped:["Зупинений рушій","Engine stopped"],disconnected:["Не підключено","Disconnected"],ready:["Готово","Ready"],reconnecting:["Відновлення з’єднання","Reconnecting"],
  idle:["Нова сесія","New session"],ack:["Прийнято в чергу","Accepted into queue"],running:["Виконується","Running"],
  streaming:["Надходить відповідь","Streaming"],permission:["Потрібен дозвіл","Permission needed"],
  interrupted:["Зупинено","Stopped"],succeeded:["Завершено","Completed"],failed:["Помилка виконання","Execution failed"]
 };
 const phase=key=>t(...(phases[key]||phases.disconnected));
 const controls=(...xs)=>div("actions",...xs);
 const link=(label,fn)=>btn(label,fn,"btn ghost sm");
 const select=(label,items,value,change)=>{
  const field=el("select","chat-select");
  field.setAttribute("aria-label",label);
  for(const [id,label] of items)field.append(new Option(label,id,false,id===value));
  field.onchange=()=>change(field.value);
  return field;
 };
 // Only an acknowledged mutation may clear its own draft. Polls have at most one
 // in-flight request; a late read must not overwrite a newer user action.
 const real=()=>view?.engine==="opencode-offline";
 const project=()=>view?.engine==="opencode-workspace";
 const simulated=()=>!real()&&!project();
 const flow=()=>globalThis.hubChatConnection;
 const content=()=>globalThis.hubChatContent;
 const homePending=new Map();
 const activeView=()=>Boolean(page?.isConnected&&location.hash==="#chat");
 const ctx=()=>({get:()=>view,call,settings:settingsPanel,active:activeView});
 const can=(name)=>view?.connected===true && (typeof view.capabilities?.[name]==="boolean"?view.capabilities[name]:simulated());
 function privateContext(sid){
  if(!project()||!view?.workspace?.id||!globalThis.hubChatDrafts)return null;
  const ws=view.workspace.id;
  const same=()=>project()&&view?.workspace?.id===ws;
  const now=()=>same()&&activeView()&&view.current?.id===sid;
  const status=state=>{
   if(!now())return;
   const field=page.querySelector(".chat-storage-status");
   if(field)field.textContent=({loading:t("Відновлення чернетки…","Restoring draft…"),saving:t("Збереження…","Saving…"),
     saved:t("Чернетку збережено локально","Draft saved locally"),failed:t("Чернетка лише в цьому вікні: збереження не підтверджено","Window draft only: storage not confirmed")})[state]||"";
  };
  return {ws,sid,current:now,text:()=>drafts.get(sid)||"",files:()=>content()?.descriptors(sid)||[],status,
   restore:(text,files)=>{if(!same())return;const existing=drafts.get(sid)||"";if(text&&!existing)drafts.set(sid,text);
    content()?.restoreFiles(sid,files);if(now())paint()},refresh:()=>{if(now())paint()}};
 }
 let requestedCatalog=null, requestedWorkspace=false;
 function openRequestedCatalog(){
  if(!view||!activeView())return;
  if(requestedWorkspace){requestedWorkspace=false;if(view.status==="disconnected")flow()?.choosePanel(ctx());else settingsPanel();return}
  if(!requestedCatalog)return;
  const wanted=requestedCatalog;requestedCatalog=null;
  if(view.connected&&can("discover")&&!dialog.open)discoveryDialog(wanted);
 }
 const arr=v=>Array.isArray(v)?v:[];
 const mode=()=>real()?t("Локальний OpenCode","Local OpenCode"):project()?t("OpenCode · проєкт","OpenCode · project"):synthetic();
 const workspace=()=>real()?t("Ізольована робоча папка","Isolated workspace"):project()?(view.workspace?.label||t("Обрана папка","Selected folder")):t("Тестова робоча папка","Test workspace");
 const serviceName=()=>t("Локальний OpenCode","Local OpenCode");
 const sectionNames=()=>({providers:t("Провайдери","Providers"),models:t("Моделі","Models"),agents:t("Агенти","Agents"),commands:t("Команди","Commands"),skills:t("Навички","Skills"),mcp:"MCP",tools:t("Інструменти","Tools"),integrations:t("Описи інтеграцій","Integration directory")});
 const labels=(rows)=>rows.map(o=>[o.id,o.name||o.id]);
 const norm=s=>String(s??"").normalize("NFKC").toLocaleLowerCase().trim();
 const matches=(q,...values)=>norm(q).split(/\s+/u).every(term=>values.some(v=>norm(v).includes(term)));
 const windows=new Map(),memo=new Map();let anchor=null;
 function dropTranscript(sid){
  if(sid===undefined){windows.clear();memo.clear();anchor=null;return}
  windows.delete(sid);memo.delete(sid);if(anchor?.sid===sid)anchor=null;
 }
 function appendHistory(transcript,current,sid){
  const msgs=arr(current.messages),limit=windows.get(sid)||60,start=Math.max(0,msgs.length-limit);
  let previous=memo.get(sid);if(!previous||msgs.length<previous.size){previous={size:0,nodes:new Map()};memo.set(sid,previous)}
  for(const id of memo.keys())if(memo.size>8&&id!==sid)memo.delete(id);
  const next=new Map(),seen=previous.size;
  if(start){
   const older=btn(t("Показати попередні повідомлення","Show earlier messages")+" · "+Math.min(start,60),()=>{
    const node=transcript.querySelector(".bubble");
    if(node)anchor={sid,index:Number(node.dataset.position),y:node.getBoundingClientRect().top};
    windows.set(sid,limit+60);paint();
   },"btn ghost sm chat-older");
   transcript.append(older);
  }
  for(let i=start;i<msgs.length;i++){
   const m=msgs[i],role=m.type==="user"?"user":"assistant",speaker=role==="user"?t("Ви","You"):project()?(typeof m.model?.id==="string"&&typeof m.model?.providerID==="string"?m.model.providerID+" / "+m.model.id:t("Асистент","Assistant")):t("Імітатор","Simulator");
   const fp=JSON.stringify([role,speaker,m.text,m.parts,lang]),cached=previous.nodes.get(i);
   let bubble;
   if(cached&&cached.fp===fp)bubble=cached.bubble;
   else{
    const body=content()?.messageBody(m)??div("body",m.text);
    bubble=div("bubble "+role,el("small","",speaker),body);bubble.dataset.position=String(i);
   }
   if(i<seen)bubble.classList.add("chat-seen");
   next.set(i,{fp,bubble});transcript.append(bubble);
  }
  memo.set(sid,{size:msgs.length,nodes:next});
 }
 
 const scrollBySession=new Map();
 function setBusy(text){
  busyText=text;
  if(!page?.isConnected)return;
  page.setAttribute("aria-busy",String(Boolean(text)));
  const status=page.querySelector(".chat-pending");if(status){status.textContent=text;status.hidden=!text}
 }
 function disconnectDialog(){
  const count=arr(view.sessions).length;
  openPanel(t("Від’єднати рушій?","Disconnect engine?"),p(project()?t("Процес OpenCode буде зупинено. Сесії проєкту й підключення у профілі Hub залишаться. Чернетки, збережені локально, можна відновити після повторного вибору цієї папки.","OpenCode will stop. Project sessions and connections in the Hub profile remain. Locally saved drafts can be restored after choosing this folder again."):real()?t("Ізольований локальний процес буде зупинено.","The isolated local process will stop."):
   count?t("Тестові сесії та їхні чернетки буде очищено.","Test sessions and their drafts will be cleared."):t("Імітатор буде зупинено.","The simulator will stop.")),
   controls(link(t("Назад","Back"),()=>dialog.close()),btn(t("Від’єднати","Disconnect"),()=>call("disconnect"),"btn danger")));
 }
 async function call(op,args={}){
  const write=op!=="state";
  if(writing||(!write&&reading))return false;
  const ticket=++revision, ownerDialog=dialog.open?dialog.firstChild:null;
  if(write){
   writing=true;notice="";
   setBusy(op==="connect"&&args.engine!=="synthetic"?t("Перевіряю підпис і запускаю OpenCode…","Verifying the signature and starting OpenCode…"):op==="chooseReadFile"?t("Очікую вибору одного файлу…","Waiting for one selected file…"):op==="chooseWorkspace"?t("Очікую вибору папки у Windows…","Waiting for the Windows folder picker…"):t("Виконується дія…","Working…"));
  }else reading=true;
  try{
   if(op==="disconnect"&&project()&&globalThis.hubChatDrafts&&!await hubChatDrafts.flushAll())throw Error("draft-private-storage");
   const r=await fetch("/engine",{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},
    body:JSON.stringify({op,...args}),signal:AbortSignal.timeout(op==="chooseWorkspace"||op==="chooseReadFile"?240000:op==="connect"&&args.engine!=="synthetic"?80000:op==="discover"||op.endsWith("OAuth")||op==="connectionMethods"?30000:op==="prompt"&&project()?30000:5500)});
   const body=await r.json();
   if(ticket!==revision)return false;
   if(!r.ok)throw Error(body.error||"request");
   if(op==="prompt"&&drafts.get(args.sid)===args.text){drafts.delete(args.sid);const c=privateContext(args.sid);if(c)hubChatDrafts.change(c,true)}
   if(op==="delete"){dropTranscript(args.sid);if(project()&&view.workspace?.id)hubChatDrafts?.forget(view.workspace.id,args.sid);content()?.clear(args.sid);drafts.delete(args.sid);uncertain.delete(args.sid);scrollBySession.delete(args.sid)}
   if(op==="disconnect"){dropTranscript();if(project()&&view.workspace?.id)hubChatDrafts.reset(view.workspace.id);content()?.clear();drafts.clear();uncertain.clear();scrollBySession.clear();lastPaintSid=null}
   view=body;
   if(project()&&view.workspace?.id&&view.current?.id&&["select","create"].includes(op))void hubChatDrafts?.remember(view.workspace.id,view.current.id);
   if(write&&dialog.open&&dialog.firstChild===ownerDialog)dialog.close();
   if(write||last!==JSON.stringify(body))paint();
   openRequestedCatalog();
   return true;
  }catch(e){
   if(ticket!==revision)return false;
   if(op==="prompt")uncertain.set(args.sid,args.text);
   notice=op==="disconnect"&&String(e?.message)==="draft-private-storage"?t("Не від’єднано: локальне збереження чернетки не підтверджено.","Still connected: local draft storage was not confirmed."):op==="prompt"?t("Немає підтвердження. Перевірте історію. Повторного надсилання не було.","No acknowledgment. Check the history. Nothing was resent."):
    op==="connect"&&args.engine!=="synthetic"?t("Не вдалося підтвердити запуск OpenCode. Перевірте стан; повторного запуску не було.","OpenCode startup was not confirmed. Check its state; it was not launched again."):
    t("Дія не вдалася. Перевірте підключення.","Action failed. Check the connection.");
   if(dialog.open&&dialog.firstChild===ownerDialog)dialog.close();
   paint();
   if(write)setTimeout(()=>{if(page?.isConnected)call("state")},180);
   return false;
  }finally{if(write){writing=false;setBusy("");if(wake)wake(90)}else reading=false}
 }
 const connect=()=>call("connect",{engine:"synthetic"});
 const connectReal=()=>call("connect",{engine:"opencode-offline"});
 function settingsPanel(){
  if(!view)return;
  const on=view.status!=="disconnected", version=t("Версія контракту","Contract version");
  openPanel(t("Підключення","Connection"),div("tag"+(view.connected?" live":""),on?mode():phase("disconnected")),
   p(on?workspace()+" · "+phase(view.status):t("Оберіть, у якому режимі працювати.","Choose how to work.")),
   p(version+" · "+view.contract+" / API "+view.api),
   p(project()?t("Це профіль OpenCode, який належить Hub. Акаунти інших програм не імпортуються. Повідомлення надсилаються лише після вашого підтвердження.","This OpenCode profile belongs to Hub. Accounts from other apps are not imported. Prompts are sent only after confirmation."):real()?t("Список можливостей надходить із локального рушія. Провайдери не викликаються.","Capabilities are reported by the local engine. Providers are not called."):t("Справжній рушій вимкнено в режимі імітатора. Повідомлення не надсилаються провайдерам.","The real engine is off in simulator mode. No messages are sent to providers.")),
   !on?controls(btn(serviceName(),()=>{dialog.close();connectReal()},"btn primary"),link(t("Підключити імітатор","Connect simulator"),()=>{dialog.close();connect()})):
    controls(link(t("Межі доступу","Access and workspace"),accessPanel),view.capabilities?.canOAuth&&flow()?link(t("Підключити провайдера","Connect a provider"),()=>flow().providerPanel(ctx())):null,can("discover")?link(t("Каталог рушія","Engine catalog"),()=>discoveryDialog()):null,link(t("Від’єднати","Disconnect"),disconnectDialog)));
 }
 function searchable(title,placeholder,getRows,renderRow,empty,tabs=null,describeCount=null){
  const input=el("input","session-name session-finder");input.type="search";input.placeholder=placeholder;input.maxLength=160;
  input.setAttribute("aria-label",placeholder);
  const results=div("stack session-results"),count=el("small","");count.setAttribute("role","status");
  let limit=40;
  const fill=()=>{
   const rows=getRows(input.value);
   results.replaceChildren();count.textContent=describeCount?describeCount(input.value,rows):t("Знайдено: ","Matches: ")+rows.length;
   for(const item of rows.slice(0,limit))results.append(renderRow(item));
   if(!rows.length)results.append(p(typeof empty==="function"?empty(input.value):empty));
   if(rows.length>limit)results.append(link(t("Показати ще","Show more"),()=>{limit+=40;fill()}));
  };
  input.oninput=()=>{limit=40;fill()};
  input.onkeydown=e=>{
   if((e.key==="Enter"||e.key==="ArrowDown")&&!e.isComposing){
    const first=results.querySelector("summary,button.session-result:not(:disabled)");if(!first)return;
    e.preventDefault();if(e.key==="Enter")first.click();else first.focus();
   }
  };
  const tabbar=tabs?tabs(()=>{limit=40;fill()}):null;
  openPanel(title,tabbar,input,count,results);fill();input.focus({preventScroll:true});
 }
 function sessionFinder(retain=""){
  searchable(t("Пошук сесій","Find a session"),t("Назва сесії або модель…","Session name or model…"),
   q=>arr(view.sessions).filter(s=>matches(q,s.title,s.model?.id,s.model?.providerID)),
   s=>{const selected=s.id===view.current?.id;
    const row=btn(div("stack",el("strong","",s.title),el("small","",[s.model?.providerID,s.model?.id,phase(s.status)].filter(Boolean).join(" · "))),()=>{
     if(selected)dialog.close();else call("select",{sid:s.id});
    },"btn ghost session-result");
    if(selected)row.setAttribute("aria-current","true");return row;
   },t("Сесію не знайдено. Спробуйте іншу назву.","No sessions found. Try another name."),()=>{if(!project())return null;
    const scope=view.workspace?.id,sp=view.sessionPage||{};
    return div("stack",el("small","",t("Завантажені сесії цього проєкту: ","Loaded sessions in this project: ")+arr(view.sessions).length),
     sp.limitReached?p(t("Рушій досяг межі цього перегляду. Це не повний список.","The listing limit was reached. This is not a complete list.")):null,
     sp.hasMore?link(t("Завантажити давніші сесії","Load older sessions"),async()=>{
      const query=dialog.querySelector("input[type=search]")?.value||"";
      const ok=await call("loadMoreSessions",{workspaceId:scope});if(ok&&activeView()&&view.workspace?.id===scope&&!dialog.open)sessionFinder(query)
     }):null);
   });
  if(typeof retain==="string"&&retain){const box=dialog.querySelector("input[type=search]");box.value=retain;box.oninput()}
 }
 // Treat an inaccessible section, unsupported endpoint and a genuinely empty
 // list as three different states. Catalog entries are descriptions, not grants.
 function catalogState(key){
  if(Object.hasOwn(view?.discovery?.errors||{},key))return "error";
  if(!Array.isArray(view?.catalog?.[key]))return "unavailable";
  return "reported";
 }
 function catalogHelp(key){
  const notes={
   all:t("Каталог поточного профілю. Перегляд запису нічого не запускає.","This profile’s catalog. Opening an entry does not run it."),
   providers:t("Провайдери цього профілю. Опис не підтверджує квоту або вхід.","Providers in this profile. A listing does not verify sign-in or quota."),
   models:t("Моделі, про які повідомив рушій. Доступ до генерації перевіряється окремо.","Models reported by the engine. Listing a model does not confirm inference access."),
   agents:t("Режим кожного агента показано так, як його повернув рушій. Це не запущені процеси.","Agent modes are reported by the engine. These are definitions, not running processes."),
   commands:t("Описи команд. Натискання відкриває деталі, але не виконує команду.","Command definitions. Open a row for details; no command runs."),
   skills:t("Імена й описи навичок без завантаження їхніх інструкцій.","Skill names and descriptions. Their instructions are not loaded."),
   mcp:t("Лише сервери, які назвав поточний профіль; фонових підключень немає.","Only servers reported by this profile. Browsing does not open connections."),
   integrations:t("Довідник можливих інтеграцій. Це не кількість підключених акаунтів.","A directory of possible integrations, not a count of connected accounts."),
   tools:t("Окремого списку інструментів цей API не надає. Hub не запускає інструменти для перевірки.","This API does not provide a separate tool list. Hub does not run tools to check.")
  };
  return notes[key]||notes.all;
 }
 function sectionCount(key){
  if(catalogState(key)!=="reported")return "—";
  return String(view.catalog[key].length);
 }
 function listRows(key){
  const keys=key==="all"?Object.keys(sectionNames()):[key];
  return keys.flatMap(k=>catalogState(k)==="reported"?view.catalog[k].map(o=>({key:k,row:typeof o==="string"?{name:o}:o})):[]);
 }
 function catalogDetail(kind,o){
  const name=o.name||o.id||o.title||t("Без назви","Untitled");
  const record=el("details","discovery-record");
  const summary=el("summary","session-result discovery-row",el("strong","",name));
  const groups=sectionNames();
  const compact=[groups[kind],o.providerID,kind==="agents"?o.mode:null].filter(Boolean).join(" · ");
  if(compact)summary.append(el("small","",compact));
  const facts=div("stack access-summary");
  const detail=(label,value)=>{
   if(typeof value==="string"&&value.length)facts.append(div("row wrap",el("small","",label),el("span","",value)));
  };
  detail("ID",o.id);if(o.modelID!==o.id)detail(t("ID моделі","Model ID"),o.modelID);
  detail(t("Провайдер","Provider"),o.providerID);detail(t("Режим","Mode"),o.mode);
  detail(t("Стан","Status"),o.status);detail(t("Активація","Activation"),o.activation);
  if(typeof o.enabled==="boolean")detail(t("У каталозі","Catalog flag"),o.enabled?t("Увімкнено","Enabled"):t("Вимкнено","Disabled"));
  if(o.hidden===true)detail(t("Видимість","Visibility"),t("Прихований агент","Hidden agent"));
  if(o.title&&o.title!==name)detail(t("Назва","Title"),o.title);
  if(o.description)facts.append(p(o.description));
  if(!facts.childNodes.length)facts.append(p(t("Рушій надав лише назву.","Only a name was reported by the engine.")));
  record.append(summary,facts);
  return record;
 }
 function discoveryDialog(first="all"){
  const groups={all:t("Усі розділи","All sections"),...sectionNames()};let key=Object.hasOwn(groups,first)?first:"all";
  // API data is normalized to text by the native bridge. Never display or
  // run commands, configs, credentials, headers, file paths or prompt bodies.
  const coll=new Intl.Collator(lang,{numeric:true,sensitivity:"base"});
  const index=listRows("all").map(({key,row})=>({key,row,search:norm([groups[key],row.name,row.id,row.title,row.providerID,row.description,row.mode].filter(Boolean).join(" "))}));
  index.sort((a,b)=>coll.compare(a.row.name||a.row.id||"",b.row.name||b.row.id||""));
  const unavailable=()=>key==="all"?false:catalogState(key)!=="reported";
  const guidance=el("small","catalog-guidance");
  function help(){
   const state=key==="all"?"reported":catalogState(key);
   guidance.textContent=state==="error"?t("Рушій не повернув цей розділ. Це не означає, що він порожній.","The section could not be read. It is not known to be empty."):
    state==="unavailable"&&key!=="tools"?t("Рушій не надав списку для цього розділу.","This engine did not provide a list for this section."):catalogHelp(key);
  }
  searchable(t("Каталог рушія","Engine catalog"),t("Назва, ID або опис…","Name, ID or description…"),
   q=>{const words=norm(q).split(/\s+/u).filter(Boolean);return index.filter(x=>(key==="all"||key===x.key)&&words.every(w=>x.search.includes(w)))},
   x=>catalogDetail(x.key,x.row),
   q=>unavailable()?t("Список недоступний.","List unavailable."):q?t("Немає записів за цим запитом.","No matching entries."):
    t("Немає записів у поточному профілі.","No entries in this profile."),
   update=>{const opts=Object.entries(groups).map(([id,name])=>[id,id==="all"?name:name+" · "+sectionCount(id)]);
    const sections=select(t("Розділ каталогу","Catalog section"),opts,key,id=>{key=id;help();update()});
    help();return div("stack",el("label","stack",t("Перегляд без виконання","Browse without executing"),sections),guidance);
   },(q,rows)=>unavailable()?t("Кількість невідома","Count unavailable"):t("Знайдено: ","Matches: ")+rows.length);
 }
 function accessPanel(){
  const d=view.discovery||{},realMode=real(),on=view.connected===true;
  const row=(label,value)=>div("row between",el("small","",label),el("strong","",value));
  const yes=t("Доступно","Available"),no=t("Вимкнено","Off");
  openPanel(t("Межі доступу","Access and workspace"),
   div("stack access-summary",
    row(t("Рушій","Engine"),mode()),row(t("Робоча папка","Workspace"),workspace()),row(t("Стан","State"),phase(view.status)),
    row(t("Перегляд каталогу","Browse catalog"),on&&can("discover")?yes:no),
    row(t("Нові сесії","New sessions"),can("canCreate")?yes:no),
    row(t("Повідомлення","Prompts"),can("canPrompt")?(project()?t("Після підтвердження","After confirmation"):t("Лише імітатор","Simulator only")):no)),
   p(project()?t("Чат із провайдером використовує лише окремий профіль Hub. За замовчуванням інструменти заборонені. Читання одного вибраного файлу завжди потребує окремого дозволу.","Provider chat uses the dedicated Hub profile. Tools are denied by default. Reading one selected file always requires a separate decision."):realMode?t("Цей ізольований профіль не використовує особисті ключі або підключення. Перегляд опису інтеграції не активує її.","This isolated profile does not use personal keys or connections. Opening an integration description does not activate it."):message()),
   typeof d.sessionCount==="number"?p(t("Сесії профілю: ","Sessions in this profile: ")+d.sessionCount):null,
   controls(link(t("Назад","Back"),settingsPanel),can("discover")?link(t("Каталог рушія","Engine catalog"),()=>discoveryDialog()):null));
 }
 function sessionDialog(edit=false,choices={}){
  const current=view.current;
  if(edit&&!can("canManageSessions")||!edit&&!can("canCreate"))return;
  const name=el("input","session-name");name.maxLength=80;
  name.value=edit?current.title:(choices.name??t("Сесія ","Session ")+(arr(view.sessions).length+1));
  name.setAttribute("aria-label",t("Назва сесії","Session name"));
  const providers=arr(view.catalog?.providers).filter(p=>p.activation!=="disabled");
  const models=arr(view.catalog?.models).filter(m=>m.enabled&&(!project()||m.readyForHub===true)&&providers.some(p=>p.id===m.providerID));
  const allowed=providers.filter(p=>models.some(m=>m.providerID===p.id));
  const provider=select(t("Провайдер","Provider"),labels(allowed),choices.provider||chosenProvider,id=>{chosenProvider=id;chosenModel="";fill()});
  const model=select(t("Модель","Model"),[],chosenModel,id=>{chosenModel=id});
  const agents=arr(view.catalog?.agents).filter(a=>a.hidden!==true&&["all","primary"].includes(a.mode)&&typeof(a.id||a.name)==="string");
  const agent=select(t("Агент сесії","Session agent"),agents.map(a=>[a.id||a.name,a.name||a.id]),choices.agent||"",()=>{});
  const available=()=>models.filter(m=>m.providerID===provider.value);
  const submit=()=>{
   if(!name.value.trim()){name.focus();return}
   if(edit)return call("rename",{sid:current.id,title:name.value});
   const found=available().find(m=>m.id===model.value);
   if(!found)return;
   const params={title:name.value,model:{id:found.id,providerID:found.providerID}};
   if(project()){
    if(!view.workspace?.id||!agents.some(a=>(a.id||a.name)===agent.value))return;
    Object.assign(params,{workspaceId:view.workspace.id,agent:agent.value});if(grantId&&view.readGrant?.id===grantId)Object.assign(params,{readGrantId:grantId,confirmTools:true});
   }
   return call("create",params);
  };
  const save=btn(edit?t("Зберегти","Save"):t("Створити","Create"),submit,"btn primary");
  const fill=()=>{model.replaceChildren();for(const m of available())model.append(new Option(m.name||m.id,m.id,false,m.id===chosenModel));save.disabled=!edit&&(!available().length||(project()&&!agents.length))};
    const grantId=choices.grantId&&choices.grantId===view.readGrant?.id?choices.grantId:null;
  const grant=grantId?view.readGrant:null;
  function retainInputs(){return {name:name.value,provider:provider.value,model:model.value,agent:agent.value}}
  const readGate=()=>{
   const choice=retainInputs(),ws=view.workspace?.id;
   if(!project()||!ws||!view.capabilities?.canChooseReadFile)return;
   openPanel(t("Обрати файл для можливого читання?","Choose a file for possible reading?"),
    p(t("Лише один текстовий файл цього проєкту. Вибір не читає вмісту. Якщо модель попросить прочитати файл, Hub окремо спитає дозвіл і покаже провайдера. Запис та запуск команд залишаться заблокованими.","Only one text file in this project. Choosing it does not read its contents. If the model asks to read it, Hub will show the provider and ask separately. Writing and commands remain blocked.")),
    controls(link(t("Назад","Back"),()=>sessionDialog(false,choice)),btn(t("Вибрати текстовий файл","Choose text file"),async()=>{
     if(!activeView()||!project()||view.workspace?.id!==ws)return;
     dialog.close();const ok=await call("chooseReadFile",{workspaceId:ws,confirm:true});
     if(ok&&activeView()&&!dialog.open&&view.workspace?.id===ws)sessionDialog(false,{...choice,grantId:view.readGrant?.id||null});
    },"btn primary")));
  };
  const gate=!edit&&project()&&view.capabilities?.canChooseReadFile?div("stack access-summary",
   el("small","",t("Доступ до файлів","File access")),el("strong","",grant?grant.label:t("Немає","None")),
   grant?p(t("Лише читання після окремого запиту. Доступ діє тільки для майбутньої сесії.","Read only, with a separate prompt. This applies only to the new session.")):null,
   grant?link(t("Без доступу до файлу","Remove file access"),()=>sessionDialog(false,retainInputs())):link(t("Обрати один файл…","Choose one file…"),readGate)):null;
  fill();if(choices.model&&available().some(m=>m.id===choices.model))model.value=choices.model;name.onkeydown=e=>{if(e.key==="Enter"&&!e.isComposing)submit()};
  openPanel(edit?t("Перейменувати","Rename"):t("Нова сесія","New session"),
   el("label","stack",t("Назва","Name"),name),edit?null:el("label","stack",t("Провайдер","Provider"),provider),
   edit?null:el("label","stack",t("Модель","Model"),model),!edit&&project()?el("label","stack",t("Агент сесії","Session agent"),agent):null,
   gate,!edit&&!models.length?p(t("Немає доступних моделей.","No available models.")):!edit&&project()&&!agents.length?p(t("Немає доступного основного агента.","No primary agent is available.")):null,save);
  name.select();
 }
 function showDiscovery(){
  const d=view.discovery||{},groups=sectionNames(),err=Object.keys(d.errors||{}).filter(s=>Object.hasOwn(groups,s));
  const marks={providers:"modules",models:"star",agents:"activity",commands:"check",skills:"star",mcp:"settings",integrations:"modules"};
  const browse=k=>{const ico=el("span","catalog-icon",icon(marks[k],16)),chev=el("span","catalog-chevron");
   const b=btn(el("span","catalog-category-body",ico,el("span","catalog-label",groups[k]),el("span","catalog-count"," · "+sectionCount(k)),chev),()=>discoveryDialog(k),"btn ghost sm catalog-category");
   b.setAttribute("aria-label",groups[k]+" · "+sectionCount(k));chev.setAttribute("aria-hidden","true");return b};
  page.append(div("chat-start engine-workbench",div("icon",icon("modules",24)),el("h2","",t("Можливості локального рушія","Local engine capabilities")),
   p(t("Ізольований профіль · без викликів моделей та інструментів.","Isolated profile · no model or tool calls.")),
   div("actions discovery-list",...["providers","models","agents","commands","skills","mcp","integrations"].map(browse)),
   el("small","",!view.connected?t("Рушій зупинено. Показано останні отримані дані.","Engine stopped. Showing the last received snapshot."):
    d.state==="partial"?t("Отримано не всі розділи: ","Some sections could not be read: ")+err.map(k=>groups[k]).join(", "):
    d.state==="not-configured"?t("Налаштованих провайдерів для генерації в цьому профілі немає.","No generation provider is configured in this profile."):
    t("Генерацію та виконання інструментів у цьому режимі вимкнено.","Generation and tool execution are disabled in this mode.")),
   controls(link(t("Увесь каталог","Full catalog"),()=>discoveryDialog()),link(t("Межі доступу","Access and workspace"),accessPanel),
    can("discover")?btn(t("Оновити каталог","Refresh catalog"),()=>call("discover"),"btn sm"):null)));
 }
 function paint(){
  if(!page?.isConnected)return;
  const previous=page.querySelector("textarea"),focused=previous && document.activeElement===previous;
  const scroll=page.querySelector(".transcript");
  const offset=scroll && scroll.scrollHeight-scroll.clientHeight-scroll.scrollTop>20?scroll.scrollTop:null;
  const caret=focused?[previous.selectionStart,previous.selectionEnd]:null;
  if(scroll&&lastPaintSid)scrollBySession.set(lastPaintSid,offset);
  const sameSession=lastPaintSid===view?.current?.id;
  lastPaintSid=view?.current?.id??null;
  last=JSON.stringify(view);
  page.replaceChildren(el("header","",el("h1","",title()),btn(t("Підключення","Connection"),settingsPanel,"btn sm")));
  const live=el("small","chat-pending",busyText);live.hidden=!busyText;live.setAttribute("role","status");live.setAttribute("aria-live","polite");page.append(live);
  if(notice){const alert=div("chat-warning",notice);alert.setAttribute("role","alert");page.append(alert)}
  if(!view){page.append(notice?btn(t("Повторити","Retry"),()=>call("state")):p(t("Завантаження стану…","Loading workspace state…")));return}
  const current=view.current, offline=view.status==="disconnected";
  if(offline){
   page.append(div("chat-start",div("icon",icon("chat",24)),el("h2","",t("З чого почнемо?","Where shall we start?")),
    p(t("Перегляньте можливості встановленого OpenCode або відкрийте чат із локальним імітатором.","Browse your installed OpenCode engine or try the chat with a local simulator.")),
    controls(btn(serviceName(),connectReal,"btn primary"),btn(t("Підключити імітатор","Connect simulator"),connect,"btn"),
      flow()&&(view.capabilities?.canChooseWorkspace||Object.hasOwn(view,"workspace"))?link(t("Робочий проєкт","Project workspace"),()=>flow().choosePanel(ctx())):null),
    el("small","",t("Огляд та імітатор не витрачають квоту. Запит у робочому проєкті потребує окремого підтвердження.","Inspection and simulation use no provider quota. Sending a project prompt needs separate confirmation."))));return;
  }
  page.append(div("row between wrap chat-context",div("tag"+(view.connected?" live":""),mode()+" · OpenCode "+view.contract),
   el("small","",workspace()+" · "+phase(view.status)+(view.reconnects?" · "+t("Відновлено","Reconnected")+" ×"+view.reconnects:""))));
  if(real()){showDiscovery();return}
  const tools=div("chat-tools");
  if(project()&&view.workspace?.id){const ws=view.workspace.id;void globalThis.hubChatDrafts?.selection({ws},sid=>{if(project()&&view.workspace?.id===ws&&!view.current&&view.sessions.some(s=>s.id===sid))call("select",{sid})})}
  if(!current&&arr(view.sessions).length)tools.append(link(t("Знайти сесію","Find session"),sessionFinder));
  if(current){
   tools.append(select(t("Сесії","Sessions"),arr(view.sessions).map(s=>[s.id,s.title]),current.id,id=>call("select",{sid:id})),
    link(t("Знайти сесію","Find session"),sessionFinder),link(t("Параметри сесії","Session options"),()=>globalThis.hubChatSession?.preferences(ctx())));
   if(can("canManageSessions")){
    const del=link(t("Видалити","Delete"),()=>openPanel(project()?t("Видалити сесію проєкту?","Delete project session?"):t("Видалити тестову сесію?","Delete test session?"),p(current.title),
     btn(t("Видалити сесію","Delete session"),()=>call("delete",{sid:current.id}),"btn danger")));
    del.disabled=Boolean(current.active||arr(current.queue).length);
    if(del.disabled)del.title=t("Завершіть поточну відповідь і чергу.","Finish the current reply and queue first.");
    tools.append(link(t("Перейменувати","Rename"),()=>sessionDialog(true)),del);
   }
  }
  const add=btn(t("Нова сесія","New session"),()=>sessionDialog(),"btn primary sm");add.disabled=!can("canCreate");
  tools.append(add);page.append(tools);
  if(!current){page.append(project()?div("chat-start",el("h2","",can("canCreate")?t("Проєкт готовий до чату","Project ready to chat"):t("Підключіть провайдера","Connect a provider")),p(can("canCreate")?t("Створіть сесію й оберіть провайдера, модель та агента.","Create a session and select its provider, model, and agent."):t("Поки у профілі Hub немає доступної моделі з активним провайдером, повідомлення не надсилаються.","Messages cannot be sent until the Hub profile reports an enabled model and active provider.")),controls(can("discover")?link(t("Каталог рушія","Engine catalog"),()=>discoveryDialog()):null,view.capabilities?.canOAuth&&flow()?btn(t("Підключити провайдера","Connect a provider"),()=>flow().providerPanel(ctx()),"btn primary"):null)):div("chat-start",el("h2","",t("Створіть тестову сесію","Create a test session")),p(message())));return}
  const sid=current.id,persist=privateContext(sid);
  const row=div("row between wrap",el("small","",current.model.providerID+" / "+current.model.id+(current.model.variant?" · "+current.model.variant:"")+(current.agent?" · "+current.agent:"")),el("small","phase",phase(current.status)));
  row.setAttribute("role","status");page.append(row);
  const transcript=div("transcript");
  if(!current.messages.length)transcript.append(div("chat-start",p(project()?t("Напишіть запит. Перед надсиланням перевірте провайдера і текст.","Draft your prompt. Review the provider and text before sending."):t("Введіть приклад або оберіть тестовий сценарій.","Send a sample or choose a test scenario."))));
  appendHistory(transcript,current,sid);
  page.append(transcript);
  if(current.queue.length){page.append(el("small","",t("У черзі: ","Queued: ")+current.queue.length+" / 8"))}
  for(const item of current.queue)page.append(div("row between queued",el("small","",t("У черзі · ","Queued · ")+item.text),
   link(t("Скасувати в черзі","Cancel queued"),()=>call("cancel",{sid,mid:item.id}))));
  if(project()&&current.toolPolicy==="chosen-file"&&current.readFileLabel){
   const granted=String(current.readFileLabel),ws=view.workspace?.id;
   page.append(div("row between wrap",el("small","",t("Одноразові запити на читання: ","Ask to read: ")+granted),
    link(t("Відкликати доступ","Revoke file access"),()=>{
     openPanel(t("Заборонити читання цього файлу?","Disable reads of this file?"),el("strong","",granted),
      p(t("Майбутні запити буде відхилено. Це не відкликає інформацію, яку вже отримала модель.","Future requests will be rejected. Information already received by the model cannot be recalled.")),
      controls(link(t("Назад","Back"),()=>dialog.close()),btn(t("Заборонити читання","Disable reading"),()=>{
       if(view.current?.id!==sid||view.workspace?.id!==ws||view.current?.readFileLabel!==granted){dialog.close();return}
       return call("revokeReadFile",{sid,workspaceId:ws,confirm:true});
      },"btn danger")));
    })));
  }
  for(const req of current.pending){
   const allowed=project()&&req.canAllowOnce===true&&view.capabilities?.canAllowTools===true&&current.toolPolicy==="chosen-file"&&req.action==="read"&&arr(req.resources).length===1&&req.resources[0]===current.readFileLabel;
   const requestOnce=()=>{
    const ws=view.workspace?.id,file=current.readFileLabel,m=current.model;
    if(!allowed||!ws)return;
    openPanel(t("Дозволити одне читання?","Allow one read?"),
     el("strong","",file),p(t("Вміст цього файлу зможе отримати модель ","The contents of this file may be received by ")+m.providerID+" / "+m.id+"."),
     p(t("Цей дозвіл не поширюється на інші дії, файли або наступні запити.","This does not allow any other action, file, or future request.")),
     controls(link(t("Назад","Back"),()=>dialog.close()),btn(t("Дозволити це читання","Allow this read"),()=>{
      const v=view,match=arr(v.current?.pending).find(x=>x.id===req.id);
      if(!activeView()||v.workspace?.id!==ws||v.current?.id!==sid||v.current?.readFileLabel!==file||match?.canAllowOnce!==true||v.current?.model?.providerID!==m.providerID||v.current?.model?.id!==m.id||v.current?.model?.variant!==m.variant){dialog.close();return}
      return call("reply",{sid,rid:req.id,decision:"once",workspaceId:ws,confirm:true});
     },"btn primary")));
   };
   const decide=decision=>call("reply",{decision,sid,rid:req.id});
   page.append(div("permission",el("h3","",project()?(allowed?t("Запит на читання файлу","File read requested"):t("Запит інструмента заблоковано","Tool request blocked")):t("Тестовий запит дозволу","Simulated permission request")),
    div("access-summary",el("strong","",req.action),p(arr(req.resources).join(", "))),p(project()?(allowed?t("Перевірте файл та одержувача перед дозволом.","Review the file and recipient before allowing."):t("Для цього запиту немає дозволу. Його можна лише відхилити.","This operation is outside the granted scope. It can only be rejected.")):t("Дозвіл стосується лише цього запиту. Імітатор не відкриває файли.","This decision applies only to this request. The simulator does not open files.")),
    controls(btn(t("Відхилити","Reject"),()=>decide("reject")),project()?(allowed?btn(t("Переглянути запит","Review request"),requestOnce):null):req.canAllowOnce===false?null:btn(t("Дозволити раз","Allow once"),()=>decide("once")))));
  }
  const box=el("textarea","");box.maxLength=1600;box.rows=2;
  box.placeholder=project()?t("Запит до обраної моделі…","Message the selected model…"):t("Тестове повідомлення…","Test message…");
  box.setAttribute("aria-label",box.placeholder);
  const phaseStore=persist?hubChatDrafts.state(persist):null;
  let fromHome="";
  if(!drafts.get(sid)&&(!persist||phaseStore==="saved"))fromHome=globalThis.hubHome?.takeDraft?.()||"";
  box.value=drafts.get(sid)||fromHome;
  // An unacknowledged private read must never overwrite a previous draft or consume a Home handoff.
  box.disabled=Boolean(persist&&phaseStore==="loading");
  const canSend=()=>!box.disabled&&can("canPrompt")&&view.current?.id===sid&&current.queue.length<8&&box.value.trim()&&uncertain.get(sid)!==box.value;
  const count=el("small","chat-count");
  const unlock=link(t("Я перевірив історію · розблокувати повтор","I checked the history · unlock resend"),()=>{
   uncertain.delete(sid);notice="";paint();
  });
  const blocked=uncertain.get(sid)===box.value;
  if(blocked)page.append(unlock);
  const send=async()=>{
   if(writing||!canSend())return;
   const text=box.value;
   if(project()){flow()?.reviewPrompt(ctx(),sid,text);return}
   if(await call("prompt",{sid,text}))page.querySelector("textarea")?.focus();
  };
  const button=btn(current.active?t("У чергу","Queue"):t("Надіслати","Send"),send,"btn primary");
  const updateBox=()=>{drafts.set(sid,box.value);button.disabled=!canSend();count.textContent=box.value.length+" / 1600";unlock.hidden=uncertain.get(sid)!==box.value};
  box.oninput=()=>{updateBox();if(persist)hubChatDrafts.change(persist)};
  box.onkeydown=e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();send()}};
  updateBox();
  const presets=select(t("Сценарій","Scenario"),[["",t("Тестові сценарії","Test scenarios")],
    ["/permission",t("Дозвіл","Permission")],["/slow",t("Очікування","Wait")],["/reconnect",t("Обрив SSE","SSE disconnect")],
    ["/format",t("Код і зміни","Code and diff")],["/fail",t("Помилка","Error")],["/timeout",t("Втрата ACK","Lost ACK")]],"",value=>{if(value){box.value=value;box.oninput();box.focus()}presets.value=""});
  const attachments=box.disabled?null:content()?.attachmentPanel({sid,persist,changed:()=>{if(persist)hubChatDrafts.change(persist)},isCurrent:()=>activeView()&&view?.current?.id===sid,getDraft:()=>drafts.get(sid)??"",apply:next=>{if(activeView()&&view?.current?.id===sid){drafts.set(sid,next);paint()}}});
  page.append(div("composer",box,attachments,div("row between wrap",project()?el("small","",t("Потрібне підтвердження","Confirmation required")):presets,controls(count,current.active?
    btn(t("Зупинити","Stop"),()=>call("interrupt",{sid}),"btn danger"):null,button))));
  if(persist){const info=el("small","chat-storage-status");info.setAttribute("role","status");page.querySelector(".composer").append(info);
   persist.status(hubChatDrafts.state(persist));void hubChatDrafts.restore(persist);
   if(fromHome){
    const k=persist.ws+"\n"+sid;homePending.set(k,fromHome);
    Promise.resolve(hubChatDrafts.change(persist,true)).then(ok=>{
     if(ok&&homePending.get(k)===fromHome&&drafts.get(sid)===fromHome)globalThis.hubHome?.ackDraft?.(fromHome);
     if(homePending.get(k)===fromHome)homePending.delete(k);
    });
   }
  }
  const saved=scrollBySession.get(sid);
  transcript.scrollTop=saved==null?transcript.scrollHeight:saved;
  if(anchor?.sid===sid){const node=transcript.querySelector('.bubble[data-position="'+String(anchor.index)+'"]');if(node)transcript.scrollTop+=node.getBoundingClientRect().top-anchor.y;anchor=null}
  if(focused&&sameSession){box.focus({preventScroll:true});box.setSelectionRange(...caret)}
 }
 return {
  openWorkspace(){requestedWorkspace=true;if(activeView()&&view)openRequestedCatalog();else go("chat")},
  openCatalog(kind="models"){requestedCatalog=Object.hasOwn(sectionNames(),kind)?kind:"models";if(activeView()&&view)openRequestedCatalog();else go("chat")},
  mount(section){
   clearTimeout(poll);page=section;page.className="chat";last="";paint();
   call("state");
   // Back off while idle and stop polling entirely once we leave the page.
   const tick=async()=>{
    if(page!==section||!section.isConnected)return;
    if(!document.hidden&&!writing&&(!view||view.status!=="disconnected"))await call("state");
    if(page===section&&section.isConnected)poll=setTimeout(tick,
      document.hidden?2000:view?.current?.active?160:view?.status==="reconnecting"?350:real()?2100:1000);
   };
   wake=(delay)=>{if(page===section&&section.isConnected){clearTimeout(poll);poll=setTimeout(tick,delay)}};
   wake(400);
  }
 };
})();
