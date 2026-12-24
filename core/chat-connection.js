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
