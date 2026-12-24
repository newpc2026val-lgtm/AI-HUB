"use strict";
/* All actions here are triggered by a deliberate gesture. The native host owns
 * the folder picker, official OAuth endpoints, destination validation and keys.
 * Renderer receives only display labels, opaque IDs and capabilities. */
globalThis.hubChatConnection=(()=>{
 const row=(a,b)=>div("row between wrap",el("small","",a),el("strong","",b));
 const group=(...x)=>div("actions",...x);
 const muted=(label,handler)=>btn(label,handler,"btn ghost sm");
 const back=(open)=>muted(t("Назад","Back"),open);
 const list=v=>Array.isArray(v)?v:[];
 function choosePanel(ctx){
  const {get,call,settings,active}=ctx;
  if(active&&!active())return;
  const selected=get().workspace || null;
  const choose=async()=>{dialog.close();if(await call("chooseWorkspace")&&(!active||active())&&!dialog.open)choosePanel(ctx)};
  function consent(){
   const w=get().workspace;
   if(!w?.id)return choosePanel(ctx);
   openPanel(t("Підключити робочу папку?","Connect workspace?"),
    row(t("Обрана папка","Selected folder"),w.label),
    p(t("Hub запустить локальний OpenCode для цього проєкту. Вибирайте папку, з якою агенту можна працювати.","Hub will start local OpenCode for this project. Choose a folder the agent is allowed to work in.")),
    p(t("Це не надсилає запит моделі й не входить у жоден акаунт.","This does not send a model request or sign into an account.")),
    group(back(()=>choosePanel(ctx)),btn(t("Підключити папку","Connect folder"),()=>{
     if(get().workspace?.id!==w.id){choosePanel(ctx);return}
     dialog.close();call("connect",{engine:"opencode-workspace",workspaceId:w.id,confirm:true});
    },"btn primary")));
  }
  openPanel(t("Робочий проєкт","Project workspace"),
   row(t("Робоча папка","Working folder"),selected?.label||t("Не вибрано","Not selected")),
   p(t("Оберіть папку у вікні Windows. Вибір не запускає рушій. Підключення підтверджується окремо.","Choose a folder in Windows. Selecting it does not launch the engine; connection is a separate step.")),
   group(muted(selected?t("Змінити папку","Change folder"):t("Вибрати папку","Choose folder"),choose),
    selected?.id?btn(t("Переглянути підключення","Review connection"),consent,"btn primary"):null));
 }
 function providerPanel(ctx){
  const {get,call,settings}=ctx,v=get(),c=v.connection||{};
  const fixture=v.engine==="synthetic";
  if(!v.connected||!v.capabilities?.canOAuth){settings();return}
  const attempt=c.attempt||null, methods=list(c.methods);
  const states={pending:t("Очікує завершення входу","Waiting for sign-in"),complete:t("Вхід підтверджено","Sign-in confirmed"),
   expired:t("Час минув","Expired"),failed:t("Не вдалося підтвердити","Could not confirm"),cancelled:t("Скасовано","Cancelled")};
  const pending=attempt?.status==="pending";
  const run=async(op,args={})=>{if(await call(op,args)&&(!ctx.active||ctx.active())&&!dialog.open){if(get().capabilities?.canOAuth)providerPanel(ctx);else settings()}};
  if(pending){
   const sim=attempt.simulation===true;
   const destination=typeof attempt.host==="string"?attempt.host:"";
   const showConfirm=()=>{
    const latest=get().connection?.attempt;
    if(latest?.status!=="pending"||latest.host!==attempt.host||latest.simulation!==attempt.simulation){providerPanel(ctx);return}
    openPanel(sim?t("Тестове підтвердження","Simulated confirmation"):t("Відкрити сторінку входу?","Open the sign-in page?"),
     sim?p(t("Сценарій імітатора: браузер не відкриється, особисті дані не потрібні.","Simulator only: no browser opens and no personal information is needed.")):
      row(t("Адреса, перевірена хостом","Host-validated destination"),destination),
     !sim?p(t("Вхід виконується на сторінці провайдера у браузері. Не вставляйте пароль, код або токен у Hub.","Complete sign-in on the provider’s browser page. Do not paste a password, code, or token into Hub.")):null,
     group(back(()=>providerPanel(ctx)),btn(sim?t("Підтвердити імітацію","Confirm simulation"):t("Відкрити у браузері","Open in browser"),()=>run("openOAuth",{confirm:true}),"btn primary")));
   };
   openPanel(fixture?t("Тестовий вхід","Simulated sign-in"):t("Вхід у провайдера","Provider sign-in"),
    div("tag",states.pending),destination?row(t("Сайт","Website"),destination):null,
    typeof attempt.instructions==="string"&&attempt.instructions?p(attempt.instructions):null,
    p(t("Статус перевіряється лише за вашим натисканням.","Sign-in status is checked when you ask.")),
    group(attempt.canOpen&&(sim||destination)?btn(sim?t("Імітувати відкриття","Simulate opening"):t("Переглянути адресу","Review destination"),showConfirm,"btn primary"):null,
     muted(t("Перевірити стан","Check status"),()=>run("pollOAuth")),muted(t("Скасувати вхід","Cancel sign-in"),()=>run("cancelOAuth"))));
   return;
  }
  const integrations=list(v.catalog?.integrations).filter(o=>o&&typeof o.id==="string"&&o.id&&typeof(o.name||o.id)==="string");
  const input=el("input","session-name");input.type="search";input.maxLength=120;
  input.placeholder=t("Знайти інтеграцію…","Find an integration…");input.setAttribute("aria-label",input.placeholder);
  const pick=el("select","chat-select");pick.setAttribute("aria-label",t("Інтеграція","Integration"));
  const inspect=btn(t("Переглянути способи входу","Inspect sign-in methods"),()=>{if(pick.value)return run("connectionMethods",{integrationID:pick.value})},"btn sm");
  const methodsBox=div("stack"),info=el("small","");
  function populateMethods(){
   methodsBox.replaceChildren();
   if(!pick.value||pick.value!==c.integrationID)return;
   if(!methods.length){methodsBox.append(p(t("Доступних способів входу не знайдено.","No available sign-in methods reported.")));return}
   for(const m of methods){
    const canBegin=m.canBegin===true&&typeof m.id==="string";
    const begin=()=>{
     const selected=pick.value,method=m.id;
     if(selected!==get().connection?.integrationID)return;
     openPanel(t("Розпочати вхід?","Start sign-in?"),
      row(t("Інтеграція","Integration"),pick.selectedOptions[0]?.text||selected),row(t("Спосіб","Method"),m.label||m.type||m.id),
      p(fixture?t("Це лише тестовий сценарій без облікових даних.","This is a simulation without account credentials."):
       t("Hub попросить офіційний рушій підготувати вхід. Браузер не відкриється до окремого підтвердження.","Hub will ask the official engine to prepare sign-in. The browser does not open until a separate confirmation.")),
      group(back(()=>providerPanel(ctx)),btn(t("Підготувати вхід","Prepare sign-in"),()=>run("beginOAuth",{integrationID:selected,methodID:method,confirm:true}),"btn primary")));
    };
    methodsBox.append(div("row between wrap",el("span","",m.label||m.type||m.id),
      canBegin?muted(t("Продовжити","Continue"),begin):el("small","",t("Не підтримується в Hub","Not supported in Hub"))));
   }
  }
  function fill(){
   const q=input.value.toLocaleLowerCase().trim();
   const rows=integrations.filter(x=>((x.name||"")+" "+x.id).toLocaleLowerCase().includes(q));
   // The first 80 options stay compact; search always spans the full catalog.
   const limited=rows.slice(0,80);
   const previous=rows.find(x=>x.id===c.integrationID);
   if(previous&&!limited.some(x=>x.id===previous.id))limited.unshift(previous);
   pick.replaceChildren(...limited.map(o=>new Option(o.name||o.id,o.id,false,o.id===c.integrationID)));
   info.textContent=t("У довіднику: ","Directory matches: ")+rows.length+(rows.length>80?t(" · уточніть пошук"," · refine to see all"):"");
   inspect.disabled=!pick.value;populateMethods();
  }
  input.oninput=fill;pick.onchange=populateMethods;fill();
  const success=attempt&&states[attempt.status]?div("tag"+(attempt.status==="complete"?" live":""),states[attempt.status]):null;
  openPanel(fixture?t("Тестовий вхід","Simulated sign-in"):t("Підключення провайдера","Provider connection"),
   success,p(fixture?t("Локальна імітація. Жодних справжніх входів або запитів.","Local simulation. No real sign-in or model requests."):
    t("Каталог містить описи можливих інтеграцій, а не список уже підключених акаунтів.","The catalog lists available integrations, not accounts already connected.")),
   typeof c.connectedCount==="number"?row(t("Підтверджені підключення","Reported connections"),String(c.connectedCount)):null,
   input,el("label","stack",t("Інтеграція","Integration"),pick),info,inspect,methodsBox,back(settings));
 }
 function reviewPrompt({get,call},sid,text){
  const v=get(),cur=v.current;
  if(v.engine!=="opencode-workspace"||v.capabilities?.canPrompt!==true||cur?.id!==sid)return;
  const ws=v.workspace,model=cur.model;
  if(!ws?.id||!model?.id||!model?.providerID)return;
  openPanel(t("Надіслати запит провайдеру?","Send this request to the provider?"),
   row(t("Папка","Folder"),ws.label),row(t("Провайдер / модель","Provider / model"),model.providerID+" / "+model.id),
   cur.agent?row(t("Агент","Agent"),String(cur.agent)):null,
   el("details","discovery-record",el("summary","session-result",t("Переглянути точний текст","Review exact text")),p(text)),
   p(t("Провайдер отримає запит і може списати квоту або кошти. Відповідь не надає автоматичних дозволів на інструменти.","The provider will receive this request and may charge your quota or account. No tool permissions are granted automatically.")),
   group(muted(t("Назад до чернетки","Back to draft"),()=>dialog.close()),btn(t("Підтвердити надсилання","Confirm send"),()=>{
    const fresh=get();
    if(fresh.engine!=="opencode-workspace"||fresh.current?.id!==sid||fresh.workspace?.id!==ws.id||
      fresh.current?.model?.id!==model.id||fresh.current?.model?.providerID!==model.providerID){dialog.close();return}
    return call("prompt",{sid,text,confirm:true});
   },"btn primary")));
 }
 return Object.freeze({choosePanel,providerPanel,reviewPrompt});
})();
/* Uses only what the selected engine actually reports. Opening controls never mutates a session. */
globalThis.hubChatSession=(()=>{
 const list=v=>Array.isArray(v)?v:[];
 const g=(...xs)=>div("actions",...xs),stack=(...xs)=>div("stack",...xs),back=fn=>btn(t("Назад","Back"),fn,"btn ghost sm");
 const row=(label,value)=>div("row between wrap",el("small","",label),el("strong","",String(value)));
 const options=(e,items,wanted)=>{e.replaceChildren(...items.map(([id,name])=>new Option(name,id,false,id===wanted)))};
 function idle(ctx,sid){const v=ctx.get();return ctx.active()&&v.connected&&v.current?.id===sid&&!v.current.active&&!v.current.queue.length}
 const BRANDS=[[ /^(gpt-|o[134](?:-|$)|openai$)/,"openai"],[/^claude(?:-|$)/,"claude"],[/^deepseek(?:-|$)/,"deepseek"],[/^gemini(?:-|$)/,"gemini"],[/^grok(?:-|$)/,"grok"],[/^qwen(?:[2-4]|-|$)/,"qwen"],[/^glm(?:-|$)/,"zai"],[/^kimi(?:-|$)/,"kimi"],[/^minimax(?:-|$)/,"minimax"],[/^mimo(?:-|$)/,"xiaomimimo"],[/^hunyuan(?:-|$)/,"hunyuan"],[/^llama(?:[2-4]|-|$)/,"meta"],[/^step(?:-|$)/,"stepfun"]];
 function brandKey(id){const tail=String(id||"").toLowerCase().split("/").at(-1);return BRANDS.find(([pattern])=>pattern.test(tail))?.[1]||null}
 function brand(id){
  const val=brandKey(id),slot=el("span","chat-brand");
  if(!val){slot.append(icon("models",18));return slot}
  const mark=el("img","chat-model-mark");mark.alt=val;mark.width=18;mark.height=18;
  mark.onerror=()=>{slot.replaceChildren(icon("models",18))};
  mark.src="/similarity/assets/"+val+".svg";slot.append(mark);return slot;
 }
 function picker(ctx,kind,c,done){
  const v=ctx.get(),models=list(v.catalog?.models),providers=list(v.catalog?.providers),agents=list(v.catalog?.agents);
  const searchable=kind==="models"?models.map(m=>({id:m.id,name:m.name||m.id,provider:m.providerID,detail:providers.find(o=>o.id===m.providerID)?.name||m.providerID,
   ok:m.enabled===true&&(v.engine!=="opencode-workspace"||m.readyForHub===true)&&providers.some(o=>o.id===m.providerID&&o.activation!=="disabled")})):
   agents.map(a=>({id:a.id||a.name,name:a.name||a.id,detail:a.mode||"",ok:a.hidden!==true&&["all","primary"].includes(a.mode)}));
  const cmp=new Intl.Collator(lang,{numeric:true,sensitivity:"base"});searchable.sort((a,b)=>Number(b.ok)-Number(a.ok)||cmp.compare(a.name,b.name));
  const search=el("input","session-name");search.type="search";search.maxLength=160;search.placeholder=t("Назва, ID або провайдер…","Name, ID or provider…");search.setAttribute("aria-label",search.placeholder);
  const by=el("select","chat-select");by.setAttribute("aria-label",t("Фільтр провайдера","Provider filter"));
  options(by,[["",t("Усі провайдери","All providers")],...providers.map(p=>[p.id,p.name||p.id])],"");
  const out=div("chat-pick-results"),count=el("small","chat-pick-count");count.setAttribute("role","status");let limit=40;
  const norm=s=>String(s||"").normalize("NFKC").toLocaleLowerCase();
  const results=()=>[...out.querySelectorAll(".chat-pick-result:not(:disabled)")];
  function fill(){
   const terms=norm(search.value).trim().split(/\s+/).filter(Boolean);
   const data=searchable.filter(x=>(!by.value||by.value===x.provider)&&terms.every(y=>norm([x.id,x.name,x.detail,x.provider].join(" ")).includes(y)));
   count.textContent=t("Доступно: ","Available: ")+data.filter(x=>x.ok).length+" / "+data.length;out.replaceChildren();
   for(const x of data.slice(0,limit)){
    const selected=kind==="models"?c.model===x.id&&c.provider===x.provider:c.agent===x.id;
    const b=btn(el("span","row",kind==="models"?brand(x.id):el("span","chat-brand",icon("activity",18)),
     stack(el("strong","",x.name),el("small","chat-pick-meta",x.detail+(x.name!==x.id?" · "+x.id:""))),
     !x.ok?el("small","chat-pick-state",t("Недоступно","Unavailable")):selected?el("small","chat-pick-state",t("Обрано","Selected")):null),
     ()=>{if(x.ok&&ctx.active()&&ctx.get().current?.id===c.sid)done(kind==="models"?{...c,model:x.id,provider:x.provider,variant:""}:{...c,agent:x.id})},"chat-pick-result");
    b.disabled=!x.ok;b.setAttribute("aria-pressed",String(selected));out.append(b);
   }
   if(!data.length)out.append(p(t("Збігів немає.","No matches.")));
   if(data.length>limit)out.append(btn(t("Показати ще","Show more"),()=>{limit+=40;fill()},"btn ghost sm"));
  }
  const esc=e=>{if(e.key==="Escape"){e.preventDefault();e.stopPropagation();done(c);return true}return false};
  search.oninput=by.onchange=()=>{limit=40;fill()};
  search.onkeydown=e=>{if(esc(e)||e.isComposing)return;const first=results()[0];if(!first)return;
   if(e.key==="ArrowDown"){e.preventDefault();first.focus()}else if(e.key==="Enter"){e.preventDefault();first.click()}};
  out.onkeydown=e=>{if(esc(e))return;const all=results(),i=all.indexOf(document.activeElement);if(i<0)return;
   const d=e.key==="ArrowUp"?-1:e.key==="ArrowDown"?1:e.key==="Home"?-all.length:e.key==="End"?all.length:0;
   if(d){e.preventDefault();all[Math.max(0,Math.min(all.length-1,i+d))].focus()}};
  fill();openPanel(kind==="models"?t("Вибір моделі","Choose a model"):t("Вибір агента","Choose an agent"),search,kind==="models"?by:null,count,out,
    p(t("Виберіть варіант і підтвердьте зміну в параметрах сесії.","Choose an option, then confirm the change in session options.")),back(()=>done(c)));
  search.focus({preventScroll:true});
 }

 function preferences(ctx,choice={}){
  const v=ctx.get(),cur=v.current;if(!cur)return;
  const sid=cur.id,live=v.engine==="opencode-workspace";if(choice.sid&&choice.sid!==sid)return;
  const providers=list(v.catalog?.providers).filter(p=>p.activation!=="disabled");
  const models=list(v.catalog?.models).filter(m=>m.enabled===true&&(!live||m.readyForHub===true)&&providers.some(p=>p.id===m.providerID));
  const agents=list(v.catalog?.agents).filter(a=>a.hidden!==true&&["all","primary"].includes(a.mode)&&(a.id||a.name));
  const make=(label)=>{const e=el("select","chat-select");e.setAttribute("aria-label",label);return e};
  const provider=make(t("Провайдер","Provider")),model=make(t("Модель","Model")),variant=make(t("Варіант моделі","Model variant")),agent=make(t("Агент сесії","Session agent"));
  options(provider,providers.filter(p=>models.some(m=>m.providerID===p.id)).map(p=>[p.id,p.name||p.id]),choice.provider||cur.model?.providerID);
  options(agent,agents.map(a=>[a.id||a.name,a.name||a.id]),choice.agent||cur.agent||"");
  const modelSave=btn(t("Змінити модель","Change model"),()=>{
   if(!idle(ctx,sid))return;
   const m=models.find(x=>x.id===model.value&&x.providerID===provider.value);
   if(!m)return;const choice={id:m.id,providerID:m.providerID};
   if(variant.value){if(!list(m.variants).includes(variant.value))return;choice.variant=variant.value}
   return ctx.call("switchModel",{sid,model:choice});
  },"btn sm");
  const agentSave=btn(t("Змінити агента","Change agent"),()=>{
   if(idle(ctx,sid)&&agents.some(a=>(a.id||a.name)===agent.value))return ctx.call("switchAgent",{sid,agent:agent.value});
  },"btn sm");
  const vField=el("label","stack",t("Варіант моделі","Model variant"),variant);
  const available=()=>models.filter(x=>x.providerID===provider.value);
  const variants=()=>{const m=available().find(x=>x.id===model.value),items=list(m?.variants).filter(x=>typeof x==="string");
   options(variant,[["",t("Стандартний","Default")],...items.map(x=>[x,x])],Object.hasOwn(choice,"variant")?choice.variant:cur.model?.id===model.value&&cur.model?.providerID===provider.value?cur.model.variant||"":"");
   vField.hidden=!items.length;modelSave.disabled=!idle(ctx,sid)||!m;};
  const fill=()=>{options(model,available().map(m=>[m.id,m.name||m.id]),choice.model||cur.model?.id);variants()};
  fill();provider.onchange=fill;model.onchange=variants;agentSave.disabled=!idle(ctx,sid)||!agents.length;
  const pick=kind=>picker(ctx,kind,{sid,provider:provider.value,model:model.value,variant:variant.value,agent:agent.value},saved=>preferences(ctx,saved));
  openPanel(t("Параметри сесії","Session options"),row(t("Сесія","Session"),cur.title),
   !idle(ctx,sid)?p(t("Модель та агента можна змінити, коли завершиться поточна відповідь і спорожніє черга.","Change the model and agent after the current response and queue finish.")):null,
   g(btn(t("Знайти модель…","Find a model…"),()=>pick("models"),"btn sm"),btn(t("Знайти агента…","Find an agent…"),()=>pick("agents"),"btn ghost sm")),
   el("label","stack",t("Провайдер","Provider"),provider),el("label","stack",t("Модель","Model"),model),vField,modelSave,
   el("label","stack",t("Агент сесії","Session agent"),agent),agentSave,
   g(btn(t("Змінені файли","Changed files"),()=>filesPanel(ctx),"btn ghost sm"),btn(t("Про проєкт","About project"),()=>projectPanel(ctx),"btn ghost sm")));
 }
 function filesPanel(ctx){
  const cur=ctx.get().current;if(!cur)return;
  const sid=cur.id,files=list(cur.files),status=cur.filesState||"not-requested";
  const refresh=btn(t("Оновити список змін","Refresh change summary"),async()=>{
   if(ctx.get().current?.id!==sid)return;
   const ok=await ctx.call("sessionDiff",{sid});if(ok&&ctx.active()&&!dialog.open&&ctx.get().current?.id===sid)filesPanel(ctx);
  },"btn sm");
  const input=el("input","session-name");input.type="search";input.setAttribute("aria-label",t("Пошук файлу","Find a file"));input.placeholder=t("Знайти файл…","Find a file…");
  const frame=div("stack session-results"),count=el("small","");count.setAttribute("role","status");
  let limit=30;const clean=x=>typeof x==="string"&&!/^(?:[\\/]|[A-Za-z]:)/.test(x)&&!x.split(/[\\/]/).includes("..");
  const safe=files.filter(f=>clean(f?.file)),statuses={modified:t("Змінено","Modified"),deleted:t("Видалено","Deleted"),added:t("Додано","Added"),renamed:t("Перейменовано","Renamed")};
  function fill(){
   const rows=safe.filter(f=>f.file.toLocaleLowerCase().includes(input.value.trim().toLocaleLowerCase()));
   count.textContent=t("У відповіді рушія: ","Reported by engine: ")+safe.length+" · "+t("Знайдено: ","Matches: ")+rows.length;
   frame.replaceChildren(...rows.slice(0,limit).map(f=>div("row between wrap discovery-row",el("span","",f.file),el("small","",(statuses[f.status]||t("Зміни","Changed"))+" · +"+f.additions+" / −"+f.deletions))));
   if(rows.length>limit)frame.append(btn(t("Показати ще","Show more"),()=>{limit+=30;fill()},"btn ghost sm"));
  }
  input.oninput=()=>{limit=30;fill()};fill();
  openPanel(t("Змінені файли","Changed files"),row(t("Сесія","Session"),cur.title),
   p(status==="unavailable"?t("Рушій не надав список. Це не означає, що змін немає.","The engine did not return a list. This does not mean there are no changes."):
    status==="not-requested"?t("Список ще не запитували. Огляд не відкриває файли.","The summary has not been requested. This view does not open any files."):
    safe.length?t("Відносні назви та кількість змінених рядків з OpenCode. Вміст файлів не завантажується.","Relative names and changed line counts from OpenCode. No file contents are loaded."):
    t("Рушій не повідомив про змінені файли цієї сесії.","The engine reported no changed files for this session.")),
   status==="ready"&&safe.length?stack(input,count,frame):null,g(back(()=>preferences(ctx)),refresh));
 }
 function projectPanel(ctx){
  const v=ctx.get(),pi=v.project||{},sid=v.current?.id;
  const show=async()=>{const ok=await ctx.call("projectInfo");if(ok&&ctx.active()&&!dialog.open&&ctx.get().current?.id===sid)projectPanel(ctx)};
  const names=list(pi.worktrees).filter(x=>typeof x==="string");
  openPanel(t("Про проєкт","About project"),p(pi.state==="ready"?t("Дані лише з цього робочого простору.","Information from this workspace only."):
   pi.state==="unavailable"?t("Інформація недоступна.","Information unavailable."):t("Інформацію ще не завантажували.","Project information has not been requested.")),
   pi.state==="ready"?stack(row(t("Назва","Name"),pi.name||"—"),row(t("Контроль версій","Version control"),pi.vcs||t("Не вказано","Not reported")),
    row(t("Робочі дерева","Worktrees"),pi.registered?names.length:t("Немає підтвердженої реєстрації","Registration not confirmed")),
    ...names.slice(0,30).map(s=>el("small","",s))):null,
   g(back(()=>preferences(ctx)),btn(t("Оновити інформацію","Refresh information"),show,"btn sm")));
 }
 return Object.freeze({preferences,brandKey});
})();
