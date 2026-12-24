/* Home uses the host's real module and engine snapshots. It never connects a provider or sends a prompt. */
"use strict";
globalThis.hubHome = (() => {
  let draft="",handoff="",awaitingAck=null,initialized=false,version=0,settled=0,restoreJob=null,ready=false,initialOK=false,
    saveTimer=0,saving=false,saveState="";
  const draftApi=async (op,text,keepalive=false)=>{
    const data=op==="readHomeDraft"?{op}:{op,text};
    const res=await fetch("/engine",{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},body:JSON.stringify(data),keepalive,signal:AbortSignal.timeout(5500)});
    if(!res.ok)throw Error("draft unavailable");return res.json();
  };
  function status(){
    const label=document.querySelector(".hub-draft-hint");
    if(!label)return;
    label.textContent=saveState==="pending"?txt("Зберігаємо…","Saving…"):saveState==="saved"?txt("Чернетку збережено","Draft saved"):saveState==="error"?txt("Не збережено на ПК","Not saved on this PC"):txt("Чернетка","Draft");
  }
  async function restore(){
    if(restoreJob)return restoreJob;
    restoreJob=(async()=>{const before=version;try{
      const r=await draftApi("readHomeDraft");if(typeof r.text!=="string"||r.text.length>1600)throw Error();
      initialOK=true;
      if(!version&&before===version){draft=r.text;const box=document.querySelector(".hub-prompt-input");
       if(box){box.value=draft;box.dispatchEvent(new Event("hub-draft-restored"));const send=document.querySelector(".hub-send");if(send)send.disabled=!draft.trim()}}
     }catch{initialOK=false}
     finally{ready=true;if(version>settled)void flushDraft()}
    })();return restoreJob;
  }
  function edited(value){
    if(value===draft)return;draft=value;version++;saveState="pending";status();clearTimeout(saveTimer);saveTimer=setTimeout(()=>void flushDraft(),420);
  }
  async function flushDraft(keepalive=false){
    clearTimeout(saveTimer);
    if(!ready){void restore();return}if(saving||version===settled||(!draft&&!initialOK))return;
    const mark=version,copy=draft;saving=true;
    try{const r=await draftApi("saveHomeDraft",copy,keepalive);if(r.saved!==true)throw Error();
     settled=mark;initialOK=true;saveState=version===mark?"saved":"pending";
    }catch{saveState="error"}finally{saving=false;status();if(version!==mark)void flushDraft(keepalive)}
  }
  window.addEventListener("hashchange",()=>{if(ready&&version!==settled)void flushDraft()});
  window.addEventListener("pagehide",()=>{if(ready&&version!==settled)void flushDraft(true)});
  const node=(tag,cls,txt)=>{const n=document.createElement(tag);n.className=cls;if(txt!==undefined)n.textContent=txt;return n};
  const add=(n,...kids)=>{for(const k of kids)if(k)n.append(k);return n};
  const txt=(uk,en)=>document.documentElement.lang==="en"?en:uk;
  const paths={
    arrow:"M12 19V5m-6 6 6-6 6 6",chev:"m9 5 7 7-7 7",chat:"M4 4.5h16v12H9l-5 4z",
    modules:"M3.5 3.5h7v7h-7zm10 0h7v7h-7zm-10 10h7v7h-7zm10 0h7v7h-7z",
    layers:"m12 3 9 5-9 5-9-5zm-8 10 8 5 8-5m-16 5 8 4 8-4",
    keyboard:"M3 5.5h18v13H3zm4 4h1m3 0h1m3 0h1m-9 3h1m3 0h1m3 0h1m-7 3h6",
    models:"m12 3 8 4.5v9L12 21l-8-4.5v-9zm0 9 8-4.5M12 12 4 7.5m8 4.5v9",
    sliders:"M4 7h6m5 0h5M4 17h10m4 0h2M10 4v6m5 4v6",pulse:"M2 12h5l3-8 4 16 3-8h5",
    book:"M4 3h13a2 2 0 0 1 2 2v16H6a2 2 0 0 1-2-2V3zm0 14h15"
  };
  function glyph(name,size=17){
    const ns="http://www.w3.org/2000/svg",s=document.createElementNS(ns,"svg"),p=document.createElementNS(ns,"path");
    Object.entries({viewBox:"0 0 24 24",width:size,height:size,fill:"none",stroke:"currentColor","stroke-width":"1.65","stroke-linecap":"round","stroke-linejoin":"round","aria-hidden":"true"}).forEach(([k,v])=>s.setAttribute(k,v));
    p.setAttribute("d",paths[name]||paths.layers);s.append(p);return s;
  }
  function button(cls,label,fn,ico,arrow=false){
    const b=node("button",cls);b.type="button";b.setAttribute("aria-label",label);b.title=label;
    add(b,ico?glyph(ico):null,node("span","",label),arrow?glyph("chev",13):null);b.onclick=fn;return b;
  }
  const open=id=>{location.hash=id};
  let cachedOverview=null,overviewAt=0,sideCollapsed=false,sidebarSeq=0;
  const overview=()=>{
    if(cachedOverview&&performance.now()-overviewAt<650)return cachedOverview;
    overviewAt=performance.now();
    const promise=fetch("/engine",{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},body:'{"op":"overview"}',signal:AbortSignal.timeout(3500)})
     .then(r=>{if(!r.ok)throw Error();return r.json()});cachedOverview=promise;return promise;
  };
  async function selectLocalSession(row,onFail){
    try{const r=await fetch("/engine",{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},body:JSON.stringify({op:"select",sid:row.id}),signal:AbortSignal.timeout(4000)});
      if(!r.ok)throw Error();cachedOverview=null;open("chat");
    }catch{onFail()}
  }
  function sidebar(){
    const wrap=document.getElementById("side-workspace");if(!wrap)return;
    const uid=++sidebarSeq,head=node("div","side-work-head"),label=txt("Робочий простір","Workspace"),
     toggle=button("side-work-toggle",label,()=>{sideCollapsed=!sideCollapsed;sidebar()},"chev"),jump=node("button","side-work-open");
    jump.type="button";jump.title=txt("Відкрити чат","Open chat");jump.setAttribute("aria-label",jump.title);jump.append(glyph("chat",15));jump.onclick=()=>open("chat");
    toggle.setAttribute("aria-expanded",String(!sideCollapsed));toggle.setAttribute("aria-controls","sidebar-sessions");head.append(toggle,jump);
    const list=node("div","side-sessions");list.id="sidebar-sessions";list.hidden=sideCollapsed;
    wrap.replaceChildren(head,list);if(sideCollapsed)return;
    overview().then(v=>{if(uid!==sidebarSeq||sideCollapsed)return;
      const rows=Array.isArray(v.sessions)?v.sessions.slice(-4).reverse():[];
      if(!rows.length){list.append(node("small","side-empty",txt("Ще немає чатів","No chats yet")));return}
      for(const row of rows){const title=String(row.title||txt("Без назви","Untitled"));
        list.append(button("side-session",title,()=>void selectLocalSession(row,()=>{list.replaceChildren(node("small","side-empty",txt("Не вдалося відкрити чат.","Chat could not be opened.")))}),"chat"))}
    }).catch(()=>{if(uid===sidebarSeq&&!sideCollapsed)list.append(node("small","side-empty",txt("Історія недоступна","History unavailable")))});
  }
  const sectionHeading=(label)=>node("h2","home-section-label",label);
  const pill=(text)=>node("span","home-meta-pill",text);
  function availability(section,state,sim){
    const block=node("article","home-status hub-panel");block.setAttribute("aria-labelledby","hub-status-label");
    const head=sectionHeading(txt("Робочий простір","Workspace"));head.id="hub-status-label";add(block,head);
    const row=(label,value,ico,go)=>{const b=button("home-status-row",label,go,ico);b.append(pill(value),glyph("chev",13));block.append(b)};
    row(txt("Модулі","Modules"),String(state.items.filter(x=>x.enabled).length)+" / "+state.items.length,"modules",()=>open("modules"));
    row("OpenCode",txt("Відкрити чат","Open chat"),"chat",()=>open("chat"));
    if(sim)row(txt("Тест схожості","Model similarity"),txt("Відкрити","Open"),"models",()=>open("models"));
    return block;
  }
  function mount(s,state){
    const sim=state.items.some(m=>m.enabled && m.view?.type==="model-similarity");
    s.classList.add("home-page");const top=s.querySelector("header");top?.remove();
    const hour=new Date().getHours(),g=hour<6?txt("Доброї ночі","Good night"):hour<12?txt("Доброго ранку","Good morning"):hour<18?txt("Добрий день","Good afternoon"):txt("Доброго вечора","Good evening");
    const hero=node("div","hub-hero"),title=node("h1","",g+txt(", із чого почнемо?",", where shall we start?"));
    const subtitle=node("p","hub-hero-sub",txt("Опишіть задачу або продовжте роботу в чаті.","Describe a task or pick up where you left off."));
    add(hero,title,subtitle);
    const composer=node("div","hub-home-composer");
    const prompt=node("div","hub-prompt-card"),box=node("textarea","hub-prompt-input");
    box.rows=2;box.maxLength=1600;box.placeholder=txt("Що потрібно зробити?","What needs to be done?");box.setAttribute("aria-label",box.placeholder);box.value=draft;
    const bar=node("div","hub-prompt-bar"),hint=node("span","hub-draft-hint",txt("Чернетка","Draft"));
    const choice=button("hub-engine-pill","OpenCode",()=>open("chat"),"chat");
    const label=txt("Продовжити в чаті","Continue in chat"),send=node("button","hub-send");send.type="button";send.title=label;send.setAttribute("aria-label",label);send.append(glyph("arrow",18));
    const grow=()=>{box.style.height="auto";box.style.height=Math.min(150,Math.max(56,box.scrollHeight))+"px"};
    box.addEventListener("hub-draft-restored",grow);
    const sync=()=>{edited(box.value);send.disabled=!box.value.trim();grow()};
    const transfer=()=>{if(!box.value.trim())return;handoff=box.value;edited(box.value);void flushDraft();open("chat")};
    box.addEventListener("input",sync);box.addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();transfer()}});send.onclick=transfer;send.disabled=!box.value.trim();box.addEventListener("blur",()=>void flushDraft());
    add(bar,hint,choice,send);add(prompt,box,bar);
    const strip=node("div","hub-prompt-strip"),folder=button("hub-strip-btn",txt("Робоча папка","Workspace folder"),()=>{if(typeof chatHost!=="undefined"&&typeof chatHost.openWorkspace==="function")chatHost.openWorkspace();else open("chat")},"book",true);
    folder.title=txt("Відкрити налаштування робочої папки в чаті","Open workspace settings in Chat");
    const opts=node("details","home-options"),optTitle=node("summary","hub-strip-btn"), menu=node("div","home-option-menu");
    optTitle.append(glyph("layers",15),node("span","",txt("Опції","Options")),glyph("chev",12));opts.append(optTitle,menu);
    const similarityOption=button("home-option-item",txt("Тест схожості моделі","Model similarity test"),()=>{
      opts.open=false;if(sim)open("models");else if(globalThis.hubModuleUI?.details)globalThis.hubModuleUI.details("hub.model-similarity");else open("modules");
    },"models");
    if(!sim)similarityOption.title=txt("Відкрити картку необов’язкового модуля","Open this optional module in the catalog");menu.append(similarityOption);
    const exit=e=>{if(e.key==="Escape"&&opts.open){e.preventDefault();e.stopPropagation();opts.open=false;optTitle.focus()}};opts.addEventListener("keydown",exit);
    opts.addEventListener("focusout",()=>queueMicrotask(()=>{if(opts.open&&!opts.contains(document.activeElement))opts.open=false}));
    strip.append(folder,opts);
    add(composer,prompt,strip);
    const below=node("div","hub-home-panels"),history=node("article","home-history hub-panel"),head=sectionHeading(txt("Останні чати","Recent chats"));
    const list=node("div","home-history-list");list.setAttribute("aria-live","polite");
    const empty=()=>{list.replaceChildren(add(node("div","home-history-empty"),glyph("chat",24),node("strong","",txt("Ще немає чатів","No chats yet")),node("p","",txt("Перший з’явиться після створення сесії.","Create a session to see it here."))))};
    empty();add(history,head,list);add(below,history,availability(s,state,sim));
    add(s,hero,composer,below);status();void restore();
    // Read-only local state, not a provider or model call. Never copy message bodies into Home.
    overview().then(view=>{
        if(!s.isConnected||!Array.isArray(view.sessions)||!view.sessions.length)return;
        list.replaceChildren(...view.sessions.slice(-3).reverse().map(row=>button("home-session-row",String(row.title||txt("Без назви","Untitled")),()=>void selectLocalSession(row,()=>{if(s.isConnected)list.replaceChildren(node("p","home-read-error",txt("Не вдалося відкрити сесію. Перейдіть у чат.","Session could not be opened. Go to Chat.")))}),"chat",true)));
      }).catch(()=>{if(s.isConnected)list.replaceChildren(node("p","home-read-error",txt("Історія зараз недоступна.","History is unavailable.")))});
    requestAnimationFrame(()=>{if(s.isConnected)grow()});
  }
  // Single canvas. Only dirty grid cells are redrawn on pointer activity; no idle animation.
  function setup(){
    if(initialized)return;initialized=true;
    const canvas=document.getElementById("hub-field");if(!canvas)return;
    const ctx=canvas.getContext("2d",{alpha:true});if(!ctx)return;
    document.addEventListener("pointerdown",e=>{for(const menu of document.querySelectorAll(".home-options[open]"))if(!menu.contains(e.target))menu.open=false},{capture:true,passive:true});
    const motion=matchMedia("(prefers-reduced-motion: reduce)"),contrast=matchMedia("(forced-colors: active)");
    let w=0,h=0,dpr=1,col="",raf=0,p=null,last=null,all=false,gx=0,gy=0,bounds;
    const step=24,radius=80;
    // In-memory reference for exact restoration; never attached to the DOM or drawn as a second layer.
    const base=document.createElement("canvas"),ref=base.getContext("2d",{alpha:true});
    function baseline(){
      base.width=canvas.width;base.height=canvas.height;ref.setTransform(dpr,0,0,dpr,0,0);
      ref.fillStyle=col;ref.beginPath();
      for(let y=gy;y<h-1;y+=step)for(let x=gx;x<w-1;x+=step){ref.moveTo(x+.83,y);ref.arc(x,y,.83,0,Math.PI*2)}
      ref.fill();
    }
    function frame(){
      raf=0;if(!bounds||contrast.matches)return;
      if(hoverTarget!==hover){hover?.classList.remove("hub-near");hover=hoverTarget}
      if(hover?.isConnected && point){const b=hover.getBoundingClientRect();hover.style.setProperty("--hx",(point.x-b.left)+"px");hover.style.setProperty("--hy",(point.y-b.top)+"px");hover.classList.add("hub-near")}
      // Distant pointer jumps repaint two small envelopes, not their huge bounding box.
      const rect=v=>[Math.max(0,Math.floor(v.x-radius-10)),Math.max(0,Math.floor(v.y-radius-10)),Math.min(w,Math.ceil(v.x+radius+10)),Math.min(h,Math.ceil(v.y+radius+10))];
      let rects=all?[[0,0,w,h]]:[last,p].filter(Boolean).map(rect);
      if(rects.length===2){const [a,b]=rects;if(a[0]<=b[2]&&b[0]<=a[2]&&a[1]<=b[3]&&b[1]<=a[3])rects=[[Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[2],b[2]),Math.max(a[3],b[3])]]}
      ctx.save();ctx.setTransform(1,0,0,1,0,0);
      for(const [x,y,x2,y2] of rects){
        const sx=Math.max(0,Math.floor(x*dpr)),sy=Math.max(0,Math.floor(y*dpr)),dx=Math.min(canvas.width,Math.ceil(x2*dpr)),dy=Math.min(canvas.height,Math.ceil(y2*dpr));
        if(sx>=dx||sy>=dy)continue;
        ctx.clearRect(sx,sy,dx-sx,dy-sy);ctx.drawImage(base,sx,sy,dx-sx,dy-sy,sx,sy,dx-sx,dy-sy);
      }
      ctx.restore();
      if(p&&!motion.matches){
        ctx.fillStyle=col;ctx.beginPath();
        for(let iy=Math.max(0,Math.floor((p.y-radius-gy)/step));iy<=Math.floor((p.y+radius-gy)/step);iy++){
          const ay=gy+iy*step;if(ay>=h-1)break;
          for(let ix=Math.max(0,Math.floor((p.x-radius-gx)/step));ix<=Math.floor((p.x+radius-gx)/step);ix++){
            const ax=gx+ix*step;if(ax>=w-1)break;
            const dx=ax-p.x,dy=ay-p.y,d=Math.hypot(dx,dy);if(d>=radius||d<.001)continue;
            const f=(1-d/radius)**2,xx=ax+dx/d*7*f,yy=ay+dy/d*7*f,rr=.83+.38*f;
            // Erase the original completely before depositing its single moved replacement.
            ctx.clearRect(ax-3,ay-3,6,6);ctx.moveTo(xx+rr,yy);ctx.arc(xx,yy,rr,0,Math.PI*2);
          }
        }ctx.fill();
      }
      last=p;all=false;
    }
    function draw(full=false){if(full)all=true;if(!raf)raf=requestAnimationFrame(frame)}
    function size(){
      bounds=canvas.getBoundingClientRect();w=Math.round(bounds.width);h=Math.round(bounds.height);dpr=Math.min(2,devicePixelRatio||1);
      canvas.width=Math.max(1,Math.round(w*dpr));canvas.height=Math.max(1,Math.round(h*dpr));ctx.setTransform(dpr,0,0,dpr,0,0);
      gx=(w%step)/2;if(gx<4)gx+=step/2;gy=(h%step)/2;if(gy<4)gy+=step/2;
      col=getComputedStyle(canvas).color;baseline();last=null;draw(true);
    }
    let hover=null,hoverTarget=null,point=null;const main=document.querySelector("main");
    main.addEventListener("pointermove",e=>{
      if(!bounds||motion.matches||contrast.matches||e.pointerType==="touch")return;
      point={x:e.clientX,y:e.clientY};p={x:point.x-bounds.left,y:point.y-bounds.top};
      hoverTarget=e.target.closest(".hub-home-composer,.composer,.card,.hub-panel");draw();
    },{passive:true});
    main.addEventListener("pointerleave",()=>{p=null;point=null;hoverTarget=null;draw()},{passive:true});
    new ResizeObserver(size).observe(canvas);
    // Moving between two monitors may change only DPR, not CSS dimensions.
    let dpiQuery,actualScale=devicePixelRatio||1;
    function watchDpi(){dpiQuery?.removeEventListener("change",changeDpi);actualScale=devicePixelRatio||1;dpiQuery=matchMedia("(resolution: "+actualScale+"dppx)");dpiQuery.addEventListener("change",changeDpi)}
    function changeDpi(){watchDpi();size()}
    window.addEventListener("resize",()=>{if(actualScale!==(devicePixelRatio||1))changeDpi()},{passive:true});
    watchDpi();
    new MutationObserver(size).observe(document.documentElement,{attributes:true,attributeFilter:["data-theme","data-accent"]});
    motion.addEventListener("change",size);contrast.addEventListener("change",size);size();
  }
  document.addEventListener("DOMContentLoaded",setup,{once:true});
  return {mount,sidebar,
    takeDraft(){const x=handoff;if(x){handoff="";awaitingAck={text:x,version}}return x},
    ackDraft(text){const a=awaitingAck;if(!a||a.text!==text||draft!==text||a.version!==version)return false;
      awaitingAck=null;edited("");const box=document.querySelector(".hub-prompt-input");if(box&&box.value===text){box.value="";box.dispatchEvent(new Event("hub-draft-restored"));const send=document.querySelector(".hub-send");if(send)send.disabled=true}
      void flushDraft();return true;
    }
  };
})();