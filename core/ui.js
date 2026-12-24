"use strict";
const $ = s => document.querySelector(s);
const dialog = $("dialog"), main = $("main");
let state, lang="uk", tab="catalog", query="", busy=false, timer;
const t=(ua,en)=>lang==="uk"?ua:en;
const paths={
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
 }finally{busy=false;if(prefTarget)void flushPrefs()}
}
const act=(m,op)=>request({op,id:m.id,pin:m.pin});
let similarityView=null;
const isSimilarity=m=>m?.id==="hub.model-similarity" && m.view?.type==="model-similarity";
const contributes=(m,slot)=>m.contributes.includes(slot+"@1");
function nav(){
 let rows=[["home",t("Головна","Home"),"home"],["chat",t("Чат","Chat"),"chat"],["modules",t("Модулі","Modules"),"modules"],
 ...state.items.filter(m=>m.enabled).map(m=>isSimilarity(m)?["models",t("Моделі","Models"),"models"]:[m.id,m.name[lang],m.view.icon])];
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
let prefTarget=null,prefWriting=false;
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
 if(k==="language")render();else if(k==="theme"&&!matchMedia("(prefers-reduced-motion:reduce)").matches){const s=main.querySelector("section");s?.animate([{filter:"blur(2px)",opacity:.94},{filter:"blur(0px)",opacity:1}],{duration:140,easing:"ease-out"})}
 void flushPrefs();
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
 applyAppearance(v);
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
 if(isSimilarity(m))return div("preview preview-sim",div("row",icon("models"),el("strong","",t("1 або 3","1 or 3"))),el("small","",t("Запити для порівняння","Comparison prompts")));
 return div("preview",p(m.view.label[lang]),div("row between",el("strong","",String(real?m.value:12)),icon("wave")),
 el("small","",real?t("На цьому ПК","On this PC"):t("Приклад вигляду","Preview")));
}
function info(m){
 return div("row",div("icon",icon(m.view.icon,23)),div("",el("h3","",m.name[lang]),el("small","",(m.local?t("Локальний","Local"):"Hub Core")+" · v"+m.version)));
}
function primary(m){
 if(!m.valid)return btn(t("Перевірити","Check"),()=>request());
 if(!m.installed)return btn(t("Встановити","Install"),()=>act(m,"install"),"btn primary");
 if(!m.enabled)return btn(t("Увімкнути","Enable"),()=>act(m,"enable"),"btn primary");
 return btn(t("Відкрити","Open"),()=>go(isSimilarity(m)?"models":m.id),"btn primary");
}
function details(m){
 const buttons=div("actions",primary(m));
 if(m.enabled)buttons.append(btn(t("Вимкнути","Disable"),()=>act(m,"disable")));
 if(m.next)buttons.append(btn(t("Оновити до ","Update to ")+m.next,()=>act(m,"update")));
 if(m.previous)buttons.append(btn(t("Повернути ","Restore ")+m.previous,()=>act(m,"rollback")));
 openPanel(t("Про модуль","Module details"),info(m),p(m.summary[lang]),preview(m),
 el("h3","",t("Де з’явиться","Adds to")),p(m.contributes.map(slot=>({
 "sidebar.items@1":t("Бічна панель","Sidebar"),
 "navigation.routes@1":t("Власна сторінка","Module page"),
 "home.cards@1":t("Картка на Головній","Home card"),
 "home.options@1":t("Опції на Головній","Home options"),"models.footer@1":t("На сторінці «Моделі»","Models page"),
 "commands.palette@1":t("Команди","Commands")
 })[slot]).join(" · ")),
 el("h3","",t("Доступ","Access")),p(isSimilarity(m)?t("Через інтернет завантажуються еталони. Відповіді залишаються на ПК.","Public references need internet. Replies stay on your PC."):t("Власний лічильник. Без мережі й доступу до файлів.","Own counter only. No network or file access.")),
 el("small","",m.id+" · API "+m.hubApi+" · "+(m.local?"modules/local":t("Тестовий каталог · SHA-256","Test catalog · SHA-256"))),buttons);
}
function card(m){
 const label=!m.valid?t("Пошкоджено","Damaged"):m.enabled?t("Увімкнено","Enabled"):m.installed?t("Вимкнено","Disabled"):t("Доступний","Available");
 return div("card",info(m),p(m.summary[lang]),preview(m),div("row between wrap",div("tag"+(m.enabled?" live":""),label),
 m.next?btn("↑ "+m.next,()=>details(m),"text",t("Оновлення","Update")):null),
 div("row between wrap",btn(t("Деталі","Details"),()=>details(m),"text"),primary(m)));
}
function catalog(section){
 const grid=div("grid");
 function filter(){
  const rows=state.items.filter(m=>(tab==="catalog"?!m.local:tab==="local"?m.local:m.installed)&&
   (m.name[lang]+" "+m.summary[lang]+" "+m.id).toLowerCase().includes(query.trim().toLowerCase()));
  grid.className=rows.length?"grid":"stack";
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
 el("p","note",t("Локальний тестовий каталог · Без підключення до GitHub","Local test catalog · GitHub disconnected")));
 filter();
}
function render(){
 if(similarityView){similarityView.dispose?.();similarityView=null}
 applyAppearance(getPrefs());
 const route=location.hash.slice(1)||"home", rows=nav(), active=route==="settings"?["settings",t("Налаштування","Settings"),"settings"]:rows.find(r=>r[0]===route);
 if(!active){location.replace("#modules");return}
 document.documentElement.lang=lang;
 $("nav").setAttribute("aria-label",t("Навігація","Navigation"));$("#core-version").textContent="Core "+state.core;
 $("nav").replaceChildren(...rows.map(([id,name,ic])=>{
  const b=btn(el("span","nav-ic",icon(ic)),()=>go(id),"nav-item"+(id===route?" active":""),name);
  b.append(el("span","",name));if(id===route)b.setAttribute("aria-current","page");return b;
 }));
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
 if(route==="modules")return catalog(s);
 if(route==="models"){
  const item=state.items.find(m=>isSimilarity(m)&&m.enabled&&m.valid);if(!item)return;
  const slot=div("hub-similarity-slot");slot.dataset.slot="models.footer@1";s.append(slot);
  import("/similarity/host.mjs").then(({mount})=>{if(!slot.isConnected)return;similarityView=mount(slot,{language:lang});return similarityView.ready?.()}).catch(()=>{if(slot.isConnected)slot.replaceChildren(p(t("Не вдалося відкрити модуль.","Could not open module.")),btn(t("Повторити","Retry"),()=>render()))});return;
 }
 const home=route==="home";if(home)globalThis.hubHome?.mount(s,state);
 const rowsHere=state.items.filter(m=>m.enabled&&(home?contributes(m,"home.cards"):m.id===route));
 const grid=div("grid");s.append(grid);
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
