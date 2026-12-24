/** Trusted local presentation. No fetch, WebSocket, device, shell or credential APIs. */
const words={
uk:{read:"Показники",settings:"Налаштування",title:"Температури",eyebrow:"Системний монітор",intro:"Процесор і відеокарта в одному місці.",source:"Джерело не підключено",sourceMore:"Адаптер датчиків ще не підключений до Hub Core. Значення з’являться лише після реального зчитування.",cpu:"Процесор",gpu:"Відеокарта",core:"Ядра процесора",memory:"Пам’ять GPU",wait:"Немає даних",current:"Температура",trend:"Динаміка",waiting:"Очікує на перше зчитування",unit:"Одиниці",rate:"Оновлення",history:"Графіки",quick:"0,9 с",balanced:"1,5 с",calm:"2,5 с",show:"Показувати",hide:"Не показувати",desc:"Вибір зберігається для цього модуля, навіть якщо його вимкнути.",saving:"Збереження…",saved:"Збережено",failed:"Не збережено. Спробуйте ще раз.",labels:"Розділи температур",config:"Параметри відображення",state:"Стан датчиків"},
en:{read:"Readings",settings:"Settings",title:"Temperatures",eyebrow:"System monitor",intro:"CPU and GPU in one place.",source:"Source not connected",sourceMore:"The sensor adapter is not connected to Hub Core yet. Values will appear only after a real reading.",cpu:"Processor",gpu:"Graphics card",core:"CPU cores",memory:"GPU memory",wait:"No data",current:"Temperature",trend:"Trend",waiting:"Waiting for the first reading",unit:"Units",rate:"Refresh",history:"Charts",quick:"0.9 s",balanced:"1.5 s",calm:"2.5 s",show:"Show",hide:"Hide",desc:"These preferences stay with this module, even when you turn it off.",saving:"Saving…",saved:"Saved",failed:"Not saved. Please try again.",labels:"Temperature sections",config:"Display preferences",state:"Sensor status"}
};
const allowed={unit:["C","F"],refresh:["quick","balanced","calm"],graph:["show","hide"]};
const def={unit:"C",refresh:"balanced",graph:"show"};
function valid(s){return !!s&&Object.keys(allowed).every(k=>allowed[k].includes(s[k]));}
function el(tag,cls,value){const e=document.createElement(tag);if(cls)e.className=cls;if(value!=null)e.textContent=value;return e;}
const symbols={cpu:"M7 7h10v10H7zM3 9h4m-4 6h4m10-6h4m-4 6h4M9 3v4m6-4v4M9 17v4m6-4v4",gpu:"M3 6h16v12H3zM19 9h2v6h-2M6 18v2h5m2-2v2h3M9 10a2 2 0 1 0 0 4a2 2 0 0 0 0-4m5 0h2m-2 4h2",link:"M4 12h4l3-7 3 14 3-7h3",prefs:"M3 6h7m4 0h7M3 12h12m4 0h2M3 18h3m4 0h11M10 4v4m5 2v4M6 16v4"};
function icon(kind){const e=document.createElementNS("http://www.w3.org/2000/svg","svg");for(const [k,v] of Object.entries({viewBox:"0 0 24 24",width:20,height:20,fill:"none",stroke:"currentColor","stroke-linecap":"round","stroke-linejoin":"round","stroke-width":"1.65","aria-hidden":"true"}))e.setAttribute(k,String(v));const p=document.createElementNS(e.namespaceURI,"path");p.setAttribute("d",symbols[kind]);e.append(p);return e;}
let sheet;function style(){if(sheet?.isConnected)return;sheet=el("link");sheet.rel="stylesheet";sheet.href=new URL("./thermal.css",import.meta.url).href;document.head.append(sheet);}
export function mount(container,{language="uk",settings,save}={}){
 style();const t=words[language]??words.uk;let prefs=valid(settings)?{...settings}:{...def},active="read",disposed=false,busy=false;
 const root=el("section","thmod");root.setAttribute("aria-label",t.title);
 const hero=el("header","thmod-hero"),copy=el("div");copy.append(el("p","thmod-kicker",t.eyebrow),el("h1",null,t.title),el("p","thmod-intro",t.intro));
 const nav=el("div","thmod-tabs");nav.setAttribute("role","group");nav.setAttribute("aria-label",t.labels);
 const switches={};for(const key of ["read","settings"]){const b=el("button",null,t[key]);b.type="button";b.dataset.section=key;b.onclick=()=>{active=key;render();};switches[key]=b;nav.append(b);}
 hero.append(copy,nav);const body=el("div","thmod-body");root.append(hero,body);container.replaceChildren(root);
 function source(){const row=el("aside","thmod-status");const a=el("span","thmod-source-icon");a.append(icon("link"));const c=el("div");c.append(el("strong",null,t.source),el("p",null,t.sourceMore));row.append(a,c);return row;}
 function card(id){const c=el("article","thmod-card");c.dataset.device=id;const h=el("header","thmod-device"),symbol=el("span","thmod-symbol");
 symbol.append(icon(id));h.append(symbol,el("h2",null,t[id]),el("small","thmod-abbr",id.toUpperCase()));const value=el("div","thmod-value");value.append(el("span",null,"—"),el("small",null,"°"+prefs.unit));c.append(h,el("div","thmod-label",t.current),value);
 const foot=el("div","thmod-miniline");foot.append(el("span",null,id==="cpu"?t.core:t.memory),el("span",null,t.wait));c.append(foot);
 if(prefs.graph==="show"){const graph=el("div","thmod-chart");graph.append(el("span",null,t.trend),el("strong",null,t.waiting));c.append(graph);}return c;}
 function render(msg=""){
 if(disposed)return;for(const k of Object.keys(switches))switches[k].setAttribute("aria-pressed",String(k===active));body.replaceChildren();
 if(active==="read"){const pair=el("div","thmod-pair");pair.append(card("cpu"),card("gpu"));body.append(pair,source());return;}
 const pane=el("section","thmod-config");const he=el("header");he.append(icon("prefs"),el("h2",null,t.config));pane.append(he,el("p","thmod-intro",t.desc));
 for(const [k,opts] of Object.entries(allowed)){const line=el("div","thmod-row");const label={unit:t.unit,refresh:t.rate,graph:t.history}[k];line.append(el("strong",null,label));const grp=el("div","thmod-choices");grp.setAttribute("role","group");grp.setAttribute("aria-label",label);
 for(const opt of opts){const b=el("button",null,k==="unit"?"°"+opt:t[opt]);b.type="button";b.dataset.setting=k;b.dataset.value=opt;b.setAttribute("aria-pressed",String(prefs[k]===opt));b.disabled=busy||typeof save!=="function";b.onclick=async()=>{
 if(disposed||busy||prefs[k]===opt)return;const next={...prefs,[k]:opt};busy=true;render(t.saving);
 try{const saved=await save(next);if(!valid(saved)||Object.keys(next).some(key=>saved[key]!==next[key]))throw Error("not committed");prefs={...saved};busy=false;render(t.saved);if(!disposed)body.querySelector('[data-setting="'+k+'"][data-value="'+opt+'"]')?.focus({preventScroll:true});}
 catch{busy=false;render(t.failed);}};grp.append(b);}line.append(grp);pane.append(line);}
 const status=el("p","thmod-save",msg);status.setAttribute("role","status");pane.append(status);body.append(pane,source());
 }render();return{update(s){if(valid(s)){prefs={...s};render();}},dispose(){disposed=true;root.remove();}};
}
