// Core sidebar primitives: ordering, dragging, optional route metadata and marks.
// No API keys, prompts or privileged commands cross the web view boundary.
import {html, Fragment, useState, useRef, useLayoutEffect, Icon, prefs, nav, cx} from "./lib.js";
import {t, getLang, useLang} from "./i18n.js";

import {ActionIcon} from "./kit.js";
import {routeEnabled} from "./module-registry.js";

export const tgPanes = [
  ["overview", "activity", "Огляд", "Overview"],
  ["moderation", "list", "Модерація", "Moderation"],
  ["settings", "settings", "Налаштування", "Settings"]
];

const legacy = Object.freeze({rules:"moderation", journal:"moderation", lab:"settings"});
export function telegramLabel(en) { return en ? "Telegram Chatbot" : "Чат-бот Telegram"; }

export function telegramPaneMeta(request) {
  const known = tgPanes.find(item => item[0] === request);
  const alias = Object.hasOwn(legacy,request) ? legacy[request] : "";
  const row = known || tgPanes.find(item => item[0] === alias) || tgPanes[0];
  return {raw: known || alias ? request : row[0], section:row[0], row};
}

export function TgMark() {
  return html`<${Icon} name="send" size=${20}/>`;
}

export const skyPanes = [
  ["control","mouse-pointer-click","Керування","Control"],
  ["browser","globe","Браузер","Browser"],
  ["memory","brain-circuit","Пам’ять","Memory"],
  ["options","settings","Налаштування","Settings"]
];
export const compassNav = () => skyPanes.map(([id,icon,ua,en])=>({path:"/sky/"+id,icon,label:"Skyline · "+(getLang()==="en"?en:ua)}));
const thermalPath = "/desktop/thermal";
const available = () => document.documentElement.dataset.desktopThermal === "1";

export function chooseDesktop() {
  if (location.hash !== "#" + thermalPath) nav(thermalPath);
}

export function useDesktopNavigation(enabled=true) {
  useLang();
  const [ready,setReady] = useState(()=>enabled&&available());
  useLayoutEffect(() => {
    if(!enabled){setReady(false);return;}
    const sync = () => setReady(available());
    const observer = new MutationObserver(sync);
    observer.observe(document.documentElement,{attributes:true,attributeFilter:["data-desktop-thermal"]});
    sync();
    return () => observer.disconnect();
  }, [enabled]);
  return enabled&&ready ? [{path:thermalPath,desktop:true,label:t("Температури"),icon:"activity"}] : [];
}


const telegram={telegramLabel,telegramPaneMeta};

export const panes = [
  ["home", "house", "Головна", "Home"],
  ["models", "layout-grid", "Моделі", "Models"],
  ["prompts", "file-text", "Промпти", "Prompts"],
  ["activity", "activity", "Активність", "Activity"],
  ["settings", "settings", "Налаштування", "Settings"],
];
const local = (uk, en) => getLang() === "en" ? en : uk;
const label = row => local(row[2], row[3]);
const base = "/mistralember/";
const moduleID = "mistralember";
const normalize = (saved, keys) => [...new Set([...(Array.isArray(saved)?saved:[]).filter(x => keys.includes(x)), ...keys])];
const choose = id => {
  if(location.hash !== "#" + base + id) nav(base + id);
};
export const emberCommands = () => panes.map(row => ({
  icon:row[1],label:"MistralEmber · "+label(row),desc:local("сторінка", "page"),go:()=>choose(row[0])
}));
export function Mark(){
 return html`<${Icon} name="flame" size=${19}/>`;
}
export function Grip({folder=false}){
 return html`<span class="hub-grip" aria-hidden="true"><${Icon} name="grip-vertical" size=${15}/></span>`;
}

// A damped mass that stays in the rail, with stable motion at variable refresh.
export function springGrip(y,v,target,dt,limit){
 let time=Math.min(.05,Math.max(.001,dt));
 while(time>0){
   const tick=Math.min(time,.008);time-=tick;
   v+=(435*(target-y)-39*v)*tick;
   y+=v*tick;
   if(y<0){y=0;v=Math.max(0,v*.18)}
   if(y>limit){y=limit;v=Math.min(0,v*.18)}
 }
 return [y,v];
}

