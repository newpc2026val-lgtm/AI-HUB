// A live UI timeline, not video and not a sequence of synthetic DOM clicks.
// Pure snapshots drive the same workspace, chat composer and Settings components.
// The isolated story never passes an agent ID, user draft or profile write.
import {html, useState, useEffect, useLayoutEffect, useRef, Icon, prefs, cx, applyAccent} from "./lib.js";
import {getLang,getLangMode,getDetected,useLang} from "./i18n.js";
const KEY="orbit:cinema:1";
export const L=(uk,en)=>getLang()==="en"?en:uk;
const scenes=[
 ["hello",2650,.64,"sparkles","Робота в одному вікні","Work in one window","Задачі, чати та вигляд програми. Ось як усе поєднується.","Tasks, chats and appearance. See how they fit together."],
 ["workspace",4300,.45,"panel-left","Робочий простір","Workspace","Розгорніть панель, щоб знайти чати й папки. Вона завжди на тому самому місці.","Open the pinned section to find chats and folders."],
 ["name-folder",4100,.22,"folder-plus","Папка для проєкту","A folder for a project","Дайте папці назву. Чати одного проєкту залишаться разом.","Give the folder a name. Keep the chats for one project together."],
 ["folder",3150,.42,"folder-open","Поверніться до ідеї","Pick up an idea","У папці легко знайти потрібний чат і продовжити, де зупинились.","Find the right chat and pick up where you left off."],
 ["draft",6000,.67,"square-pen","Чернетка в чаті","A draft in chat","Наберіть думку. У цьому показі текст лишається тут, без надсилання.","Write an idea. In this demo it stays here, without sending."],
 ["settings",3700,.50,"settings","Вигляд під рукою","Appearance at hand","Меню акаунта внизу відкриває налаштування та вигляд Hub.","The account menu at the bottom opens settings and appearance."],
 ["accent",4050,.43,"palette","Свій акцент","Make it yours","Оберіть відтінок або градієнт. Цей колір змінюється лише для показу.","Choose a color or gradient. This preview changes the color only for the demo."],
 ["done",2850,.74,"circle-check","Тепер ваша черга","Now it’s your turn","Показ завершено. Ваші чати, чернетка й налаштування залишилися без змін.","The tour is finished. Your chats, draft and settings are unchanged."]
];
const total=scenes.reduce((n,a)=>n+a[1],0);
export const tourDuration=total;
const byStep=key=>scenes.findIndex(row=>row[0]===key);
export function frameAt(ms){
 let i=0, time=Math.max(0,ms);
 while(i<scenes.length-1 && time>=scenes[i][1])time-=scenes[i++][1];
 const [step,duration,cut]=scenes[i];
 const phase=Math.max(0,Math.min(1,time/duration));
 const typed = step==="name-folder" || step==="draft" ? Math.floor(Math.max(0, Math.min(1,(phase-.24)/(cut>.4?cut-.24:.56)))*60) : 0;
 return {at:i,step,phase,typed,action:phase>=cut,
        exit:ms>=total-410,done:ms>=total};
}
export function CountryLanguage(){
 useLang();
 const state=getDetected(),mode=getLangMode();
 if(mode!=="auto"||!state.native)return null;
 const status=state.lookup;
 const body=status==="failed"?L("Перевірка не вдалася. Використовується регіон пристрою.","The check didn’t finish. The device region is still used."):
  status==="ok"?L("Мову підібрано за країною IP. Можете змінити її вручну.","The language was chosen by IP country. You can change it manually."):
  status==="busy"?L("Визначаємо країну…","Checking the country…"):
  L("Без інтернету Hub використовує регіон пристрою. Перевірка країни через Country.is необов’язкова.","Offline, Hub uses the device region. Checking the country with Country.is is optional.");
 return html`<div class="guide-country" data-geo-status=${status}>
  <div role="status">${body}</div>
  ${status!=="busy"&&status!=="ok"&&html`<a href="/ui/__language_country__" class="btn sm ghost country-lookup">${L("Визначити країну за IP","Check country by IP")}</a>`}
 </div>`;
}

