// Canvas dot grid: one owner per cell, with local raster updates.
export function startFx() {
  if (window.__hubFx) return; window.__hubFx = true;
  const fx = document.createElement("div");
  fx.className = "fx"; fx.setAttribute("aria-hidden", "true");
  const cv = document.createElement("canvas");
  fx.appendChild(cv);
  document.body.prepend(fx);
  const ctx = cv.getContext("2d");
  const base = document.createElement("canvas"), bctx = base.getContext("2d");
  if (!ctx || !bctx) { fx.remove(); return; }
  const motion = window.matchMedia?.("(prefers-reduced-motion: reduce)");
  let W = 0, H = 0, dpr = 1, mainLeft=0, mainWidth=0, mx = -999, my = -999, tx = -999, ty = -999, raf = 0, colors = null, dirty = true;
  const GAP = 24, R = 160, FEATHER = 18, TILE = 10;
  const AOID_CLICK='button, a, label, input, textarea, select, summary, [role=button], .card, .hero h1, .hero p, .prompt-tray, .orbit-buddy, .onboard-egg, .menu, .pop, .modal';
  const readColors = () => {
    const cs = getComputedStyle(document.documentElement);
    const dark = /dark|graphite/.test(document.documentElement.dataset.theme || "");
    const warm = document.documentElement.dataset.theme === "warm";
    colors = {
      dot: dark ? "rgba(193,220,237,.161)" : warm ? "rgba(98,61,21,.156)" : "rgba(27,73,99,.153)",
      acc: cs.getPropertyValue("--hub-dot").trim() || "#158ec3"
    };
  };
  const AVOID = "[data-telegram-pane], [data-desktop-pane=thermal], .th-setting, .th-intro, .th-inner > h1, .orbit-buddy, .orbit-caption, .hero h1, .hero p, .hero .mode-switch, .prompt-tray, .conn-warn, .modal, .toast, .card, .msg, .turn, .at-turn, .parts, .q-card, .page-head, .tabs, .mq, .suggest, .island, .chat-empty, .invite-card, .empty, .section-title, .tunnel-card, .side-panel, .topbar, .menu, .pop, .composer, .site-actions, .live-feed, .rooms-hint, .rooms-heading, .rooms-empty, .rooms-form, .rooms-item, .rooms-manual, .me-placeholder, .set-card, .page-title, .set-group-title";
  let avoid = [], avoidSig = "", tracked = new Set(), structureChanged = true;
  const bounds = typeof ResizeObserver === "function" ? new ResizeObserver(() => recheck()) : null;
  let main=null;
  const collect = () => {
    const out = [];
    // An opaque sidebar never needs dots behind it. Center the pitch inside
    // the actual content viewport at every rail width and Windows DPI.
    const pane=document.querySelector("#root > .app > main");
    if(pane!==main){if(main)bounds?.unobserve(main);main=pane;if(main)bounds?.observe(main);}
    const r=main?.getBoundingClientRect();
    const left=Math.max(0,Math.round(r?.left??0));
    const width=Math.max(0,Math.min(W-left,Math.round(r?.width??0)));
    if(left!==mainLeft||width!==mainWidth){mainLeft=left;mainWidth=width;dirty=true;}

    // Reuse the element set for scroll/resize. Detached chat rows are dropped
    // when a DOM change invalidates this set, never retained by the observer.
    if (structureChanged) {
      const next = new Set(document.querySelectorAll(AVOID));
      if (bounds) {
        for (const el of tracked) if (!next.has(el)) bounds.unobserve(el);
        for (const el of next) if (!tracked.has(el)) bounds.observe(el);
      }
      tracked = next;
      structureChanged = false;
    }
    const add = (rect,pad,radius,feather=FEATHER) => {
      if(rect.width<1 || rect.height<1 || rect.bottom < -FEATHER || rect.top > H+FEATHER) return;
      const hw=rect.width/2+pad, hh=rect.height/2+pad;
      out.push([rect.left+rect.width/2,rect.top+rect.height/2,hw,hh,Math.min(radius,hw,hh),feather]);
    };
    for (const el of tracked) {
      const r = el.getBoundingClientRect();
      if (r.width < 2 || r.height < 2 || r.bottom < 0 || r.top > H) continue;
      if(el.matches("[data-telegram-pane],[data-desktop-pane=thermal]")){add(r,0,0,4);continue;}
      if(el.matches(".hero h1")){add(r,3,1);continue;}
      if(el.matches(".hero .hero-sub")) {
        // Text wraps and the hint changes length. Measure visual lines, not
        // the full parent width: dots can still pass beside a short line.
        const range=document.createRange();
        const lines=[];
        const walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT);
        while(walker.nextNode()){
          if(!walker.currentNode.nodeValue?.trim()) continue;
          range.selectNodeContents(walker.currentNode);
          for(const box of range.getClientRects()){
            if(box.width<1 || box.height<1)continue;
            const center=(box.top+box.bottom)/2;
            let line=lines.find(x=>Math.abs(x.cy-center)<Math.min(11,box.height*.52));
            if(!line){line={left:box.left,right:box.right,top:box.top,bottom:box.bottom,cy:center};lines.push(line);}
            line.left=Math.min(line.left,box.left);line.right=Math.max(line.right,box.right);
            line.top=Math.min(line.top,box.top);line.bottom=Math.max(line.bottom,box.bottom);
          }
        }
        if(lines.length){
          for(const line of lines)add({...line,width:line.right-line.left,height:line.bottom-line.top},2,1);
          continue;
        }
      }
      // Stay fully transparent under each card/control, including corners.
      const home=el.closest(".home-page");
      const pad=el.closest('.messages')?7:home?2:5;
      add(r,pad,2);
    }
    const sig = out.map((r) => r.map(Math.round).join(",")).join(";");
    if (sig !== avoidSig) { avoidSig = sig; avoid = out; dirty = true; }
  };
  const fade = (x, y) => {
    let k = 1;
    for (const r of avoid) {
      if (Math.abs(x - r[0]) > r[2] + FEATHER || Math.abs(y - r[1]) > r[3] + FEATHER) continue;
      const qx = Math.abs(x - r[0]) - r[2] + r[4], qy = Math.abs(y - r[1]) - r[3] + r[4];
      const d = Math.hypot(Math.max(qx, 0), Math.max(qy, 0)) + Math.min(Math.max(qx, qy), 0) - r[4];
      if (d <= 0) return 0;
      if (d < r[5]) {const v=d/r[5]; k=Math.min(k,v*v*(3-2*v));}
    }
    return k;
  };
  let fades=null, cols=0, rows=0, originX=0;
  let marks, values, shiftsX, shiftsY, sizes, alphas;
  let serial=0;
  let hot=[], oldHot=[];
  const gx=i=>originX+i*GAP, gy=j=>(j+.5)*GAP;
  const column=x=>(x-originX)/GAP, row=y=>y/GAP-.5;
  const paintBase = () => {
    if (!colors) readColors();
    cols=mainWidth>0?Math.max(1,Math.floor(mainWidth/GAP)):0; rows=Math.ceil(H/GAP);
    originX=mainLeft+(mainWidth-(cols-1)*GAP)*.5;
    const count=cols*rows;
    if(fades?.length!==count){
      fades=new Float32Array(count);marks=new Uint32Array(count);
      values=new Float32Array(count);shiftsX=new Float32Array(count);shiftsY=new Float32Array(count);
      sizes=new Float32Array(count);alphas=new Float32Array(count);
      serial=0;
    }
    bctx.setTransform(1, 0, 0, 1, 0, 0); bctx.clearRect(0, 0, base.width, base.height);
    bctx.setTransform(dpr, 0, 0, dpr, 0, 0); bctx.fillStyle = colors.dot;
    for (let j = 0; j < rows; j++) for (let i = 0; i < cols; i++) {
      const x=gx(i), y=gy(j), f=fade(x,y);
      fades[j * cols + i] = f;
      if (f <= 0.02) continue;
      bctx.globalAlpha = f; bctx.beginPath(); bctx.arc(x, y, .89, 0, 6.283); bctx.fill();
    }
    bctx.globalAlpha = 1; dirty = false;
  };
  let sweep=0, waves=[];
  const still=()=>motion?.matches||document.documentElement.classList.contains("hub-still");
  const respond=()=>{
    if(still()||document.hidden||sweep)return;
    sweep=performance.now();paint=true;kick();
  };
  // A cell has one owner: cached idle, the winning motion, or a blank
  // when that motion takes it into a content mask. Blank still owns its cell.
  function spot(i,j,rank,dx,dy,size,alpha){
    const k=j*cols+i;
    if(marks[k]===serial){
      if(rank<values[k])return;
    }else{
      marks[k]=serial;hot.push(k);
    }
    values[k]=rank;shiftsX[k]=dx;shiftsY[k]=dy;sizes[k]=size;alphas[k]=alpha;
  }
  const sheen=now=>{
    if(!sweep)return;
    const t=(now-sweep)/920;
    if(t>=1||still()){sweep=0;return;}
    const edge=(W+H*.18+240)*t-120,lo=edge-H*.18-120,hi=edge+120;
    if(hi<mainLeft||lo>mainLeft+mainWidth)return;
    const start=Math.max(0,Math.ceil(column(lo))),end=Math.min(cols-1,Math.floor(column(hi)));
    for(let j=0;j<rows;j++)for(let i=start;i<=end;i++){
      const f=fades[j*cols+i];if(f<.02)continue;
      const k=1-Math.abs(gx(i)+gy(j)*.18-edge)/105;
      const alpha=(.14+.22*k*k)*f;
      if(k>0&&alpha>=.018)spot(i,j,k*.72,0,0,.89+.87*k,alpha);
    }
  };
  const ripple=now=>{
    waves=waves.filter(w=>now-w.t<1030);
    if(!waves.length||still()){waves=[];return;}
    for(const w of waves){
      const p=Math.max(0,(now-w.t)/1030),radius=12+330*(1-Math.pow(1-p,1.4)),
       half=17+20*p,spread=radius+half+9;
      const left=Math.max(0,Math.ceil(column(w.x-spread))),top=Math.max(0,Math.ceil(row(w.y-spread))),
       right=Math.min(cols-1,Math.floor(column(w.x+spread))),bottom=Math.min(rows-1,Math.floor(row(w.y+spread)));
      for(let j=top;j<=bottom;j++)for(let i=left;i<=right;i++){
        const f=fades[j*cols+i];if(f<.025)continue;
        const x=gx(i),y=gy(j),dx=x-w.x,dy=y-w.y,d=Math.hypot(dx,dy);
        const phase=1-Math.abs(d-radius)/half;if(phase<=0)continue;
        const power=phase*phase*(1-p)*w.power,shift=power*6/Math.max(14,d);
        const bx=dx*shift,by=dy*shift,alpha=Math.min(f,fade(x+bx,y+by));
        spot(i,j,power*.92,bx,by,.89+1.3*power,(.146+.42*power)*alpha);
      }
    }
  };
  const cursor=()=>{
    if(mx < -500 || still())return;
    const i0=Math.max(0,Math.ceil(column(mx-R))),i1=Math.min(cols-1,Math.floor(column(mx+R)));
    const j0=Math.max(0,Math.ceil(row(my-R))),j1=Math.min(rows-1,Math.floor(row(my+R)));
    for(let j=j0;j<=j1;j++)for(let i=i0;i<=i1;i++){
      const f=fades[j*cols+i];if(f<=.02)continue;
      const x=gx(i),y=gy(j),dx=x-mx,dy=y-my,d=Math.hypot(dx,dy);
      if(d>=R)continue;
      const t=1-d/R,k=t*t*(3-2*t),push=k*6/Math.max(12,d);
      const bx=dx*push,by=dy*push,alpha=Math.min(f,fade(x+bx,y+by));
      spot(i,j,k,bx,by,(.91+k*1.28)*(.6+.4*f),(.14+k*.48)*alpha);
    }
  };
  // Displacement plus radius is under 8.2 CSS px; the smaller integer
  // pixel tile covers the antialias fringe but never reaches a neighboring
  // 24px cell. Restore old cells from the idle cache, never ambient pixels.
  function tile(k, idle) {
    const x=gx(k%cols), y=gy(Math.floor(k/cols));
    const l=Math.max(0,Math.floor((x-TILE)*dpr)), t=Math.max(0,Math.floor((y-TILE)*dpr));
    const w=Math.min(cv.width,Math.ceil((x+TILE)*dpr))-l;
    const h=Math.min(cv.height,Math.ceil((y+TILE)*dpr))-t;
    if(w<=0||h<=0)return;
    ctx.clearRect(l,t,w,h);
    if(idle)ctx.drawImage(base,l,t,w,h,l,t,w,h);
  }
  const draw=()=>{
    if(!cv.width||!cv.height)return;
    ctx.setTransform(1,0,0,1,0,0);
    const rebuild=dirty||!fades;
    if(rebuild){
      paintBase();ctx.clearRect(0,0,cv.width,cv.height);ctx.drawImage(base,0,0);
      oldHot.length=0;
    }
    hot.length=0;serial=(serial+1)>>>0;
    if(!serial){marks.fill(0);serial=1;}
    sheen(lastPaint);ripple(lastPaint);cursor();
    // Rebuild changed cells in this same frame, including blank replacements.
    for(const k of oldHot)if(marks[k]!==serial)tile(k,true);
    for(const k of hot)tile(k,false);
    const swap=oldHot;oldHot=hot;hot=swap;
    if(!oldHot.length)return;
    ctx.setTransform(dpr,0,0,dpr,0,0);
    ctx.fillStyle=colors.acc;
    for(const k of oldHot){
      if(alphas[k]<.018)continue;
      const x=gx(k%cols)+shiftsX[k],y=gy(Math.floor(k/cols))+shiftsY[k];
      ctx.globalAlpha=alphas[k];ctx.beginPath();ctx.arc(x,y,sizes[k],0,6.283);ctx.fill();
    }
    ctx.globalAlpha=1;
  };
  let layout = true, resize = true, pointer = null, paint = false, lastPaint = 0, wasStill = false;
  const kick = () => { if (!raf && !document.hidden) raf = requestAnimationFrame(frame); };
  const recheck = () => { layout = true; kick(); };
  function frame(now) {
    raf = 0;
    if (document.hidden) return;
    const scale=Math.min(2, devicePixelRatio || 1), reduced=!!still();
    if (reduced!==wasStill) {
      wasStill=reduced;
      if(reduced){pointer=null;tx=ty=-999;paint=true;}
    }
    if (resize || scale!==dpr) {
      resize = false;
      dpr = scale;
      W = innerWidth;
      H = innerHeight;
      const width = Math.round(W * dpr), height = Math.round(H * dpr);
      if (cv.width !== width || cv.height !== height) {
        cv.width = base.width = width;
        cv.height = base.height = height;
      }
      dirty = layout = true;
    }
    if (layout) { layout = false; collect(); }
    if (pointer) { highlight(pointer); pointer = null; }
    if (!dirty && !paint && !sweep && !waves.length) return;
    if (tx < -500 || mx < -500) { mx = tx; my = ty; }
    else {
      // Keep the same pursuit speed on 60, 90 and 144 Hz displays.
      const step = 1 - Math.exp(-Math.max(1,Math.min(34,now - lastPaint)) / 43);
      mx += (tx - mx) * step; my += (ty - my) * step;
    }
    lastPaint = now;
    draw();
    paint = Math.abs(tx - mx) + Math.abs(ty - my) > .5;
    if (paint || sweep || waves.length) kick();
  }
  function highlight(e) {
    const bg = e.target && e.target.closest && e.target.closest(".bglow");
    if (bg) {
      const r = bg.getBoundingClientRect(), cx = r.width / 2, cy = r.height / 2, dx = e.clientX - r.left - cx, dy = e.clientY - r.top - cy;
      const kx = dx ? cx / Math.abs(dx) : Infinity, ky = dy ? cy / Math.abs(dy) : Infinity;
      const edge = Math.min(Math.max(1 / Math.min(kx, ky), 0), 1);
      let ang = Math.atan2(dy, dx) * 180 / Math.PI + 90; if (ang < 0) ang += 360;
      bg.style.setProperty("--edge", (edge * 100).toFixed(1)); bg.style.setProperty("--ang", ang.toFixed(1) + "deg");
    }
    const card = e.target && e.target.closest && e.target.closest(".glow");
    if (card) { const r = card.getBoundingClientRect(); card.style.setProperty("--gx", e.clientX - r.left + "px"); card.style.setProperty("--gy", e.clientY - r.top + "px"); }
  }
  function leave() {
    pointer = null;
    tx = ty = -999;
    if(oldHot.length)paint=true;
    if (paint) kick();
  }
  function recolor() { colors = null; dirty = true; structureChanged = true; recheck(); }
  const root = document.getElementById("root") || document.body;
  // Do not observe inline styles: pointer effects write CSS custom properties.
  // Individual card size changes are handled by ResizeObserver instead.
  new MutationObserver((records) => {
    records=records.filter(r=>!r.target.closest?.(".fx")&&
      !(r.type==="childList"&&[...r.addedNodes,...r.removedNodes].every(n=>n.nodeType===1&&n.matches("svg"))));
    if(!records.length)return;
    if (records.some((r) => r.type !== "characterData")) structureChanged = true;
    // Streaming chat text is already covered by its ResizeObserver. Only
    // recalculate fixed-width hint lines when their own text changes.
    else if (bounds && !records.some(r=>r.target.parentElement?.closest(".hero h1,.hero-sub")))return;
    recheck();
  }).observe(document.body, { subtree: true, childList: true, characterData: true,
    attributes: true, attributeFilter: ["class", "hidden", "open"] });
  bounds?.observe(root);
  addEventListener("resize", () => { resize = true; kick(); });
  addEventListener("hub-accent", recolor);
  addEventListener("hub-theme", recolor);
  for(const event of ["hub-accent","hub-theme","hashchange"])addEventListener(event,respond);
  addEventListener("focusin",e=>{if(e.target.matches?.(".prompt-card textarea,.composer textarea"))respond()});
  document.fonts?.ready.then(recheck);
  addEventListener("scroll", recheck, { capture: true, passive: true });
  addEventListener("transitionend", (e) => {
    if (/^(transform|translate|grid-template-columns|width|height|margin|padding|top|left)/.test(e.propertyName)) recheck();
  }, true);
  addEventListener("animationend", e => {
    if (e.target.closest?.(".hero h1, .hero-sub, .home-page, .menu, .pop, .page")) recheck();
  }, true);
  addEventListener("pointermove", (e) => {
    if (document.hidden || still() || e.pointerType === "touch") return;
    pointer = e;
    tx=e.clientX;ty=e.clientY;paint=true;kick();
  }, { passive: true });

  addEventListener("click",e=>{
    const main=e.target.closest?.("main"),slot=main?.querySelector(":scope > :is([data-telegram-pane],[data-desktop-pane=thermal])"),r=slot?.getBoundingClientRect();
    const nativeGutter=r && (e.clientX<r.left||e.clientX>=r.right||e.clientY<r.top||e.clientY>=r.bottom);
    if(!e.isTrusted||e.button!==0||e.defaultPrevented||document.hidden||e.metaKey||e.ctrlKey||e.altKey||
       document.querySelector(".hub-guide, dialog[open], .overlay, .menu, .pop")||
       (!e.target.closest?.("main .page")&&!nativeGutter)||e.target.closest(AOID_CLICK))return;
    const px=e.clientX,py=e.clientY;
    // This is a background event, not a trigger on the parent of a button.
    if(px<2||py<2||fade(px,py)<.64)return;
    window.dispatchEvent(new CustomEvent("hub-background-tap",{detail:{x:px,y:py,home:!!e.target.closest(".home-page")}}));
    if(still())return;
    const t=performance.now();
    waves=[...waves.slice(-4),{x:px,y:py,t,power:.88}];
    paint=true;kick();
  },{passive:true});

  document.addEventListener("pointerleave", leave);
  document.addEventListener("pointerout",e=>{if(!e.relatedTarget)leave()},{passive:true});
  document.addEventListener("pointercancel", leave);
  addEventListener("blur", leave);
  motion?.addEventListener?.("change", leave);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      if (raf) cancelAnimationFrame(raf);
      raf = 0; sweep=0;waves=[];dirty=true;
      leave();
    } else {
      resize = structureChanged = true;
      kick();
    }
  });
  kick();
}
