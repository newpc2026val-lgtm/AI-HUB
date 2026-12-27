// Working-folder command palette. All paths and permissions stay with the existing Hub APIs.
import { html, Icon, useStore, useState, useRef, useMemo, useLayoutEffect, openPop } from "./lib.js";
import { getLang } from "./i18n.js";
const L=(uk,en)=>getLang()==="en"?en:uk;
const ROW=44, FRAME=88, GAP=8, EDGE=12;
const clamp=(n,lo,hi)=>Math.min(hi,Math.max(lo,n));

// Reserve a whole number of rows below the anchor. Only flip if a single row cannot fit.
export function folderLayout(rect,height){
  const below=height-rect.bottom-GAP-EDGE, above=rect.top-GAP-EDGE;
  const up=below<ROW+FRAME && above>below;
  const slots=clamp(Math.floor(((up?above:below)-FRAME)/ROW),1,5);
  return {up,slots};
}
export function showWorkingFolders(event, props){
  openPop(event,({close})=>html`<div class="wf-simple" role="group" aria-label=${L("Робоча папка","Workspace")}>
    <button type="button" onClick=${()=>{close();props.add()}}><${Icon} name="folder-open" size=${16}/>${L("Додати папку…","Add folder…")}</button>
    <button type="button" onClick=${()=>{close();props.create()}}><${Icon} name="folder-plus" size=${16}/>${L("Створити папку…","Create folder…")}</button></div>`,
   {above:innerHeight-event.currentTarget.getBoundingClientRect().bottom<110,cls:"work-folders-pop compact-workspace"});
}