export function playGuide(){window.dispatchEvent(new Event("hub-guide-start"))}
const scrollables=()=>[
 document.querySelector(".hub-nav-scroll"),document.querySelector(".main .page")
].map(n=>n?[n.scrollTop,n.scrollLeft]:[0,0]);
const originalAccent=()=>document.documentElement.dataset.accent||"blue";
const safeOnboard=()=>!document.hidden&&!document.querySelector(".overlay,dialog[open],.menu,.pop,.tunnel-card");
const draftValue=()=>document.querySelector(".home-composer textarea")?.value;

export function useGuidance(route,ready,allowAuto=true){
 const [view,set]=useState(null),origin=useRef(null),seen=useRef(false),now=useRef(null);
 now.current={route,ready,view};
 const begin=()=>{
   const cur=now.current;
   if(cur.view||!cur.ready||!safeOnboard())return;
   origin.current={route:cur.route,focus:document.activeElement,scroll:scrollables(),accent:originalAccent()};
   set(frameAt(0));
 };
 const end=(restore=true)=>{
   const snap=origin.current;
   if(!snap)return;
   origin.current=null;
   applyAccent(prefs.get("accent54",snap.accent));
   prefs.set(KEY,true);
   set(null);
   if(restore)requestAnimationFrame(()=>{
     if(origin.current||now.current.route!==snap.route)return;
     [document.querySelector(".hub-nav-scroll"),document.querySelector(".main .page")].forEach((n,i)=>{
       if(n)n.scrollTo({top:snap.scroll[i][0],left:snap.scroll[i][1],behavior:"instant"});
     });
     const target=snap.focus?.isConnected&&snap.focus!==document.body?snap.focus:
       document.querySelector(snap.route==="/settings"?".side .acc-panel":".home-composer textarea");
     target?.focus({preventScroll:true});
   });
 };
 const active=!!view;
 useEffect(()=>{
   const play=()=>begin();
   addEventListener("hub-guide-start",play);
   return ()=>removeEventListener("hub-guide-start",play);
 },[]);
 useEffect(()=>{
   if(!allowAuto||!ready||route!=="/"||seen.current||prefs.get(KEY,false))return;
   seen.current=true;
   let id=0;
   const cancel=()=>{
     clearTimeout(id);
     removeEventListener("pointerdown",cancel,true);
     removeEventListener("keydown",cancel,true);
   };
   const open=()=>{
      if(!safeOnboard()||draftValue())return cancel();
      if(document.documentElement.matches(".hub-handoff,.hub-launch")){id=setTimeout(open,160);return}
      cancel();
      if(now.current.route==="/")begin();
   };
   addEventListener("pointerdown",cancel,true);
   addEventListener("keydown",cancel,true);
   id=setTimeout(open,1350);
   return cancel;
 },[ready,route,allowAuto]);
 useEffect(()=>{
   if(!active)return;
   let raf=0,prev=performance.now(),elapsed=0,last=null;
   const tick=ts=>{
     if(!origin.current)return;
     if(!document.hidden)elapsed+=Math.max(0,Math.min(ts-prev,120));
     prev=ts;
     const f=frameAt(elapsed);
     if(f.done){end();return}
     if(!last||f.at!==last.at||f.action!==last.action||f.typed!==last.typed||f.exit!==last.exit){
       set(f);last=f;
     }
     raf=requestAnimationFrame(tick);
   };
   raf=requestAnimationFrame(tick);return ()=>cancelAnimationFrame(raf);
 },[active]);
 useEffect(()=>{if(active&&origin.current?.route!==route)end(false)},[active,route]);
 const preview=view && (view.step==="accent"&&view.action||view.step==="done");
 useLayoutEffect(()=>{if(preview)applyAccent("lagoon")},[preview]);
 // Rendering is read-only. Any click handlers in shared components are
 // disabled during cinema even when browser pointers or tests target them.
 if(!view)return null;
 const step=view.step,n=view.at,hasChat=step==="draft"||step==="settings"&&!view.action,
  looks=n>byStep("settings")||step==="settings"&&view.action,
  folder=L("Майстерня ідей","Idea studio"), prompt=L("Склади короткий план для нового проєкту.","Draft a short plan for a new project.");
 return {
   ...view,
   route:hasChat?"/guide-chat":looks?"/settings":"/",
   open:n>1 || step==="workspace"&&view.action,
   folder:n>=byStep("folder")?folder:"",
   folderDraft:step==="name-folder"?folder.slice(0,view.typed):"",
   folderOpen:n>byStep("folder") || step==="folder"&&view.action,
   draft:step==="draft"&&!view.action?prompt.slice(0,view.typed):"",
   message:step==="draft"&&view.action||step==="settings"?prompt:"",
   accent:preview?"lagoon":null, end,
 };
}

