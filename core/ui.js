"use strict";
const $ = s => document.querySelector(s);
const dialog = $("dialog"), main = $("main");
let state, lang="uk", tab="catalog", query="", busy=false, timer;
const t=(ua,en)=>lang==="uk"?ua:en;
const paths={
 navChevron:"m6 9 6 6 6-6",telegram:"m3 11 18-8-4 18-5.5-6-3.7 3 .5-5 8.5-6.6-10.2 5.5z",
 language:"M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm-9 10h18M12 2c-4 4-4 16 0 20 4-4 4-16 0-20",palette:"M5.5 18.5A9 9 0 1 1 20 14H16a2 2 0 0 0-2 2l.5 2A2.8 2.8 0 0 1 12 21a9 9 0 0 1-6.5-2.5zM7 9h.01M10.5 6.5h.01M15 7h.01M17.5 10h.01",
 chat:"M4 4h16v13H9l-5 4zM8 9h8M8 13h5",
 models:"m12 3 8 4.5v9L12 21l-8-4.5v-9zm0 9 8-4.5M12 12 4 7.5m8 4.5v9",
 home:"M3 10 12 3l9 7v10H15v-7H9v7H3Z",
 modules:"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
 activity:"M2 12h5l3-9 4 18 3-9h5",check:"M4 12l5 5L20 6",
 star:"M12 2l3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1Z",
 search:"M17 10a7 7 0 1 0-14 0 7 7 0 1 0 14 0M15 15l6 6",
 close:"M6 6l12 12M6 18 18 6",settings:"M3 7h8m5 0h5M3 17h3m5 0h10M11 4h5v6h-5zM6 14h5v6H6z",
 sun:"M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10zm0-5v2m0 16v2M2 12h2m16 0h2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4",
 moon:"M20 14A9 9 0 0 1 10 3a9 9 0 1 0 10 11Z",
 refresh:"M20 10A8 8 0 1 0 19 17M20 4v6h-6",
 wave:"M0 31H14L23 21 31 28 48 5 56 33 69 18 77 24 90 10H108"
};
function el(tag,cls,...children){
 const e=document.createElement(tag);e.className=cls;
 for(const x of children) if(x!==null && x!==undefined)e.append(x);
 return e;
}
function icon(name,size=18){
 const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
 const path=document.createElementNS(svg.namespaceURI,"path");
 for(const [k,v] of Object.entries({width:size,height:size,viewBox:name==="wave"?"0 0 108 40":"0 0 24 24",fill:"none",stroke:"currentColor","stroke-width":1.8,"stroke-linecap":"round","stroke-linejoin":"round","aria-hidden":"true"}))svg.setAttribute(k,v);
 if(name==="wave")svg.setAttribute("class","wave");
 path.setAttribute("d",paths[name]);svg.append(path);return svg;
}
const div=(cls,...xs)=>el("div",cls,...xs), p=text=>el("p","",text);
function btn(label,action,cls="btn",hint=""){
 const b=el("button",cls,label);b.onclick=action;
 if(hint){b.title=hint;b.setAttribute("aria-label",hint)}return b;
}
function notify(text){
 clearTimeout(timer);$("#notice").textContent=text;
 timer=setTimeout(()=>$("#notice").textContent="",3500);
}
function go(route){
 dialog.close();
 if(location.hash==="#"+route)render();else location.hash=route;
}
async function request(event){
 if(prefFlight)await prefFlight;
 if(busy)return;busy=true;
 try{
  const res=await fetch(event?"/action":"/state",event?{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},body:JSON.stringify({...event,revision:state.revision})}:{});
  if(!res.ok)throw Error();
  state=await res.json();
  dialog.close();render();
  if(event?.op==="increment")Array.from(main.querySelectorAll(".counter")).find(b=>b.dataset.owner===event.id)?.focus();
 }catch{
  dialog.close();
  notify(t("Дію відхилено. Оновіть список і перевірте пакет.","Action rejected. Refresh and check the package."));
  if(!state)main.replaceChildren(btn(t("Повторити","Retry"),()=>request()));
 }finally{busy=false;queuePrefs()}
}
const act=(m,op)=>request({op,id:m.id,pin:m.pin});
let similarityView=null,similaritySlot=null,similarityVersion=null,similarityLanguage=null,thermalView=null,thermalSaving=false;
const TG="hub.telegram-preview",tgSections=["overview","moderation","settings"];
const tgName=k=>({overview:t("Огляд","Overview"),moderation:t("Модерація","Moderation"),settings:t("Налаштування","Settings")})[k];
const isTelegram=m=>m?.id===TG&&m.view?.type==="telegram-preview";
let telegramView=null,telegramSlot=null,telegramVersion=null,telegramLanguage=null,telegramKey=null,telegramExpanded=null;
const isWorkspace=m=>m?.local===true&&m.view?.type==="workspace";
let workspaceView=null,workspaceSaving=false;
const isThermal=m=>m?.id==="hub.temperatures" && m.view?.type==="temperatures";
const isSimilarity=m=>m?.id==="hub.model-similarity" && m.view?.type==="model-similarity";
const contributes=(m,slot)=>m.contributes.includes(slot+"@1");
function nav(){
 let rows=[["home",t("Головна","Home"),"home"],["chat",t("Чат","Chat"),"chat"],["models",t("Моделі","Models"),"models"],["modules",t("Модулі","Modules"),"modules"],
 ...state.items.filter(m=>m.enabled&&!isSimilarity(m)).map(m=>[m.id,m.name[lang],isTelegram(m)?"telegram":m.view.icon])];
 const index=id=>state.order.includes(id)?state.order.indexOf(id):9999;
 return rows.sort((a,b)=>index(a[0])-index(b[0]));
}
function openPanel(title,...body){
 const close=btn(icon("close"),()=>dialog.close(),"btn ghost",t("Закрити","Close"));
 dialog.replaceChildren(div("stack",div("row between",el("h2","",title),close),...body));
 dialog.setAttribute("aria-label",title);if(!dialog.open)dialog.showModal();
}
function palette(){
 const actions=state.items.filter(m=>m.enabled && contributes(m,"commands.palette"));
 if(!actions.length)return;
 openPanel(t("Команди","Commands"),...actions.map(m=>btn(m.name[lang]+" · "+m.command.label[lang],()=>act(m,"increment"))));
}
window.addEventListener("keydown",e=>{
 if(e.ctrlKey && e.code==="KeyK" && !dialog.open && state){e.preventDefault();palette()}
});
// Appearance is local to the Hub's own data store, not Windows.
const prefDefaults={theme:"dark",accent:"blue",language:"uk"};
const themeOptions=[["light","Біла","Light"],["warm","Тепла","Warm"],["graphite","Графіт","Graphite"],["dark","Темна","Dark"]];
const accentOptions=[["blue","Синій","Blue"],["sky","Блакитний","Sky"],["violet","Фіолетовий","Violet"],["green","Зелений","Green"],["teal","Бірюзовий","Teal"],["orange","Помаранчевий","Orange"],["pink","Рожевий","Pink"],["red","Червоний","Red"],["mono","Графітовий","Monochrome"]];
const languageOptions=[["uk","Українська","Українська"],["en","English","English"]];
let prefTarget=null,prefWriting=false,prefFlight=null;
function queuePrefs(){
 if(prefFlight||busy||thermalSaving||workspaceSaving||!prefTarget||!state)return;
 prefFlight=flushPrefs().finally(()=>{prefFlight=null;if(prefTarget&&!busy)queuePrefs()});
}
const getPrefs=()=>({...prefDefaults,...state?.preferences,...prefTarget});
function applyAppearance(v){
 const html=document.documentElement,d=html.dataset;
 if(d.theme!==v.theme)d.theme=v.theme;
 if(d.accent!==v.accent)d.accent=v.accent;
 lang=v.language;html.lang=lang;
 const quick=document.querySelector("footer .quick-theme");if(quick)quick.replaceChildren(icon(["dark","graphite"].includes(v.theme)?"sun":"moon"));
 for(const b of document.querySelectorAll("button[data-pref]")){
  const checked=b.dataset.value===v[b.dataset.pref];b.setAttribute("aria-pressed",String(checked));b.classList.toggle("selected",checked);
 }
 for(const [k,choices] of [["theme",themeOptions],["accent",accentOptions]]){
  const n=document.querySelector("[data-pref-name='"+k+"']"),row=choices.find(x=>x[0]===v[k]);if(n&&row)n.textContent=t(row[1],row[2]);
 }
}
function setPref(k,val){
 const before=getPrefs(),next={...before,[k]:val};if(before[k]===val)return;
 prefTarget=next;applyAppearance(next);
 if(k==="language")render(true);else if(k==="theme"&&!matchMedia("(prefers-reduced-motion:reduce)").matches){const s=main.querySelector("section");s?.animate([{filter:"blur(2px)",opacity:.94},{filter:"blur(0px)",opacity:1}],{duration:140,easing:"ease-out"})}
 queuePrefs();
}
async function flushPrefs(){
 if(prefWriting||busy||!prefTarget||!state)return;prefWriting=true;
 try{
  while(prefTarget){
   const v=prefTarget;let ok=false;
   for(let attempt=0;attempt<2;attempt++){
    const res=await fetch("/action",{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},body:JSON.stringify({op:"preferences",id:"",revision:state.revision,preferences:v})});
    if(res.ok){state=await res.json();ok=true;break}
    if(res.status!==409||attempt!==0)break;
    const fresh=await fetch("/state");if(!fresh.ok)break;state=await fresh.json();
   }
   if(!ok)throw Error("save");
   if(prefTarget===v)prefTarget=null;
  }
 }catch{prefTarget=null;applyAppearance(getPrefs());render();notify(t("Не вдалося зберегти вигляд. Повернуто збережені налаштування.","Appearance was not saved. Restored the saved settings."))}
 finally{prefWriting=false}
}
function settingsPage(s){
 s.classList.add("settings-page");
 const v=getPrefs();
 const choose=(key,row,cls,content)=>{
  const b=btn(content??t(row[1],row[2]),()=>setPref(key,row[0]),cls,t(row[1],row[2]));b.dataset.pref=key;b.dataset.value=row[0];return b;
 };
 const row=(ic,title,hint,control,stack=false)=>{
  const label=div("settings-label",el("h3","",title),typeof hint==="string"?p(hint):hint);
  return div("set-row"+(stack?" stacked":""),div("set-ic",icon(ic,17)),label,control);
 };
 const langs=div("language-tabs");
 for(const x of languageOptions)langs.append(choose("language",x,"language-choice"));
 const themes=div("theme-choices");
 for(const x of themeOptions){const swatch=div("theme-sample",el("i",""),el("b",""));swatch.dataset.preview=x[0];swatch.setAttribute("aria-hidden","true");
  const b=choose("theme",x,"theme-choice",swatch);b.append(el("span","",t(x[1],x[2])));themes.append(b)}
 const accents=div("accent-choices");
 for(const x of accentOptions){const dot=el("i","swatch-mark");dot.setAttribute("aria-hidden","true");const b=choose("accent",x,"accent-choice",dot);accents.append(b)}
 const currentName=key=>{const p=el("p","");p.dataset.prefName=key;return p};
 s.append(el("h2","settings-section-label",t("Вигляд","Appearance")),
   div("settings-group",
    row("language",t("Мова інтерфейсу","Interface language"),t("Вибирається вручну.","Choose your interface language."),langs),
    row("moon",t("Тема програми","App theme"),currentName("theme"),themes,true),
    row("palette",t("Акцентний колір","Accent color"),currentName("accent"),accents)),
   el("h2","settings-section-label",t("Робочий простір","Workspace")),
   div("settings-group",row("modules",t("Порядок пунктів","Navigation order"),t("Виберіть порядок пунктів на бічній панелі.","Arrange the items shown in your sidebar."),btn(t("Змінити","Reorder"),reorderDialog,"btn sm"))));
 s.append(el("h2","settings-section-label","OpenCode"),engineUpdatePanel());
 applyAppearance(v);
}