// Pointer capture keeps OS drag images out of our UI. The carried row is
// an inert twin, clipped to its rail, and only a valid release commits.
let activeGesture=null;
export function gripGesture(e, match, commit, scope=null){
 const handle=e.target.closest?.(".hub-grip"), row=e.currentTarget;
 if(!handle||!row.contains(handle)||e.button!==0||e.isPrimary===false)return;
 const rail=row.closest(".hub-nav-scroll"), side=rail?.closest(".side");
 if(!side||!handle.getClientRects().length||document.querySelector(".hub-guide"))return;
 e.stopPropagation();e.preventDefault();activeGesture?.();
 const pointer=e.pointerId,start=e.clientY,r=row.getBoundingClientRect(),heldY=start-r.top;
 const listeners=new AbortController(),opt={capture:true,signal:listeners.signal};
 const still=()=>document.documentElement.classList.contains("hub-still")||matchMedia("(prefers-reduced-motion: reduce)").matches;
 let layer=null, copy=null, selected=null, frame=0, last=e, lifted=0, cy=0, vy=0, prev=0, released=0, rest=0;
 const clamp=(y,max)=>Math.min(max,Math.max(0,y));
 const inside=(pt,b)=>pt.clientX>=b.left&&pt.clientX<b.right&&pt.clientY>=b.top&&pt.clientY<b.bottom;
 const viewport=()=>{
   const b=rail.getBoundingClientRect();
   if(!scope)return b;
   const r=scope.getBoundingClientRect(),left=Math.max(b.left,r.left),right=Math.min(b.right,r.right);
   const top=Math.max(b.top,r.top),bottom=Math.min(b.bottom,r.bottom);
   return {left,right,top,bottom,width:Math.max(0,right-left),height:Math.max(0,bottom-top)};
 };
 const mark=target=>{
   if(target===selected)return;
   selected?.removeAttribute("data-slot-target");selected=target;
   if(selected&&selected!==row)selected.setAttribute("data-slot-target","");
 };
 const clean=()=>{
   if(activeGesture!==clean)return;
   activeGesture=null;listeners.abort();cancelAnimationFrame(frame);
   mark(null);layer?.remove();row.removeAttribute("data-drag");side.removeAttribute("data-reordering");
   try{if(handle.hasPointerCapture(pointer))handle.releasePointerCapture(pointer)}catch{}
 };
 activeGesture=clean;
 const queue=()=>{if(!frame)frame=requestAnimationFrame(draw)};
 function draw(ts){
   frame=0;
   if(!row.isConnected||!side.isConnected||!row.getClientRects().length){clean();return}
   const b=viewport(), pt=last, limit=Math.max(0,b.height-r.height);
   const ok=inside(pt,b);
   if(!copy){
     layer=document.createElement("div");layer.className="hub-carry";
     layer.setAttribute("inert","");layer.setAttribute("aria-hidden","true");
     copy=row.cloneNode(true);
     for(const el of [copy,...copy.querySelectorAll("*")])for(const key of ["id","data-row","data-list","data-hub-folder","aria-controls","tabindex","autofocus"])el.removeAttribute(key);
     copy.classList.add("hub-copy");
     Object.assign(copy.style,{left:r.left-b.left+"px",width:r.width+"px",height:r.height+"px"});
     layer.append(copy);side.append(layer);row.dataset.drag="";side.dataset.reordering="";
     cy=clamp(r.top-b.top,limit);lifted=ts;prev=ts;
   }
   const pos=side.getBoundingClientRect();
   Object.assign(layer.style,{top:b.top-pos.top+"px",left:b.left-pos.left+"px",height:b.height+"px",width:b.width+"px"});
   const target=released?clamp(rest,limit):clamp(pt.clientY-b.top-heldY,limit);
   const rm=still();
   if(rm){cy=target;vy=0}else [cy,vy]=springGrip(cy,vy,target,(ts-prev)/1000,limit);
   prev=ts;
   const progress=Math.min(1,(ts-lifted)/145),landing=released?Math.min(1,(ts-released)/210):0;
   const tilt=rm?0:Math.max(-3,Math.min(3,vy*.0023))*(1-landing);
   const scale=rm?1:1+.014*progress*(1-landing);
   copy.style.transform="translate3d(0,"+cy.toFixed(2)+"px,0) rotate("+tilt.toFixed(2)+"deg) scale("+scale.toFixed(3)+")";
   copy.style.opacity=released?String(1-.96*Math.pow(landing,2.35)):"";
   copy.classList.toggle("cancelled",!ok&&!released);
   if(released){
      if(rm||landing>=1){clean();return}
      queue();return;
   }
   mark(ok?match(rail,pt):null);
   let scrolling=false;
   if(ok){
     const view=rail.getBoundingClientRect(),edge=26;
     const dy=Math.min(0,pt.clientY-view.top-edge)+Math.max(0,pt.clientY-view.bottom+edge);
     if(dy&&rail.scrollHeight>rail.clientHeight){
       const initial=rail.scrollTop;rail.scrollTop+=Math.sign(dy)*Math.ceil(Math.abs(dy)*.29);
       scrolling=rail.scrollTop!==initial;
     }
   }
   if(!rm&&(progress<1||Math.abs(target-cy)>.15||Math.abs(vy)>1.2)||scrolling)queue();
 }
 const move=pt=>{
   if(pt.pointerId!==pointer||released)return;
   if(!copy&&Math.abs(pt.clientY-start)<4)return;
   last=pt;pt.preventDefault();queue();
 };
 const drop=pt=>{
   if(pt.pointerId!==pointer)return;
   const b=viewport(),hit=copy&&row.isConnected&&inside(pt,b)?match(rail,pt):null;
   if(!copy||!row.isConnected){clean();return}
   if(still()){
     clean();
     if(hit&&hit!==row&&hit.isConnected)commit(hit);
     return;
   }
   rest=hit?.hasAttribute("data-nav-tail")?b.height-r.height:(hit||row).getBoundingClientRect().top-b.top;
   released=performance.now();last=pt;
   mark(null);side.removeAttribute("data-reordering");layer.dataset.release="";
   listeners.abort(); // Releasing pointer capture cannot cancel the landing.
   try{if(handle.hasPointerCapture(pointer))handle.releasePointerCapture(pointer)}catch{}
   if(hit&&hit!==row&&hit.isConnected)commit(hit);
   queue();
 };
 try{handle.setPointerCapture(pointer)}catch{}
 document.addEventListener("pointermove",move,opt);
 document.addEventListener("pointerup",drop,opt);
 document.addEventListener("pointercancel",pt=>{if(pt.pointerId===pointer)clean()},opt);
 handle.addEventListener("lostpointercapture",clean,opt);
 document.addEventListener("keydown",ev=>{if(ev.key==="Escape"){ev.preventDefault();ev.stopPropagation();clean()}},opt);
 window.addEventListener("blur",clean,opt);window.addEventListener("resize",clean,opt);
 window.addEventListener("hashchange",clean,opt);
}
export function handleClick(e){
 if(e.target.closest?.(".hub-grip")){e.preventDefault();e.stopPropagation()}
}
export function moveChat(e, id, group, drop){
 if(!drop)return;
 gripGesture(e,(rail,pt)=>{
   const dest=document.elementFromPoint(pt.clientX,pt.clientY)?.closest("[data-hub-folder]");
   return dest&&rail.contains(dest)&&dest.dataset.hubFolder!==(group||"")?dest:null;
 },target=>drop(id,target.dataset.hubFolder));
}

