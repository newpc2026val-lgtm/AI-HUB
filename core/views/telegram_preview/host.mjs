/** First-party offline preview for the three actual Rebuilt bot workspace sections.
    Pure DOM state, bundled hand-written examples. No messages leave this view. */
const T={
 uk:{title:"Чат-бот Telegram",kicker:"Робочий простір · Telegram",overview:"Огляд",moderation:"Модерація",settings:"Налаштування",demo:"Локальний макет",sub:"Розмова, правила й рішення в одному робочому просторі.",scope:"Підключення",off:"Не підключено",scopeInfo:"Бот не підключений. Цей розділ не читає чати та не змінює повідомлення в Telegram.",queue:"Черга перевірки",queueInfo:"Три короткі навчальні приклади. Ваші рішення залишаються лише у цьому вікні.",open:"Переглянути приклади",pending:"Очікують",reviewed:"Розглянуто",sample:"Приклад",report:"Сигнал",row:"Повідомлення",review:"Взяти на розгляд",allow:"Пропустити приклад",flag:"Позначити приклад",ignored:"Пропущено",flagged:"Позначено",reset:"Почати спочатку",clear:"Усі приклади розглянуто.",pick:"Виберіть приклад для розгляду.",stages:"Порядок перевірки",first:"Первинний відбір",firstInfo:"У робочому боті цей етап відбиратиме сумнівні повідомлення.",second:"Повторна оцінка",secondInfo:"Розглядає тільки відібрані приклади.",human:"Рішення оператора",humanInfo:"У цьому макеті останнє рішення завжди за вами.",rules:"Правила навчальної черги",rule1:"Реклама поза темою",rule2:"Образи й грубість",rule3:"Повторювані повідомлення",sample1:"Маю пропозицію, яка не стосується теми каналу.",sample2:"Де знайти правила цієї групи?",sample3:"Повторюю те саме повідомлення вчетверте.",signal1:"Можлива реклама",signal2:"Нейтральний запит",signal3:"Можливий повтор",policy:"Тільки перегляд",policyInfo:"Немає ключів, підключених моделей, реальних чатів або видалення. Тут можна випробувати порядок роботи.",mode:"Вигляд черги",all:"Усі приклади",unread:"Тільки нові",settingNote:"Змінює тільки цю демонстраційну сесію.",noPending:"Немає нових прикладів.",route:"Розділи чат-бота"},
 en:{title:"Telegram Chatbot",kicker:"Workspace · Telegram",overview:"Overview",moderation:"Moderation",settings:"Settings",demo:"Local preview",sub:"Conversations, rules and decisions in one workspace.",scope:"Connection",off:"Not connected",scopeInfo:"No bot is connected. This workspace cannot read chats or change Telegram messages.",queue:"Review queue",queueInfo:"Three short training examples. Decisions stay inside this view.",open:"Review examples",pending:"Pending",reviewed:"Reviewed",sample:"Example",report:"Signal",row:"Message",review:"Review",allow:"Allow example",flag:"Flag example",ignored:"Allowed",flagged:"Flagged",reset:"Start over",clear:"Every example has been reviewed.",pick:"Select an example to review.",stages:"Review sequence",first:"Initial screening",firstInfo:"In a connected bot, this step would flag questionable messages.",second:"Second assessment",secondInfo:"Reviews only the selected examples.",human:"Operator decision",humanInfo:"In this preview the final decision always belongs to you.",rules:"Training queue rules",rule1:"Off-topic promotion",rule2:"Insults or abuse",rule3:"Repeated messages",sample1:"I have an offer unrelated to this channel.",sample2:"Where can I find the group rules?",sample3:"I am sending the same message for the fourth time.",signal1:"Possible promotion",signal2:"Neutral question",signal3:"Possible duplicate",policy:"Preview only",policyInfo:"No keys, connected models, real chat messages or deletion. You can explore the review process here.",mode:"Queue view",all:"All examples",unread:"Only new",settingNote:"Affects only this demonstration session.",noPending:"No new examples.",route:"Chatbot sections"}
};
const sections=["overview","moderation","settings"],signals=["1","2","3"];
function el(tag,cls,val){const node=document.createElement(tag);if(cls)node.className=cls;if(val!=null)node.textContent=val;return node;}
function button(val,fn,cls=""){const node=el("button",cls,val);node.type="button";node.onclick=fn;return node;}
let sheet;function style(){if(sheet?.isConnected)return;sheet=el("link");sheet.rel="stylesheet";sheet.href=new URL("./telegram.css",import.meta.url).href;document.head.append(sheet);}
export function mount(container,{language="uk",initialSection="overview",onSectionChange}={}){
 style();const t=T[language]??T.uk;let tab=sections.includes(initialSection)?initialSection:"overview",selected=null,filter="all",gone=false;
 const state=new Map();const root=el("section","tg-work");root.setAttribute("aria-label",t.title);container.replaceChildren(root);
 function move(k,keyboardFocus=false){if(gone||!sections.includes(k))return;const prior=tab;tab=k;selected=null;render();if(keyboardFocus)root.querySelector('nav [data-section="'+k+'"]')?.focus({preventScroll:true});if(k!==prior)onSectionChange?.(k);}
 function tag(val){return el("span","tg-tag",val);}
 function section(title,...body){const s=el("section","tg-surface");s.append(el("h2",null,title),...body);return s;}
 function note(val){return el("p","tg-note",val);}
 function num(val,cap){const s=el("div","tg-num");s.append(el("strong",null,String(val)),el("span",null,cap));return s;}
 function overview(){
   const grid=el("div","tg-grid");const stats=el("div","tg-nums");stats.append(num(3-state.size,t.pending),num(state.size,t.reviewed));const action=button(t.open,()=>move("moderation",true),"tg-action");action.dataset.action="review";
   const queue=section(t.queue,stats,action),source=section(t.scope,tag(t.off),note(t.scopeInfo));
   grid.append(queue,source);return grid;
 }
 function moderation(){
   const wrap=el("div","tg-list-area"),heading=el("div","tg-line");heading.append(el("h2",null,t.queue),el("small","tg-notice",String(3-state.size)+" / 3"));wrap.append(heading);
   const list=el("div","tg-list");for(const id of signals){if(filter==="unread"&&state.has(id))continue;
    const row=button("",()=>{selected=id;render();root.querySelector('[data-result="ignored"]')?.focus({preventScroll:true});},"tg-example");row.dataset.sample=id;row.setAttribute("aria-pressed",String(selected===id));const body=el("span","tg-example-copy");body.append(el("strong",null,t["signal"+id]),el("span",null,t["sample"+id]));
    row.append(el("span","tg-id",id.padStart(2,"0")),body,el("small","tg-notice",state.has(id)?t[state.get(id)]:t.review));list.append(row);}
   if(!list.childElementCount)list.append(note(t.noPending));wrap.append(list);
   const detail=el("div","tg-review");detail.setAttribute("aria-live","polite");
   if(selected&&(!state.has(selected)||filter!=="unread")){detail.append(el("small","tg-label",t.sample+" "+selected),el("p","tg-msg",t["sample"+selected]));
    if(!state.has(selected)){const actions=el("div","tg-actions");for(const [res,lab] of [["ignored",t.allow],["flagged",t.flag]]){
      const b=button(lab,()=>{state.set(selected,res);selected=null;render();(root.querySelector(".tg-example")??root.querySelector(".tg-link"))?.focus({preventScroll:true});},"tg-action "+(res==="flagged"?"tg-quiet":""));b.dataset.result=res;actions.append(b);}detail.append(actions);}
    else detail.append(tag(t[state.get(selected)]));
   }else detail.append(note(state.size===3?t.clear:t.pick));wrap.append(detail);
   if(state.size){const b=button(t.reset,()=>{state.clear();selected=null;render();root.querySelector(".tg-example")?.focus({preventScroll:true});},"tg-link");b.dataset.action="reset";wrap.append(b);}return wrap;
 }
 function settings(){
   const grid=el("div","tg-grid"),flow=section(t.stages);
   for(const [i,key] of ["first","second","human"].entries()){const row=el("div","tg-stage"),c=el("div");c.append(el("strong",null,t[key]),note(t[key+"Info"]));row.append(el("span","tg-id",String(i+1).padStart(2,"0")),c);flow.append(row);}
   const choices=el("div","tg-tabs");choices.setAttribute("role","group");choices.setAttribute("aria-label",t.mode);
   for(const k of ["all","unread"]){const b=button(t[k],()=>{filter=k;render();root.querySelector('[data-filter="'+k+'"]')?.focus({preventScroll:true});});b.dataset.filter=k;b.setAttribute("aria-pressed",String(filter===k));choices.append(b);}
   const options=section(t.mode,choices,note(t.settingNote));grid.append(flow,options);
   const rules=el("div","tg-rule-tags");for(let i=1;i<=3;i++)rules.append(tag(t["rule"+i]));options.append(el("h3",null,t.rules),rules);return grid;
 }
 function render(){if(gone)return;root.replaceChildren();const hero=el("header","tg-hero"),txt=el("div");txt.append(el("h1",null,t.title),note(t.queueInfo));hero.append(txt,tag(t.demo));
   const nav=el("nav","tg-tabs");nav.setAttribute("aria-label",t.route);
   for(const k of sections){const b=button(t[k],()=>move(k,true));b.dataset.section=k;b.setAttribute("aria-pressed",String(tab===k));nav.append(b);}
   const body=el("div","tg-main");body.append(tab==="overview"?overview():tab==="moderation"?moderation():settings());
   const foot=el("aside","tg-foot");foot.append(el("strong",null,t.policy),note(t.policyInfo));root.append(hero,nav,body,foot);
 }render();return{select:move,dispose(){gone=true;state.clear();selected=null;root.remove();}};
}