function engineUpdatePanel(){
 const group=el("details","engine-update-box remote-catalog"),sum=el("summary","remote-summary"),
   body=div("remote-body"),caption=el("span","remote-caption",t("Відкрити","Open"));
 sum.append(icon("refresh",16),el("strong","",t("Оновлення OpenCode","OpenCode updates")),caption);group.append(sum,body);
 const policyRows=[["manual","Лише вручну","Manual only"],["notify","Сповіщати","Notify me"],["stage","Готувати оновлення","Prepare updates"],["auto","Автоматично","Automatic"]];
 const reason=code=>({
   "engine-busy":t("Є активна сесія. Завершіть її, перш ніж перемикати версію.","A session is active. Finish it before switching versions."),
   "host-guard-required":t("Не вдалося перевірити стан рушія. Зміни не застосовано.","Could not verify engine state. No changes were applied."),
   "profile-migration-required":t("Потрібне окреме перенесення профілю. Версію не змінено.","The profile needs a separate migration. The version has not changed."),
   "legacy-profile-migration-required":t("Старий профіль потребує окремого перенесення. Автозаміна зупинена.","An older profile needs a separate migration. Automatic replacement was stopped."),
   "network-unavailable":t("Немає зв’язку. Встановлена версія не змінюється.","Offline. The installed version stays in place."),
   "publisher-not-verified":t("Видавця не підтверджено. Оновлення не застосовано.","Publisher verification failed. The update was not applied."),
   "canary-not-compatible":t("Перевірка сумісності не пройшла. Поточну версію збережено.","Compatibility check failed. The current version was kept."),
   "no-candidate":t("Нової версії для підготовки немає.","No new version to prepare."),
   "candidate-not-staged":t("Спочатку підготуйте нову версію.","Prepare the new version first."),
   "no-previous-release":t("Немає попередньої версії для відкату.","No previous version to restore."),
   "stale-revision":t("Стан змінився. Оновіть панель і перевірте ще раз.","State changed. Reopen the panel and check again.")
 })[code]||t("Не вдалося підтвердити дію. Спробуйте ще раз.","Could not confirm the operation. Please try again.");
 const states={
 "not-checked":["Ще не перевірено","Not checked yet"],"up-to-date":["Оновлень немає","Up to date"],
 available:["Доступне оновлення","Update available"],staged:["Версію підготовлено","Update prepared"],
 "waiting-for-idle":["Очікує завершення сесії","Waiting for an idle engine"],"migration-needed":["Потрібне перенесення профілю","Profile migration needed"],
 activated:["Нову версію застосовано","Update applied"],"rolled-back":["Повернуто попередню версію","Previous version restored"],error:["Помилка перевірки","Check failed"]};
 let snap=null,working=false,message="",serial=0;
 const read=async()=>{const n=++serial;working=true;draw();try{
   const r=await fetch("/engine-updates",{signal:AbortSignal.timeout(4500)});if(!r.ok)throw Error();
   const d=await r.json();if(n===serial)snap=valid(d)?d:null;
  }catch{if(n===serial)snap=null}finally{if(n===serial){working=false;if(group.isConnected)draw()}}};
 const valid=d=>d&&Number.isSafeInteger(d.revision)&&typeof d.active==="string"&&policyRows.some(x=>x[0]===d.policy);
 function draw(){
  if(!snap){body.replaceChildren(p(working?t("Читаємо збережений стан…","Reading local state…"):t("Оновлення рушія недоступні в цій збірці. Налаштування Hub не змінювалися.","Engine updates are unavailable in this build. Hub settings have not changed.")));return}
  const label=states[snap.status]||[t("Стан невідомий","Unknown state"),"Unknown state"],ver=div("update-version",el("strong","","OpenCode "+snap.active),el("span","module-status",t(...label)));
  const meta=div("update-versions");
  if(snap.candidate&&snap.candidate!==snap.active)meta.append(el("small","",t("Доступна: ","Available: ")+snap.candidate));
  if(snap.staged)meta.append(el("small","",t("Підготовлено: ","Prepared: ")+snap.staged));
  if(snap.previous)meta.append(el("small","",t("Попередня: ","Previous: ")+snap.previous));
  const policy=el("select","update-policy"),lbl=el("label","update-pref",el("span","",t("Режим оновлень","Update policy")),policy);policy.setAttribute("aria-label",t("Режим оновлень","Update policy"));
  for(const [val,ua,en] of policyRows){const opt=el("option","",t(ua,en));opt.value=val;opt.selected=val===snap.policy;policy.append(opt)}
  policy.disabled=working;policy.onchange=()=>send("setPolicy",{policy:policy.value});
  const acts=div("actions update-actions");
  const add=(label,op,off=false)=>{const b=btn(label,()=>send(op),"btn sm");b.disabled=working||off;acts.append(b)};
  add(t("Перевірити","Check"),"check");
  if(snap.candidate&&!snap.staged)add(t("Підготувати","Prepare"),"stage");
  if(snap.staged)add(t("Застосувати","Apply"),"activate");
  if(snap.canRollback)add(t("Відкотити","Roll back"),"rollback");
  const msg=el("p","remote-msg",message||(snap.error?reason(snap.error):""));msg.setAttribute("role","status");
  const migration=snap.profileMigration==="unavailable"?p(t("Якщо історію не можна безпечно перенести, Hub не перемикає версію.","Hub will not switch versions if session history cannot be safely migrated.")):null;
  body.replaceChildren(ver,...(meta.children.length?[meta]:[]),lbl,acts,...(migration?[migration]:[]),...(msg.textContent?[msg]:[]));
 }
 async function send(op,extra={}){
  if(working||!snap)return;working=true;serial++;message="";draw();
  try{const r=await fetch("/engine-updates",{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},body:JSON.stringify({op,revision:snap.revision,...extra}),signal:AbortSignal.timeout(115000)});
    const v=await r.json();if(valid(v))snap=v;if(!r.ok||v.ok===false)message=reason(v.error);}
  catch{message=t("Немає підтвердження. Перевірте стан повторно; дію не повторювали.","No confirmation. Reopen to check state; the action was not retried.")}
  finally{working=false;if(group.isConnected)draw()}
 }
 group.addEventListener("toggle",()=>{caption.textContent=group.open?t("Згорнути","Collapse"):t("Відкрити","Open");if(group.open&&!working)void read()});
 return group;
}
function reorderDialog(){
 const order=nav();
 const list=div("stack");
 function draw(){
  list.replaceChildren(...order.map(([id,name],i)=>{
   const move=d=>{const j=i+d;[order[i],order[j]]=[order[j],order[i]];draw()};
   const up=btn("↑",()=>move(-1),"btn sm",t("Вище","Move up")+" · "+name);
   const down=btn("↓",()=>move(1),"btn sm",t("Нижче","Move down")+" · "+name);
   up.disabled=i===0;down.disabled=i===order.length-1;
   return div("row between",name,div("row",up,down));
  }));
 }
 draw();
 openPanel(t("Навігація","Navigation"),list,btn(t("Зберегти порядок","Save order"),()=>request({id:"",op:"order",order:order.map(x=>x[0])}),"btn primary"));
}
function preview(m,real=false){
 if(isWorkspace(m))return div("preview preview-workspace",p(t("Локальна панель","Local panel")),div("row between",el("strong","",String(Array.isArray(m.view.fields)?m.view.fields.length:0)),icon(m.view.icon||"modules")),
   el("small","",t("Полів у модулі","Module fields")));
 if(isTelegram(m))return div("preview preview-telegram",p(t("Локальний попередній перегляд","Local preview")),div("row between",el("strong","",t("Чат-бот","Chatbot")),icon("telegram")),el("small","",t("Огляд · Модерація · Налаштування","Overview · Moderation · Settings")));
 if(isThermal(m))return div("preview preview-thermal",p(t("Процесор та відеокарта","CPU and GPU")),div("row between",el("strong","","CPU / GPU"),icon("activity")),el("small","",t("Огляд та налаштування","Overview and preferences")));
 if(isSimilarity(m))return div("preview preview-sim",div("row",icon("models"),el("strong","",t("1 або 3","1 or 3"))),el("small","",t("Запити для порівняння","Comparison prompts")));
 return div("preview",p(m.view.label[lang]),div("row between",el("strong","",String(real?m.value:12)),icon("wave")),
 el("small","",real?t("На цьому ПК","On this PC"):t("Приклад вигляду","Preview")));
}
function info(m){
 return div("module-info",div("icon",icon(isTelegram(m)?"telegram":m.view.icon,21)),div("",el("h3","",m.name[lang]),el("small","",(m.local?t("Локальний","Local"):t("Каталог","Catalog"))+" · v"+m.version)));
}
function primary(m){
 if(!m.valid)return btn(t("Перевірити","Check"),()=>request());
 if(!m.installed)return btn(t("Встановити","Install"),()=>act(m,"install"),"btn primary");
 if(!m.enabled)return btn(t("Увімкнути","Enable"),()=>act(m,"enable"),"btn primary");
 return btn(t("Відкрити","Open"),()=>go(isSimilarity(m)?"models":m.id),"btn primary");
}
const slotName=slot=>({
 "sidebar.items@1":t("Бічна панель","Sidebar"),"navigation.routes@1":t("Власна сторінка","Module page"),
 "home.cards@1":t("Картка на Головній","Home card"),"home.options@1":t("Опції на Головній","Home options"),
 "models.footer@1":t("На сторінці «Моделі»","Models page"),"commands.palette@1":t("Команди","Commands")
})[slot]||slot;
let pendingModuleDetails=null;
globalThis.hubModuleUI=Object.freeze({details(id){
 pendingModuleDetails=state?.items?.some(x=>x.id===id)?id:null;tab="catalog";query="";go("modules");
}});
function moduleStatus(m){
 const label=!m.valid?t("Пошкоджено","Damaged"):m.enabled?t("Увімкнено","Enabled"):m.installed?t("Вимкнено","Disabled"):t("Доступний","Available");
 return el("span","module-status"+(m.enabled&&m.valid?" live":""),label);
}
function details(m){
 const buttons=div("module-detail-actions",primary(m));
 if(m.enabled)buttons.append(btn(t("Вимкнути","Disable"),()=>act(m,"disable")));
 if(m.next)buttons.append(btn(t("Оновити до ","Update to ")+m.next,()=>act(m,"update")));
 if(m.previous)buttons.append(btn(t("Повернути ","Restore ")+m.previous,()=>act(m,"rollback")));
 if(isThermal(m)&&m.installed)buttons.append(btn(t("Видалити з Hub","Remove from Hub"),()=>openPanel(t("Видалити модуль?","Remove module?"),p(t("Модуль зникне з навігації. Його кеш і параметри залишаться на цьому ПК.","The module will leave navigation. Its cache and preferences stay on this PC.")),div("actions",btn(t("Скасувати","Cancel"),()=>details(m)),btn(t("Видалити з Hub","Remove from Hub"),()=>act(m,"uninstall"),"btn primary")))));
 openPanel(t("Про модуль","Module details"),div("module-details",
  div("module-head",info(m),moduleStatus(m)),p(m.summary[lang]),preview(m,!!m.installed),
  div("",el("h3","",t("Де з’явиться","Adds to")),div("module-slot-list",...m.contributes.map(x=>el("span","",slotName(x))))),
  div("",el("h3","",t("Доступ","Access")),p(isWorkspace(m)?t("Кожне поле зберігається тільки для цього локального модуля. Код автора не виконується.","Field values are saved only for this local module. No author-supplied code is executed."):isTelegram(m)?t("Локальний макет на прикладах. Без токена, мережі та доступу до повідомлень Telegram.","Local sample preview only. No token, network, or access to Telegram messages."):isThermal(m)?t("Параметри зберігаються на цьому ПК. Джерело датчиків підключається окремо.","Preferences stay on this PC. A sensor source is connected separately."):isSimilarity(m)?t("Еталони завантажуються з інтернету. Ваші відповіді залишаються на ПК.","Public references need internet. Your replies stay on this PC."):t("Власний лічильник. Без мережі й доступу до файлів.","Own counter only. No network or file access."))),
  el("small","",m.id+" · API "+m.hubApi+" · "+(m.local?"modules/local":t("Перевірка пакета: SHA-256","Package integrity: SHA-256"))),buttons));
}
function card(m){
 return div("card module-card",div("module-head",info(m),moduleStatus(m)),p(m.summary[lang]),preview(m,!!m.installed),
  div("module-actions",btn(t("Деталі","Details"),()=>details(m),"text"),
   m.next?btn("↑ "+m.next,()=>details(m),"text",t("Оновлення","Update")):null,primary(m)));
}
function privateCatalogPanel(){
 const panel=el("details","remote-catalog"),summary=el("summary","remote-summary"),
   body=div("remote-body"),desc=p(t("Читається лише збережений стан. До GitHub звертаємося за вашим натисканням.","Reads saved state only. GitHub is contacted only when you request it."));
 summary.append(icon("modules",16),el("strong","","GitHub"),el("span","dim",t("Приватний каталог","Private catalog")));
 panel.append(summary,body);let value=null,waiting=false,lastError="";
 const errors={
  "github-connection-needed":t("Потрібне захищене підключення GitHub. Не вводьте токен у Hub.","A secure GitHub connection is required. Do not enter a token in Hub."),
  "network-unavailable":t("Мережа недоступна. Раніше завантажені версії залишаються на ПК.","Network unavailable. Previously downloaded versions stay on this PC."),
  "stale-cache-revision":t("Каталог змінився. Перевірте список ще раз.","Catalog changed. Check the list again."),
  "package-integrity":t("Пакет не пройшов перевірку. Його не встановлено.","The package failed verification. It was not installed.")
 };
 async function local(){
   try{const r=await fetch("/module-catalog",{signal:AbortSignal.timeout(3000)});if(!r.ok)throw Error();const x=await r.json();if(!Array.isArray(x.entries)||!Number.isSafeInteger(x.revision))throw Error();value=x}
   catch{value=null}if(panel.isConnected)draw();
 }
 function draw(){
  const children=[desc];
  if(!value){children.push(p(t("З’єднання не налаштовано в цій збірці. Вбудовані модулі залишаються доступними.","This build has no catalog connection. Bundled modules are still available.")));body.replaceChildren(...children);return}
  const connected=value.connection==="native",cached=value.entries.filter(r=>r.cached).length;
  const status=div("remote-meta",el("span","tag"+(connected?" live":""),connected?t("Підключено через систему","Native connection"):t("Немає підключення","Not connected")),el("small","",t("На ПК: ","On this PC: ")+cached));
  const buttons=div("actions");const action=(label,op,extra={})=>{const b=btn(label,()=>run(op,extra),"btn sm");b.disabled=waiting;return b};
  buttons.append(action(t("Перевірити каталог","Check catalog"),"refresh"));
  if(value.canRollbackCatalog)buttons.append(action(t("Попередній каталог","Previous catalog"),"rollbackCatalog"));children.push(status,buttons);
  if(lastError){const err=el("p","remote-msg",lastError);err.setAttribute("role","status");children.push(err)}
  if(value.entries.length){const list=div("remote-packages");for(const r of value.entries.slice(0,120)){if(typeof r.id!=="string"||typeof r.version!=="string")continue;
   const m=state.items.find(x=>x.id===r.id),ident=div("remote-ident",el("strong","",m?.name?.[lang]||r.id),el("small","",r.id+" · v"+r.version));
   list.append(div("remote-pack",ident,r.cached?el("span","home-meta-pill",t("На ПК","Cached")):action(t("Завантажити","Download"),"download",{id:r.id,version:r.version})));
  }children.push(list)}
  body.replaceChildren(...children);
 }
 async function run(op,extra){
   if(waiting||!value)return;waiting=true;lastError="";draw();let updated=false;
   try{const r=await fetch("/module-catalog",{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},body:JSON.stringify({op,revision:value.revision,...extra}),signal:AbortSignal.timeout(35000)});
    const x=await r.json();if(Array.isArray(x.entries)&&Number.isSafeInteger(x.revision))value=x;
    if(!r.ok || x.ok===false){lastError=errors[x.error]||t("Дію не виконано. Попередній каталог збережено.","Action was not completed. The previous catalog was kept.")}
    else updated=op==="download";
   }catch{lastError=t("Не вдалося отримати підтвердження. Перевірте збережений стан; повтору не надсилали.","No confirmation. Check the saved state; nothing was retried.")}
   finally{waiting=false;if(panel.isConnected)draw()}
   if(updated&&panel.isConnected&&location.hash==="#modules")await request();
 }
 body.append(desc,p(t("Завантаження стану…","Reading local state…")));
 const status=el("small","remote-caption",t("Відкрити","Open"));summary.append(status);
 panel.addEventListener("toggle",()=>{if(panel.open&&!value&&!waiting)void local()});
 return panel;
}