// Entries are siblings in their own list. Preserve temporarily unavailable rows.
function useOrder(name, all, seen){
 const storageKey="order:"+name+":1";
 const [order,setOrder]=useState(()=>prefs.get(storageKey,[]));
 const [announcement, announce]=useState("");
 const pending=useRef(null);
 useLayoutEffect(()=>()=>activeGesture?.(),[]);
 const currentOrder=normalize(order,all);
 const visible=currentOrder.filter(x=>seen(x));
 const selector='[data-list="'+name+'"][data-row]';
 const snapshot=()=>new Map(Array.from(document.querySelectorAll(selector),el=>[el.dataset.row,el.getBoundingClientRect().y]));
 const move=(from,to,focus)=>{
   if(from===to||!visible.includes(from)||!visible.includes(to))return;
   const rows=visible.slice(),i=rows.indexOf(from),j=rows.indexOf(to);
   rows.splice(i,1);rows.splice(j,0,from);
   let k=0;
   const next=currentOrder.map(x=>seen(x)?rows[k++]:x);
   pending.current={from,focus,before:snapshot()};
   setOrder(next);prefs.set(storageKey,next);
   announce(local("Переміщено на позицію ","Moved to position ")+(j+1)+" / "+rows.length);
 };
 useLayoutEffect(()=>{
   const op=pending.current;pending.current=null;if(!op)return;
   const elements=Array.from(document.querySelectorAll(selector));
   if(op.focus){
     const target=elements.find(el=>el.dataset.row===op.from);
     (target?.querySelector(":scope > .th-open")||target)?.focus({preventScroll:true});
     target?.scrollIntoView({block:"nearest",inline:"nearest",behavior:"instant"});
   }
   for(const el of elements){
     const dy=op.before.get(el.dataset.row)-el.getBoundingClientRect().y;
     if(Number.isFinite(dy)&&dy&&!document.documentElement.classList.contains("hub-still")&&!matchMedia("(prefers-reduced-motion: reduce)").matches)
       el.animate?.([{transform:"translateY("+dy+"px)"},{transform:"none"}],{duration:165,easing:"cubic-bezier(.2,.7,.3,1)"});
   }
 },[order]);
 const attrs=id=>({
  "data-list":name, "data-row":id, "aria-keyshortcuts":"Alt+ArrowUp Alt+ArrowDown",
  onClickCapture:handleClick, onDragStart:e=>e.preventDefault(),
  onPointerDown:e=>{
    const outer=name==="sidebar";
    const group=e.currentTarget.closest(outer?".hub-nav":".me-list");
    if(!group)return;
    const first=outer?group.querySelector(":scope > .hub-head-slot"):null;
    const final=outer?group.querySelector(":scope > .hub-tail-slot"):null;
    gripGesture(e,(_rail,pt)=>{
      // The sentinel is deliberately inside nav. The fixed Workspace boundary is
      // also the carry and hit-test boundary, even when a section is expanded.
      if(first&&pt.clientY<=first.getBoundingClientRect().bottom+10)return visible[0]===id?null:first;
      if(final&&pt.clientY>=final.getBoundingClientRect().top-6)
        return visible.at(-1)===id?null:final;
      let near=null,best=Infinity;
      for(const target of group.querySelectorAll(selector)){
        const rect=target.getBoundingClientRect();
        const distance=Math.abs(pt.clientY-(rect.top+rect.height/2));
        if(rect.height&&distance<best){best=distance;near=target}
      }
      return near;
    },target=>move(id,target.hasAttribute("data-nav-tail")?visible.at(-1):target.hasAttribute("data-nav-head")?visible[0]:target.dataset.row,false),group);
  },
  onKeyDown:e=>{
    if(e.target!==e.currentTarget&&!e.target.matches?.(".th-open"))return;
    if(e.currentTarget.getAttribute("role")==="button"&&["Enter"," "].includes(e.key)){e.preventDefault();e.currentTarget.click();return;}
    if(e.altKey&&!e.ctrlKey&&!e.metaKey&&["ArrowUp","ArrowDown"].includes(e.key)){
      e.preventDefault();e.stopPropagation();
      move(id,visible[visible.indexOf(id)+(e.key==="ArrowUp"?-1:1)],true);
    }
  }
 });
 return {visible,attrs,announcement};
}