export function PracticeFolderName({guide}){
 return html`<div class="guide-folder-name" data-guide="name-folder">
  <label>${L("Назва навчальної папки","Demo folder name")}</label>
  <input value=${guide.folderDraft} readOnly tabIndex="-1" aria-label=${L("Назва папки","Folder name")} />
  <button type="button" class="btn primary sm" disabled=${!guide.folderDraft}>${L("Створити","Create")}</button>
 </div>`;
}
const reduced=()=>document.documentElement.classList.contains("hub-still")||matchMedia("(prefers-reduced-motion: reduce)").matches;
const targetFor=guide=>{
 switch(guide.step){
 case "hello":return ".home-composer .prompt-tray";
 case "workspace":return "[data-guide=workspace]";
 case "name-folder":return guide.action?"[data-guide=name-folder]":"[data-guide=add-folder]";
 case "folder":return guide.action?"[data-guide=chat]":"[data-guide=folder]";
 case "draft":return guide.action?".guide-practice .msg.user":".guide-practice .prompt-tray";
 case "settings":return guide.action?".main .page-head h1":"[data-guide=settings]";
 case "accent":return guide.action?"[data-accent-choice=lagoon]":"[data-guide=accent]";
 default:return "";
 }
};
export function GuideLayer({guide}){
 const ring=useRef(null),cursor=useRef(null),caption=useRef(null),current=useRef(guide),last=useRef(null);
 current.current=guide;
 const [step,len,_cut,icon,title,english,info,translation]=scenes[guide.at];
 useLayoutEffect(()=>{
   const box=ring.current,mouse=cursor.current,wrap=caption.current;
   const sel=targetFor(guide);
   let raf=0,previousTarget=null,during=performance.now()+490, moved=null;
   const reveal=()=>{
     raf=0;
     const item=sel?document.querySelector(sel):null;
     const old=previousTarget;
     if(item!==old){
       previousTarget=item;
       item?.scrollIntoView({block:"nearest",inline:"nearest",behavior:"instant"});
     }
     const r=item?.getBoundingClientRect();
     const visible=item&&r.width>2&&r.height>2&&r.bottom>0&&r.top<innerHeight
       && getComputedStyle(item).visibility==="visible";
     if(!visible){
       box.dataset.show="off";mouse.dataset.show="off";return;
     }
     const pad=step==="hello"||step==="draft"?7:5,x=Math.max(0,r.left-pad),y=Math.max(1,r.top-pad);
     const width=Math.min(innerWidth-x,r.right+pad-x),height=Math.min(innerHeight-y,r.bottom+pad-y);
     box.style.transform="translate3d("+x+"px,"+y+"px,0)";
     box.style.width=width+"px";box.style.height=height+"px";box.dataset.show="on";
     box.dataset.edge=item.getAttribute("data-guide")==="accent"?"soft":"glass";
     const px=r.left+Math.min(r.width*.55, r.width-8), py=r.top+Math.min(r.height*.63,r.height-8);
     if (mouse&&(!moved||Math.abs(px-moved.x)+Math.abs(py-moved.y)>3)){
        const start=moved||last.current||{x:Math.min(px+90,innerWidth-35),y:Math.max(py-51,26)};
        const from="translate3d("+start.x+"px,"+start.y+"px,0)", to="translate3d("+px+"px,"+py+"px,0)";
        mouse.style.transform=to;
        if(!reduced()){
          mouse.getAnimations().forEach(a=>a.cancel());mouse.animate([{transform:from},{transform:to}],{duration:410,easing:"cubic-bezier(.2,.76,.29,1)"});
        }
        moved=last.current={x:px,y:py};
     }
     mouse.dataset.show=step==="hello"||step==="done"||reduced()?"off":"on";
     // Text is bottom-right, except when that space is the highlighted control.
     const c=wrap.getBoundingClientRect();
     const collide=c.left<r.right+30&&c.right>r.left-30&&c.height+30>innerHeight-r.bottom;
     wrap.dataset.up=collide?"yes":"no";
     if(performance.now()<during)update();
   };
   function update(){if(!raf)raf=requestAnimationFrame(reveal)}
   const mo=new MutationObserver(update);
   mo.observe(document.querySelector(".app")||document.body,{childList:true,subtree:true,attributes:false});
   const abort=new AbortController(),options={capture:true,passive:true,signal:abort.signal};
   addEventListener("scroll",update,options);addEventListener("resize",update,options);
   update();
   return ()=>{cancelAnimationFrame(raf);abort.abort();mo.disconnect()};
 },[guide.at,guide.action]);
 useLayoutEffect(()=>{
   const abort=new AbortController(),opts={capture:true,signal:abort.signal};
   const no=e=>{e.preventDefault();e.stopImmediatePropagation()};
   for(const event of ["pointerdown","click","submit","dragstart","drop","contextmenu","wheel"]){
     addEventListener(event,e=>{if(e.target.closest?.(".guide-skip"))return;no(e)},opts);
   }
   addEventListener("keydown",e=>{
     if(e.key===" "||e.code==="Space"||e.key==="Escape"){no(e);if(!e.repeat)current.current.end();return}
     if((e.key==="Enter"||e.key==="Tab")&&e.target.closest?.(".guide-skip"))return;
     no(e);
   },opts);
   document.querySelector(".guide-skip")?.focus({preventScroll:true});
   return ()=>abort.abort();
 },[]);
 return html`<div class="hub-guide hub-cinema" data-guide-stage=${step} data-ending=${guide.exit?"yes":undefined} role="region" aria-label=${L("Знайомство з Hub","Meet the Hub")}>
  <div class="cinema-spot" ref=${ring} aria-hidden="true"></div>
  <div class="cinema-mouse" ref=${cursor} aria-hidden="true">
   <svg width="24" height="24" viewBox="0 0 24 24"><path d="M5 3 5 19 10 15 14 21 17 19 13 13 20 12 5 3Z" fill="#171821" stroke="#fff" stroke-width="1.55" stroke-linejoin="round"/></svg>
   ${guide.action&&html`<i class="cinema-touch" key=${step}></i>`}
  </div>
  <aside ref=${caption} class="cinema-caption">
   <div class="cinema-copy" key=${step} role="status" aria-live="polite" style=${{"--chapter-time":len+"ms"}}>
    <div class="cinema-serial"><${Icon} name=${icon} size=${14}/><span>${L("Знайомство з Hub","Meet the Hub")}</span><span>${String(guide.at+1).padStart(2,"0")} / ${String(scenes.length).padStart(2,"0")}</span></div>
    <h2>${L(title,english)}</h2>
    <p>${L(info,translation)}</p>
    <div class="cinema-meter" aria-hidden="true">${scenes.map((_,i)=>html`<i data-pass=${i<guide.at?"yes":i===guide.at?"now":"no"}></i>`)}</div>
   </div>
  </aside>
  <button type="button" class="guide-skip" onClick=${()=>current.current.end()}>${L("Пропустити","Skip")} <kbd>${L("Пробіл","Space")}</kbd></button>
 </div>`;
}