function catalog(section){
 const grid=div("grid module-grid");
 function filter(){
  const rows=state.items.filter(m=>(tab==="catalog"?!m.local:tab==="local"?m.local:m.installed)&&
   (m.name[lang]+" "+m.summary[lang]+" "+m.id).toLowerCase().includes(query.trim().toLowerCase()));
  grid.className=rows.length?"grid module-grid":"stack";
  grid.replaceChildren(...rows.map(card));
  if(!rows.length)grid.append(div("empty",el("h3","",t("Список порожній","Nothing here yet")),
   p(query?t("Спробуйте іншу назву.","Try a different name."):tab==="local"?"modules/local/AGENTS.md":t("Виберіть модуль у каталозі.","Choose a module from the catalog.")),
   btn(t("До каталогу","Browse catalog"),()=>{tab="catalog";query="";render()})));
 }
 const search=el("input","");search.type="search";search.placeholder=t("Пошук модулів","Search modules");search.value=query;
 search.setAttribute("aria-label",search.placeholder);search.oninput=()=>{query=search.value;filter()};
 const tabs=div("tabs");
 for(const [key,name] of [["catalog",t("Каталог","Catalog")],["installed",t("Встановлені","Installed")],["local",t("Локальні","Local")]]){
  const b=btn(name,()=>{tab=key;query="";render()},tab===key?"selected":"");
  b.setAttribute("aria-pressed",tab===key);tabs.append(b);
 }
 section.append(div("tools",tabs,el("label","search",icon("search"),search)),grid,
 tab==="catalog"?privateCatalogPanel():el("p","note",tab==="local"?t("Локальні модулі залишаються на вашому ПК.","Local modules stay on this PC."):t("Модулі, встановлені у цьому Hub.","Modules installed in this Hub.")));
 filter();
}
function modelsPage(s){
 s.classList.add("models-page");
 const body=div("models-content"),conn=el("span","module-status",t("Перевіряємо…","Checking…"));
 const subtitle=p(t("Доступність у цьому Hub визначає профіль локального рушія.","Availability in this Hub comes from the local engine profile."));
 const engine=div("models-engine",div("models-engine-head",div("module-info",div("icon",icon("models",20)),div("",el("h2","","OpenCode"),subtitle)),conn),body);
 const jump=what=>{if(typeof chatHost?.openCatalog==="function")chatHost.openCatalog(what);else go("chat")};
 const action=(label,what,primary=false)=>btn(label,()=>jump(what),"btn sm"+(primary?" primary":""));
 s.append(engine);
 const off=()=>{conn.textContent=t("Вимкнено","Disconnected");
   body.replaceChildren(div("models-empty",icon("chat",20),div("",el("strong","",t("Рушій не підключено","Engine not connected")),
   p(t("Відкрийте Чат, щоб обрати робочу папку або переглянути локальний рушій. Сам перехід нічого не запускає.","Open Chat to choose a workspace or inspect the local engine. Opening it will not start anything."))),
   action(t("Відкрити чат","Open chat"),"models",true)))};
 async function read(){
  try{const r=await fetch("/engine",{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},body:'{"op":"overview"}',signal:AbortSignal.timeout(4500)});
   if(!r.ok)throw Error();const v=await r.json();if(!engine.isConnected)return;
   if(v.connected!==true){off();return}
   const simulated=v.engine==="synthetic",sandbox=v.engine==="opencode-offline",real=v.engine==="opencode-workspace";
   conn.classList.toggle("live",real);conn.textContent=simulated?t("Імітатор","Simulator"):sandbox?t("Ізольований огляд","Isolated inspection"):real?t("Підключено","Connected"):t("Стан невідомий","Unknown state");
   const records=Array.isArray(v.catalog?.models)?v.catalog.models:[],prov=Array.isArray(v.catalog?.providers)?v.catalog.providers:[];
   // Only the native adapter can confirm a real Hub workspace model. Never treat a catalog description as an entitlement.
   const ready=real?records.filter(x=>x.readyForHub===true):[];
   const partial=Boolean(v.discovery?.errors?.models||v.discovery?.errors?.providers);
   const note=sandbox?t("В ізольованому огляді ваші акаунти не завантажуються.","Isolated inspection does not load your accounts."):simulated?t("Демо-дані не підтверджують доступу до реальних моделей.","Simulator data does not establish access to real models."):partial?t("Каталог прочитано не повністю; статус інших моделей не підтверджено.","The catalog is incomplete; other models are unconfirmed."):t("Модель з’явиться тут, коли профіль Hub підтвердить її доступність.","A model appears here when the Hub profile confirms its availability.");
   const summary=div("model-summary",el("h3","",ready.length?t("Готові моделі","Ready models"):t("Немає підтверджених моделей","No confirmed models")),el("small","",real&&ready.length?String(ready.length):""));
   const list=div("active-models");
   for(const m of ready.slice(0,4)){const provider=prov.find(x=>x.id===m.providerID);list.append(div("active-model",icon("models",15),el("strong","",String(m.name||m.id)),el("small","",String(provider?.name||m.providerID))))}
   body.replaceChildren(summary,...(ready.length?[list]:[p(note)]),div("actions",action(t("Усі моделі","Inspect models"),"models"),action(t("Провайдери","Providers"),"providers"),action(t("Агенти","Agents"),"agents")));
  }catch{if(engine.isConnected){conn.textContent=t("Не підтверджено","Unconfirmed");body.replaceChildren(p(t("Не вдалося прочитати локальний стан. Вхід та провайдерів не запускали.","Could not read local state. No sign-in or provider calls were started.")),btn(t("Повторити","Retry"),()=>void read(),"btn sm"))}}
 }
 void read();
}
function render(preserveModel=false){
 const tgLive=state.items.find(m=>m.enabled&&m.valid&&isTelegram(m)),savedLang=getPrefs().language;
 if(telegramView&&(!tgLive||tgLive.version!==telegramVersion||telegramLanguage!==savedLang)){
   telegramView.dispose?.();telegramSlot=telegramView=telegramVersion=telegramLanguage=telegramKey=null;
 }
 if(workspaceView){workspaceView.dispose?.();workspaceView=null}
 if(thermalView){thermalView.dispose?.();thermalView=null}
 const selectedSimilarity=state.items.find(m=>isSimilarity(m)&&m.enabled&&m.valid);
 if(similarityView&&(!selectedSimilarity||selectedSimilarity.version!==similarityVersion)){similarityView.dispose?.();similarityView=similaritySlot=similarityVersion=similarityLanguage=null}
 applyAppearance(getPrefs());
 const hash=location.hash.slice(1)||"home",part=hash.startsWith(TG+"/")?hash.slice(TG.length+1):null,
   tgSection=tgSections.includes(part)?part:"overview",route=tgSections.includes(part)?TG:hash,rows=nav(),active=route==="settings"?["settings",t("Налаштування","Settings"),"settings"]:rows.find(r=>r[0]===route);
 if(!active){location.replace("#modules");return}
 document.documentElement.lang=lang;
 $("nav").setAttribute("aria-label",t("Навігація","Navigation"));$("#core-version").textContent="Core "+state.core;
 const nodes=[];
 for(const [id,name,ic] of rows){
  const isTG=id===TG;
  const b=btn(el("span","nav-ic",icon(ic)),()=>{if(isTG)telegramExpanded=true;go(id)},"nav-item"+(id===route?" active":"")+(isTG?" nav-telegram":""),name);
  b.append(el("span","",name));if(id===route)b.setAttribute("aria-current","page");
  if(!isTG){nodes.push(b);continue}
  const expanded=telegramExpanded??route===TG,head=div("module-nav-head",b),sub=div("module-subnav");
  sub.id="telegram-navigation";sub.hidden=!expanded;
  const toggle=btn(icon("navChevron",12),()=>{telegramExpanded=toggle.getAttribute("aria-expanded")!=="true";toggle.setAttribute("aria-expanded",String(telegramExpanded));sub.hidden=!telegramExpanded;
    const hint=telegramExpanded?t("Згорнути розділи Telegram","Collapse Telegram sections"):t("Розгорнути розділи Telegram","Expand Telegram sections");toggle.title=hint;toggle.setAttribute("aria-label",hint)}, "module-nav-toggle",
   expanded?t("Згорнути розділи Telegram","Collapse Telegram sections"):t("Розгорнути розділи Telegram","Expand Telegram sections"));
  toggle.setAttribute("aria-expanded",String(expanded));toggle.setAttribute("aria-controls",sub.id);head.append(toggle);
  for(const key of tgSections){const item=btn(tgName(key),()=>{telegramExpanded=true;go(TG+"/"+key)},"nav-sub-item");
   item.dataset.tgKey=key;if(route===TG&&key===tgSection)item.setAttribute("aria-current","page");sub.append(item)}
  nodes.push(head,sub);
 }
 $("nav").replaceChildren(...nodes);
 globalThis.hubHome?.sidebar?.();
 const gear=btn(icon("settings"),()=>go("settings"),"btn ghost sm gear"+(route==="settings"?" active":""),t("Налаштування","Settings"));
 if(route==="settings")gear.setAttribute("aria-current","page");
 const isDark=["dark","graphite"].includes(getPrefs().theme);
 $("footer").replaceChildren(div("row",gear,
  btn(icon(isDark?"sun":"moon"),()=>setPref("theme",["dark","graphite"].includes(getPrefs().theme)?"light":"dark"),"btn ghost sm quick-theme",t("Тема","Theme")),
  btn(lang==="uk"?"EN":"UA",()=>setPref("language",lang==="uk"?"en":"uk"),"btn ghost sm language-jump",t("Змінити мову","Change language"))));
 const actions=div("actions");
 if(state.items.some(m=>m.enabled && contributes(m,"commands.palette")))actions.append(btn(t("Команди","Commands")+" · Ctrl K",palette,"btn ghost sm"));
 actions.append(btn(icon("refresh"),()=>request(),"btn",t("Оновити список","Refresh list")));
 const s=el("section","",el("header","",el("h1","",active[1]),actions));
 main.replaceChildren(s);
 for(const code of new Set(state.issues))s.append(el("p","note",({
  conflict:t("Конфлікт ID. Пріоритет має каталог.","ID collision. Catalog takes priority."),
  integrity:t("Пакет пошкоджено. Виконання заблоковано.","Damaged package blocked."),
  local:t("Локальний пакет відхилено. Перевірте маніфест.","Local package rejected. Check its manifest."),
  catalog:t("Не вдалося перевірити каталог.","Catalog check failed.")
 })[code]));
 if(route==="settings")return settingsPage(s);
 if(route==="chat")return chatHost.mount(s);
 if(route==="modules"){
  catalog(s);if(pendingModuleDetails){const id=pendingModuleDetails;pendingModuleDetails=null;const m=state.items.find(x=>x.id===id);if(m)details(m)}return;
 }
 if(route==="models"){
  modelsPage(s);
  const item=state.items.find(m=>isSimilarity(m)&&m.enabled&&m.valid);if(!item)return;
  if(similaritySlot&&similarityView){s.append(similaritySlot);if(similarityLanguage!==lang){similarityView.setLanguage?.(lang);similarityLanguage=lang}return}
  const slot=div("hub-similarity-slot");slot.dataset.slot="models.footer@1";s.append(slot);
  import("/similarity/host.mjs").then(({mount})=>{if(!slot.isConnected)return;similarityView=mount(slot,{language:lang});similaritySlot=slot;similarityVersion=item.version;similarityLanguage=lang;return similarityView.ready?.()}).catch(()=>{if(slot.isConnected)slot.replaceChildren(p(t("Не вдалося відкрити модуль.","Could not open module.")),btn(t("Повторити","Retry"),()=>render()))});return;
 }
 const telegram=state.items.find(m=>m.id===route&&m.enabled&&m.valid&&isTelegram(m));
 if(telegram){
  s.classList.add("telegram-page");s.querySelector(":scope>header")?.remove();
  if(telegramSlot&&telegramView){s.append(telegramSlot);if(telegramKey!==tgSection){telegramKey=tgSection;telegramView.select?.(tgSection)}return}
  const host=div("hub-telegram-slot");s.append(host);
  const sync=key=>{if(!tgSections.includes(key)||!host.isConnected)return;telegramKey=key;
   history.replaceState(null,"","#"+TG+"/"+key);for(const b of document.querySelectorAll(".nav-sub-item[data-tg-key]")){if(b.dataset.tgKey===key)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current")}};
  import("/telegram-preview/host.mjs").then(({mount})=>{if(!host.isConnected)return;telegramView=mount(host,{language:lang,initialSection:tgSection,onSectionChange:sync});telegramSlot=host;telegramVersion=telegram.version;telegramLanguage=lang;telegramKey=tgSection})
   .catch(()=>{if(host.isConnected)host.replaceChildren(p(t("Не вдалося відкрити модуль.","Could not open module.")),btn(t("Повторити","Retry"),()=>render()))});return;
 }
 const localSpace=state.items.find(m=>m.id===route&&m.enabled&&m.valid&&isWorkspace(m));
 if(localSpace){
  s.classList.add("local-workspace-page");s.querySelector(":scope>header")?.remove();
  const host=div("hub-local-workspace");s.append(host);
  const save=async (field,value)=>{
    if(!host.isConnected||workspaceSaving||typeof field!=="string")throw Error("unavailable");
    if(prefFlight)await prefFlight;if(busy||!host.isConnected)throw Error("unavailable");workspaceSaving=true;
    try{const r=await fetch("/action",{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},
       body:JSON.stringify({op:"workspace-set",id:localSpace.id,revision:state.revision,pin:localSpace.pin,field,value}),signal:AbortSignal.timeout(5000)});
     if(!r.ok)throw Error("not committed");const d=await r.json();if(!Number.isSafeInteger(d.revision)||!Array.isArray(d.items))throw Error("unknown");
     const row=d.items.find(m=>m.id===localSpace.id);if(!row?.controls)throw Error("missing");state=d;return row.controls;
    }finally{workspaceSaving=false;queuePrefs()}
  };
  import("/workspace/host.mjs").then(({mount})=>{if(host.isConnected)workspaceView=mount(host,{module:localSpace,language:lang,save})}).catch(()=>{if(host.isConnected)host.replaceChildren(p(t("Не вдалося відкрити панель.","Could not open local panel.")),btn(t("Повторити","Retry"),()=>render()))});
  return;
 }
 const thermal=state.items.find(m=>m.id===route&&m.enabled&&m.valid&&isThermal(m));
 if(thermal){
  s.classList.add("thermal-page");s.querySelector(":scope >header")?.remove();
  const host=div("hub-thermal-slot");s.append(host);
  const save=async settings=>{
   if(!host.isConnected||thermalSaving)return false;
   if(prefFlight)await prefFlight;
   if(busy||!host.isConnected)return false;
   thermalSaving=true;
   try{const r=await fetch("/action",{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},body:JSON.stringify({op:"thermal-settings",id:thermal.id,revision:state.revision,settings}),signal:AbortSignal.timeout(4500)});
    if(!r.ok)throw Error();const d=await r.json();if(!Number.isSafeInteger(d.revision)||!Array.isArray(d.items))throw Error();state=d;
    const item=state.items.find(m=>m.id===thermal.id);if(!item?.settings)throw Error();return item.settings;
   }catch{if(host.isConnected)notify(t("Не вдалося зберегти параметри датчиків. Перевірте стан ще раз.","Sensor preferences were not saved. Please check again."));return false}
   finally{thermalSaving=false;queuePrefs()}
  };
  import("/thermal/host.mjs").then(({mount})=>{if(host.isConnected)thermalView=mount(host,{language:lang,settings:thermal.settings,save})}).catch(()=>{if(host.isConnected)host.replaceChildren(p(t("Не вдалося відкрити модуль.","Could not open module.")),btn(t("Повторити","Retry"),()=>render()))});return;
 }
 const home=route==="home";if(home)globalThis.hubHome?.mount(s,state);
 const rowsHere=state.items.filter(m=>m.enabled&&m.command&&(home?contributes(m,"home.cards"):m.id===route));
 const grid=div("grid");s.append(grid);
 if(home){
  for(const m of state.items.filter(x=>x.enabled&&x.valid&&isWorkspace(x)&&contributes(x,"home.cards"))){
   const fields=Array.isArray(m.view.fields)?m.view.fields:[],summary=div("local-home-values");
   for(const f of fields.filter(f=>f.type==="toggle"||f.type==="choice").slice(0,2)){
    const v=m.controls?.[f.id],text=f.type==="toggle"?(v===true?t("Увімкнено","On"):t("Вимкнено","Off")):(f.options?.find(o=>o.id===v)?.label?.[lang]||"—");
    summary.append(div("local-home-value",el("span","",f.label?.[lang]||f.id),el("strong","",text)));
   }
   const b=btn(t("Відкрити","Open"),()=>go(m.id),"text");grid.append(div("card local-home-card",info(m),summary,b));
  }
 }
 for(const m of rowsHere){
  const action=btn(m.command.label[lang],()=>act(m,"increment"),"btn primary counter");
  action.dataset.owner=m.id;
  grid.append(div("card",info(m),preview(m,true),action,
   btn(home?t("Відкрити","Open"):t("Керувати модулем","Manage module"),()=>home?go(m.id):details(m),"text")));
 }
 if(!home){
  const parent=rowsHere[0];
  const region=div("grid");
  region.dataset.slot="module."+route+".extras@1";
  for(const m of state.items.filter(x=>x.enabled && x.attachTo===parent.id))
  {
   const add=btn(m.command.label[lang],()=>act(m,"increment"),"btn counter");
   add.dataset.owner=m.id;
   region.append(div("card",info(m),preview(m,true),add));
  }
  if(region.children.length)s.append(el("h3","note",t("Додаткові картки","Extra cards")),region);
 }
 if(!home && !rowsHere.length)s.append(div("empty",el("h2","",t("Додайте першу картку","Add your first card")),p(t("Увімкніть модуль, щоб бачити його тут.","Enable a module to see it here.")),btn(t("До модулів","Browse modules"),()=>go("modules"),"btn primary")));
}
window.addEventListener("hashchange",()=>{dialog.close();if(state){render();main.focus()}});
request().then(()=>{
 if(state)fetch("/ready",{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},body:"{}"}).catch(()=>{});
});