const emberRows=panes;
export function SkyMark(){return html`<svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
<path d="M2.3 17 10.6 3.9Q12 1.5 13.4 3.9L21.7 17Q23 19.6 20 19.6H4Q1 19.6 2.3 17Z" stroke="currentColor" stroke-width="1.7"/>
<path d="m9.5 15.5 3-6 2 4 2-2 4.5 6.7H3.5l4-4.1z" fill="currentColor"/><circle cx="18.7" cy="4.4" r="1.9" fill="currentColor"/></svg>`}
function EmberSection({route,collapsed,setCollapsed,attrs,sky=false,tg=false}){
 const base=tg?"/telegram/":sky?"/sky/":"/mistralember/";
 const panes=tg?tgPanes:sky?skyPanes:emberRows;
 const module=tg?(telegram.telegramLabel?.(getLang()==="en")||"Telegram"):sky?"Skyline":"MistralEmber";
 const child=route.slice(base.length);
 const activePane=tg&&route.startsWith(base)?telegram.telegramPaneMeta?.(child)?.section||child:child;
 const bucket=tg?"telegram":sky?"sky":"ember";
 const active=route.startsWith(base)||(sky&&(route==="/memory"||route==="/control"));
 const [expanded,setExpanded]=useState(()=>active||prefs.get(bucket+"-open",false));
 useLayoutEffect(()=>{if(active)setExpanded(true);},[route]);
 const opened=!collapsed&&expanded;
 const section=useRef(null), reveal=useRef(false);
 useLayoutEffect(()=>{
   const node=section.current;
   if(!opened||!node||!reveal.current)return;
   const show=()=>{
     if(!reveal.current||!node.isConnected)return;
     reveal.current=false;
     const current=node.querySelector(".me-link[aria-current=page]");
     const scroller=node.closest(".hub-nav-scroll");
     const target=scroller&&node.offsetHeight>scroller.clientHeight?current||node.querySelector(".me-head"):node;
     target?.scrollIntoView({block:"nearest",inline:"nearest",behavior:"instant"});
   };
   const end=e=>{if(e.propertyName==="grid-template-rows")show()};
   node.addEventListener("transitionend",end);
   const id=setTimeout(show,matchMedia("(prefers-reduced-motion: reduce)").matches?0:280);
   return ()=>{node.removeEventListener("transitionend",end);clearTimeout(id)};
 },[opened]);
 const order=useOrder(bucket,panes.map(x=>x[0]),()=>true);
 const toggle=()=>{
   if(collapsed)setCollapsed(false);
   const value=collapsed||!expanded;reveal.current=value;setExpanded(value);prefs.set(bucket+"-open",value);
 };
 return html`<div class=${cx("me-section",sky&&"sky-section",tg&&"telegram-section")} ref=${section}>
   <button ...${attrs} class=${cx("nav-item me-head",active&&"active",collapsed&&"tip")} aria-label=${module}
     data-tip=${module} aria-expanded=${opened?"true":"false"} aria-controls=${bucket+"-children"} onClick=${toggle}>
     <span class="nav-ic"><${tg?TgMark:sky?SkyMark:Mark} /></span>
     <span class="nav-label">${module}</span><${Grip}/><${Icon} name="chevron-down" class="me-chevron" size=${15}/>
   </button>
   <div id=${bucket+"-children"} class=${cx("me-children",opened&&"expanded")} aria-hidden=${!opened}>
     <div><div class="me-list">
      ${order.visible.map(id=>{
        const row=panes.find(r=>r[0]===id);
        return html`<button key=${id} ...${order.attrs(id)} class="me-link" tabIndex=${opened?0:-1}
          aria-current=${route.startsWith(base)&&activePane===id?"page":undefined} aria-label=${module+" · "+label(row)}
          onClick=${()=>(sky||tg)?nav(base+id):choose(id)}><${ActionIcon} name=${row[1]} size=${16}/><span>${label(row)}</span><${Grip}/></button>`;
      })}
     </div></div>
   </div>
   <span class="me-a11y" aria-live="polite">${order.announcement}</span>
 </div>`;
}