function WorkingFolders({slots, initial, chosen, toggle, remove, add, clear, close, preview}){
  const {state}=useStore();
  const source=preview?initial:(state?.selectable_folders||initial);
  const [query,search]=useState(""), [version,paint]=useState(0);
  const rows=useMemo(()=>{
    const q=query.trim().toLocaleLowerCase();
    return source.filter(f=>f&&typeof f.category==="string"&&(!q||(String(f.name||"")+"\n"+String(f.path||"")).toLocaleLowerCase().includes(q)));
  },[source,query]);
  const selected=useMemo(()=>new Set(chosen.current),[chosen.current,version]);
  const count=rows.length, limit=Math.max(0,count-slots);
  // Start at the tail, including newly added places. Filtering starts at the first match.
  const [pos,draw]=useState(limit), rail=useRef(null);
  const anim=useRef({value:limit,goal:limit,limit,frame:0,timer:0,t:0,mounted:true});
  const touch=useRef(null), suppress=useRef(0), busy=useRef(new Set());
  const p=clamp(pos,0,limit), first=Math.floor(p);
  const visible=rows.slice(first,Math.min(count,first+slots+1));
  const active=useRef(first),pendingFocus=useRef(null);
  anim.current.limit=limit;
  function jump(value){
    const a=anim.current;
    cancelAnimationFrame(a.frame);clearTimeout(a.timer);
    a.frame=0;a.value=a.goal=clamp(Math.round(value),0,a.limit);draw(a.value);
  }
  function frame(now){
    const a=anim.current;if(!a.mounted)return;
    const dt=clamp(now-(a.t||now-16),1,48);a.t=now;
    a.goal=clamp(a.goal,0,a.limit);a.value=clamp(a.value,0,a.limit);
    a.value+=(a.goal-a.value)*(1-Math.exp(-dt/58));
    if(Math.abs(a.goal-a.value)<.009){a.value=a.goal;a.frame=0;}
    else a.frame=requestAnimationFrame(frame);
    draw(a.value);
  }
  function move(target,settle=true){
    const a=anim.current;a.goal=clamp(target,0,a.limit);
    clearTimeout(a.timer);
    if(matchMedia("(prefers-reduced-motion: reduce)").matches){
      // Keep fractional trackpad deltas between wheel events without animating.
      a.value=Math.round(a.goal);draw(a.value);
      if(settle)a.timer=setTimeout(()=>jump(a.goal),85);
      return;
    }
    if(!a.frame){a.t=0;a.frame=requestAnimationFrame(frame);}
    if(settle)a.timer=setTimeout(()=>{if(a.mounted)move(Math.round(a.goal),false)},85);
  }
  useLayoutEffect(()=>{
    const a=anim.current;a.mounted=true;
    const el=rail.current;
    function wheel(e){
      if(e.ctrlKey||!e.deltaY)return;
      e.preventDefault();
      // Continually retarget one animation instead of queueing one animation per wheel event.
      const step=e.deltaMode===1?16:e.deltaMode===2?ROW*slots:1;
      const delta=clamp(e.deltaY*step/ROW,-slots,slots);
      if(el.contains(document.activeElement)&&document.activeElement!==el)el.focus({preventScroll:true});
      move(a.goal+delta);
    }
    el.addEventListener("wheel",wheel,{passive:false});
    return()=>{a.mounted=false;cancelAnimationFrame(a.frame);clearTimeout(a.timer);el.removeEventListener("wheel",wheel);};
  },[]);
  useLayoutEffect(()=>{if(anim.current.value>limit||anim.current.goal>limit)jump(limit)},[limit]);
  function select(id){toggle(id);paint(n=>n+1);}
  async function forget(f){
    if(f.system||busy.current.has(f.category))return;
    busy.current.add(f.category);paint(n=>n+1);
    try{await remove(f);}finally{busy.current.delete(f.category);if(anim.current.mounted)paint(n=>n+1);}
  }
  function focusPending(){
    const n=pendingFocus.current;
    if(n===null)return;
    const btn=rail.current?.querySelector('[data-place-index="'+n+'"] .wf-select');
    if(btn){btn.focus({preventScroll:true});pendingFocus.current=null;}
  }
  // Focus after the virtual slice has committed, not after an assumed frame count.
  useLayoutEffect(focusPending,[p,rows]);
  function keyboard(e){
    if(e.isComposing || e.altKey || e.ctrlKey || e.metaKey)return;
    const el=e.target, i=Number(el.closest("[data-place-index]")?.dataset.placeIndex??active.current);
    const changes={ArrowDown:i+1,ArrowUp:i-1,Home:0,End:count-1,PageDown:i+slots,PageUp:i-slots};
    if(!(e.key in changes)||!count)return;
    e.preventDefault();e.stopPropagation();
    const n=clamp(changes[e.key],0,count-1);
    const top=Math.floor(anim.current.value);
    pendingFocus.current=n;active.current=n;
    jump(n<top?n:(n>=top+slots?n-slots+1:top));
    focusPending();
  }
  function onTouch(e){
    if(e.pointerType==="mouse")return;
    if(e.type==="pointerdown"){touch.current={id:e.pointerId,y:e.clientY,start:anim.current.goal,moved:false};return;}
    const z=touch.current;if(!z||z.id!==e.pointerId)return;
    if(e.type==="pointermove"){
      if(!z.moved&&Math.abs(e.clientY-z.y)<6)return;
      if(!z.moved){z.moved=true;rail.current.setPointerCapture(e.pointerId);}
      move(z.start+(z.y-e.clientY)/ROW,false);
    }else{
      if(z.moved){suppress.current=performance.now()+300;move(Math.round(anim.current.goal),false);}
      touch.current=null;
    }
  }
  const selectedCount=chosen.current.length;
  return html`<section class="wf-body" aria-label=${L("Робочі папки","Working folders")}>
    <header class="wf-head"><${Icon} name="search" size=${15}/>
      <input type="search" aria-label=${L("Знайти папку","Find a folder")} placeholder=${L("Знайти папку","Find a folder")} value=${query}
        onInput=${e=>{search(e.currentTarget.value);jump(0);active.current=0}} onKeyDown=${e=>{if(e.key==="ArrowDown"&&count){e.preventDefault();rail.current?.querySelector(".wf-select")?.focus({preventScroll:true})}}}/>
      <span class="wf-total" aria-label=${L("Знайдено папок: ","Matching folders: ")+count}>${count}</span>
    </header>
    <div ref=${rail} class="wf-list" role="group" aria-label=${L("Список папок","Folder list")} tabindex="-1"
      style=${{height:slots*ROW+"px"}} onKeyDown=${keyboard}
      onPointerDown=${onTouch} onPointerMove=${onTouch} onPointerUp=${onTouch} onPointerCancel=${onTouch}
      onClickCapture=${e=>{if(performance.now()<suppress.current){e.preventDefault();e.stopPropagation();}}}>
      ${count?html`<div class="wf-slice" style=${{transform:"translate3d(0,"+((first-p)*ROW)+"px,0)"}}>
      ${visible.map((f,j)=>{
        const on=selected.has(f.category);
        return html`<div key=${f.category} class="wf-row" data-place-index=${first+j}>
          <button type="button" class="wf-select" aria-pressed=${on} title=${f.path||f.name} onFocus=${()=>active.current=first+j} onClick=${()=>select(f.category)}>
            <span class="wf-symbol"><${Icon} name=${f.system?"hard-drive":"folder"} size=${16}/></span>
            <span class="wf-text"><strong>${f.name}</strong><small>${f.path}</small></span>
            <span class="wf-tick">${on&&html`<${Icon} name="check" size=${13}/>`}</span>
          </button>
          ${!f.system&&html`<button type="button" class="wf-forget" title=${L("Прибрати зі списку (не з диска)","Remove from list (not from disk)")} aria-label=${L("Прибрати зі списку: ","Remove from list: ")+f.name}
            disabled=${busy.current.has(f.category)} onClick=${()=>forget(f)}><${Icon} name="x" size=${14}/></button>`}
        </div>`;
      })}</div>`:html`<div class="wf-empty">${query?L("Нічого не знайдено","No matching folders"):L("Ще немає папок","No folders yet")}</div>`}
    </div>
    <footer class="wf-foot">
      <button type="button" class="wf-add" onClick=${()=>{close();add();}}><${Icon} name="folder-plus" size=${16}/>${L("Додати папку…","Add folder…")}</button>
      <button type="button" class="wf-clear" disabled=${!selectedCount} aria-label=${L("Скасувати вибір папок","Clear folder selection")} onClick=${()=>{clear();paint(n=>n+1)}}>${selectedCount?L("Скинути","Clear")+" · "+selectedCount:L("Не вибрано","None selected")}</button>
    </footer>
  </section>`;
}

