/* Home uses the host's real module and engine snapshots. It never connects a provider or sends a prompt. */
"use strict";
globalThis.hubHome = (() => {
  let draft="", handoff="", initialized=false;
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
    const hour=new Date().getHours(),g=hour<6?txt("Доброї ночі","Good evening"):hour<12?txt("Доброго ранку","Good morning"):hour<18?txt("Добрий день","Good afternoon"):txt("Доброго вечора","Good evening");
    const hero=node("div","hub-hero"),title=node("h1","",g+txt(", із чого почнемо?",", where shall we start?"));
    const subtitle=node("p","hub-hero-sub",txt("Опишіть задачу або продовжте роботу в чаті.","Describe a task or pick up where you left off."));
    add(hero,title,subtitle);
    const composer=node("div","hub-home-composer");
    const prompt=node("div","hub-prompt-card"),box=node("textarea","hub-prompt-input");
    box.rows=2;box.maxLength=1600;box.placeholder=txt("Що потрібно зробити?","What needs to be done?");box.setAttribute("aria-label",box.placeholder);box.value=draft;
    const bar=node("div","hub-prompt-bar"),hint=node("span","hub-draft-hint",txt("Чернетка","Draft"));
    const choice=button("hub-engine-pill","OpenCode",()=>open("chat"),"chat");
    const label=txt("Продовжити в чаті","Continue in chat"),send=node("button","hub-send");send.type="button";send.title=label;send.setAttribute("aria-label",label);send.append(glyph("arrow",18));
    const sync=()=>{draft=box.value;send.disabled=!draft.trim()};
    const transfer=()=>{if(!box.value.trim())return;handoff=box.value;draft=box.value;open("chat")};
    box.addEventListener("input",sync);box.addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();transfer()}});send.onclick=transfer;sync();
    add(bar,hint,choice,send);add(prompt,box,bar);
    const strip=node("div","hub-prompt-strip");strip.append(button("hub-strip-btn",txt("Модулі","Modules"),()=>open("modules"),"modules"));
    if(sim)strip.append(button("hub-strip-btn",txt("Тест схожості моделі","Model similarity test"),()=>open("models"),"models"));
    add(composer,prompt,strip);
    const below=node("div","hub-home-panels"),history=node("article","home-history hub-panel"),head=sectionHeading(txt("Останні чати","Recent chats"));
    const list=node("div","home-history-list");list.setAttribute("aria-live","polite");
    const empty=()=>{list.replaceChildren(add(node("div","home-history-empty"),glyph("chat",24),node("strong","",txt("Ще немає чатів","No chats yet")),node("p","",txt("Перший з’явиться після створення сесії.","Create a session to see it here."))))};
    empty();add(history,head,list);add(below,history,availability(s,state,sim));
    add(s,hero,composer,below);
    // Read-only local state, not a provider or model call. Never copy message bodies into Home.
    fetch("/engine",{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},body:'{"op":"state"}',signal:AbortSignal.timeout(3000)})
      .then(async r=>{if(!r.ok)throw Error();return r.json()}).then(view=>{
        if(!s.isConnected||!Array.isArray(view.sessions)||!view.sessions.length)return;
        list.replaceChildren(...view.sessions.slice(-3).reverse().map(row=>button("home-session-row",String(row.title||txt("Без назви","Untitled")),async()=>{
          try {const r=await fetch("/engine",{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},body:JSON.stringify({op:"select",sid:row.id}),signal:AbortSignal.timeout(3000)});if(r.ok)open("chat");else throw Error()}catch{if(s.isConnected)list.replaceChildren(node("p","home-read-error",txt("Не вдалося відкрити сесію. Перейдіть у чат.","Session could not be opened. Go to Chat.")))}
        },"chat",true)));
      }).catch(()=>{if(s.isConnected)list.replaceChildren(node("p","home-read-error",txt("Історія зараз недоступна.","History is unavailable.")))});
  }
  // Single canvas. Only dirty grid cells are redrawn on pointer activity; no idle animation.
  function setup(){
    if(initialized)return;initialized=true;
    const canvas=document.getElementById("hub-field");if(!canvas)return;
    const ctx=canvas.getContext("2d",{alpha:true});if(!ctx)return;
    const motion=matchMedia("(prefers-reduced-motion: reduce)"),contrast=matchMedia("(forced-colors: active)");
    let w=0,h=0,dpr=1,col="",raf=0,p=null,last=null,all=false,gx=0,gy=0,bounds;
    const step=24,radius=80;
    function frame(){
      raf=0;
      if(!bounds||contrast.matches)return;
      const marks=[last,p].filter(Boolean);
      let x=0,y=0,x2=w,y2=h;
      if(!all && marks.length){x=Math.max(0,Math.floor(Math.min(...marks.map(v=>v.x))-radius-12));y=Math.max(0,Math.floor(Math.min(...marks.map(v=>v.y))-radius-12));x2=Math.min(w,Math.ceil(Math.max(...marks.map(v=>v.x))+radius+12));y2=Math.min(h,Math.ceil(Math.max(...marks.map(v=>v.y))+radius+12))}
      ctx.save();ctx.beginPath();ctx.rect(x,y,Math.max(0,x2-x),Math.max(0,y2-y));ctx.clip();ctx.clearRect(x,y,x2-x,y2-y);ctx.fillStyle=col;ctx.beginPath();
      for(let iy=Math.max(0,Math.floor((y-9-gy)/step));iy<=Math.floor((y2+9-gy)/step);iy++){
        const ay=gy+iy*step;if(ay>=h-1)break;
        for(let ix=Math.max(0,Math.floor((x-9-gx)/step));ix<=Math.floor((x2+9-gx)/step);ix++){
          const ax=gx+ix*step;if(ax>=w-1)break;let xx=ax,yy=ay,rr=.83;
          if(p&&!motion.matches){const dx=ax-p.x,dy=ay-p.y,d=Math.hypot(dx,dy);if(d<radius&&d>.001){const f=(1-d/radius)**2;xx+=dx/d*7*f;yy+=dy/d*7*f;rr+=.38*f}}
          ctx.moveTo(xx+rr,yy);ctx.arc(xx,yy,rr,0,Math.PI*2);
        }
      }
      ctx.fill();ctx.restore();last=p;all=false;
    }
    function draw(full=false){if(full)all=true;if(!raf)raf=requestAnimationFrame(frame)}
    function size(){
      bounds=canvas.getBoundingClientRect();w=Math.round(bounds.width);h=Math.round(bounds.height);dpr=Math.min(2,devicePixelRatio||1);
      canvas.width=Math.max(1,Math.round(w*dpr));canvas.height=Math.max(1,Math.round(h*dpr));ctx.setTransform(dpr,0,0,dpr,0,0);
      gx=(w%step)/2;if(gx<4)gx+=step/2;gy=(h%step)/2;if(gy<4)gy+=step/2;
      col=getComputedStyle(canvas).color;last=null;draw(true);
    }
    let hover=null;const main=document.querySelector("main");
    main.addEventListener("pointermove",e=>{
      if(!bounds||motion.matches||contrast.matches||e.pointerType==="touch")return;
      p={x:e.clientX-bounds.left,y:e.clientY-bounds.top};draw();
      const target=e.target.closest(".hub-home-composer,.composer,.card,.hub-panel");
      if(hover!==target){if(hover)hover.classList.remove("hub-near");hover=target}
      if(hover){const b=hover.getBoundingClientRect();hover.style.setProperty("--hx",(e.clientX-b.left)+"px");hover.style.setProperty("--hy",(e.clientY-b.top)+"px");hover.classList.add("hub-near")}
    },{passive:true});
    main.addEventListener("pointerleave",()=>{p=null;if(last)draw();if(hover)hover.classList.remove("hub-near");hover=null},{passive:true});
    new ResizeObserver(size).observe(canvas);
    new MutationObserver(size).observe(document.documentElement,{attributes:true,attributeFilter:["data-theme","data-accent"]});
    motion.addEventListener("change",size);contrast.addEventListener("change",size);size();
  }
  document.addEventListener("DOMContentLoaded",setup,{once:true});
  return {mount,takeDraft(){const x=handoff;if(x){handoff="";draft=""}return x}};
})();