export function SideNavigation({items,route,collapsed,setCollapsed,workspace,moduleSnapshot}){
 useLang();
 const [thermalOpen,setThermalOpen]=useState(()=>route.startsWith("/desktop/thermal"));
 const thermalAvailable=routeEnabled(moduleSnapshot,"/desktop/thermal");
 useLayoutEffect(()=>{
   if(!thermalAvailable)return;
   const toggle=()=>setThermalOpen(open=>!open);
   window.addEventListener("hub-thermal-branch-toggle",toggle);
   return ()=>window.removeEventListener("hub-thermal-branch-toggle",toggle);
 },[thermalAvailable]);
 useLayoutEffect(()=>{
   if(route==="/desktop/thermal"||route==="/desktop/thermal/settings")setThermalOpen(true);
 },[route]);
 const all=items;
 const keys=[...items.filter(x=>!x.desktop).map(x=>x.path),moduleID,
   ...items.filter(x=>x.desktop).map(x=>x.path)];
 // Fresh profiles place Temperature directly after Rooms; keep every saved order.
 const temperature="/desktop/thermal";
 if(keys.includes(temperature)){
   keys.splice(keys.indexOf(temperature),1);
   const rooms=keys.indexOf("/rooms");
   keys.splice(rooms>=0?rooms+1:keys.indexOf(moduleID),0,temperature);
 }
 const moduleKeys=keys.filter(x=>x==="/modules"||x.startsWith("/module/"));
 for(const key of moduleKeys){keys.splice(keys.indexOf(key),1);keys.push(key);}
 const order=useOrder("sidebar",keys,id=>routeEnabled(moduleSnapshot,id));
 return html`<div class="side-scroll hub-nav-scroll"><nav class="nav hub-nav" aria-label=${local("Розділи","Sections")}><div class="hub-head-slot" data-nav-head="" aria-hidden="true"></div>
   ${order.visible.map(id=>{
     const as=order.attrs(id);
     if(id===moduleID||id==="/sky"||id==="/telegram")return html`<${EmberSection} tg=${id==="/telegram"} sky=${id==="/sky"} key=${id} route=${route} collapsed=${collapsed} setCollapsed=${setCollapsed} attrs=${as}/>`;
     const n=all.find(x=>x.path===id);if(!n)return null;
     const title=n.desktop||n.localized?n.label:t(n.label);
     const active=route===id||(id!=="/"&&route.startsWith(id+"/"));
      if(id===temperature){
        const open=thermalOpen&&!collapsed;
        // Two distinct targets; neither the disclosure nor the grip navigates.
        // The wrapper remains the direct, independently sortable native slot.
        return html`<${Fragment} key=${id}>
          <div ...${as} class=${cx("nav-item me-head th-head",active&&"active",collapsed&&"tip")}
            data-tip=${collapsed?title:null} data-thermal-nav="">
            <button type="button" class="th-open" aria-label=${title} aria-current=${route===id?"page":undefined}
              aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown" onClick=${chooseDesktop}>
              <span class="nav-ic"><${ActionIcon} name=${n.icon} size=${15} stroke=${2}/></span>
              <span class="nav-label">${title}</span>
            </button>
            <${Grip}/>
            <button type="button" class="th-toggle" data-thermal-toggle="" aria-expanded=${open?"true":"false"}
              aria-label=${open?local("Згорнути підпункти температур","Collapse temperature sections"):local("Розгорнути підпункти температур","Expand temperature sections")}
              aria-controls=${open?"thermal-children":undefined} hidden=${collapsed}
              onClick=${()=>setThermalOpen(x=>!x)}>
              <${Icon} name="chevron-down" class="me-chevron" size=${15}/>
            </button>
          </div>
          ${open&&html`<div id="thermal-children" class="me-children expanded th-children"><div><div class="me-list">
            ${[["", "activity",local("Показники","Readings")],["/settings","settings",local("Налаштування","Settings")]].map(([suffix,icon,caption])=>html`<button type="button" key=${suffix}
              class="me-link" data-thermal-action=${suffix?"settings":"readings"} aria-label=${title+" · "+caption} aria-current=${route===id+suffix?"page":undefined}
              onClick=${()=>nav(id+suffix)}><${ActionIcon} name=${icon} size=${16}/><span>${caption}</span></button>`)}
          </div></div></div>`}
        </${Fragment}>`;
      }
      return html`<button key=${id} ...${as} class=${cx("nav-item",active&&"active",collapsed&&"tip")}
       aria-label=${title} data-tip=${collapsed?title:null}
       aria-current=${active?"page":undefined} data-thermal-nav=${id===temperature?"":undefined} onClick=${()=>n.desktop?chooseDesktop():nav(id)}>
       <span class="nav-ic"><${ActionIcon} name=${n.icon} size=${15} stroke=${2}/></span>
       <span class="nav-label">${title}</span>
       <${Grip}/>
     </button>`;
   })}
   <div class="hub-tail-slot" data-nav-tail="" aria-hidden="true"></div>
   <span class="me-a11y" aria-live="polite">${order.announcement}</span>
 </nav>${workspace}</div>`;
}
