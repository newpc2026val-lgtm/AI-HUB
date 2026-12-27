// BorderGlow interaction, adapted for Preact from React Bits (MIT + Commons Clause).
// https://reactbits.dev/r/BorderGlow-JS-CSS.json
import { useEffect } from "./lib.js";

export function glowPosition(rect, clientX, clientY) {
  const cx = rect.width / 2, cy = rect.height / 2;
  if (!cx || !cy) return { edge: 0, angle: 0 };
  const dx = clientX - rect.left - cx, dy = clientY - rect.top - cy;
  return {
    edge: Math.min(1, Math.max(Math.abs(dx) / cx, Math.abs(dy) / cy)) * 100,
    angle: (Math.atan2(dy, dx) * 180 / Math.PI + 450) % 360,
  };
}

export function useBorderGlow(ref) {
  useEffect(() => bindBorderGlow(ref.current, true), []);
}

function bindBorderGlow(el, animateIntro = false) {
    if (!el) return;
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    const live = () => !document.hidden && !reduced?.matches && !document.documentElement.classList.contains("hub-still");
    let frame=0,intro=0,pending=0,px=0,py=0,active=false,x=0,y=0,prev=0,radius=0;
    const composer=el.classList.contains("border-glow");
    let metrics=null,measureAt=0;
    const invalidate=()=>{metrics=null;};
    const geometry=new ResizeObserver(invalidate);
    geometry.observe(el);
    const last=new Map();
    const write=(key,value)=>{
      if(last.get(key)===value)return;
      last.set(key,value);el.style.setProperty(key,value);
    };
    const set = (edge, angle) => {
      write("--edge", edge.toFixed(2));
      write("--ang", angle.toFixed(2) + "deg");
    };
    const cancel = () => {
      cancelAnimationFrame(frame); frame = 0;
      if (pending) cancelAnimationFrame(pending); pending=0;
      clearTimeout(intro);
      el.classList.remove("sweep-active");
    };
    // Signed distance to the rounded perimeter. One local light wraps around
    // a corner, instead of snapping between edges at the diagonals.
    const paint=now=>{
      pending=0;
      if(!el.isConnected||!live()){leave();return;}
      // Get bounds at most once per short hover burst; scroll, resize and
      // real edge/slot layout changes invalidate them earlier.
      if(!metrics||now-measureAt>110){metrics=el.getBoundingClientRect();measureAt=now;}
      const r=metrics;
      if(!r.width||!r.height)return;
      const goalX=px-r.left,goalY=py-r.top;
      if(!active){
        active=true;
        x=goalX;y=goalY;
        radius=Math.min(parseFloat(getComputedStyle(el).borderTopLeftRadius)||0,r.width/2,r.height/2);
      }
      const dt=Math.min(45,Math.max(5,now-prev||16));prev=now;
      const speed=1-Math.exp(-dt/(Math.hypot(goalX-x,goalY-y)>132?15:28));
      x+=(goalX-x)*speed;y+=(goalY-y)*speed;
      const qx=Math.abs(x-r.width/2)-r.width/2+radius;
      const qy=Math.abs(y-r.height/2)-r.height/2+radius;
      const distance=Math.hypot(Math.max(qx,0),Math.max(qy,0))+Math.min(Math.max(qx,qy),0)-radius;
      const near=Math.max(0,1-Math.abs(distance)/(composer?108:70));
      const energy=near*near*(3-2*near);
      const spread=(composer?183:123)+energy*(composer?63:40);
      write("--beam-x",x.toFixed(1)+"px");
      write("--beam-y",y.toFixed(1)+"px");
      write("--beam",spread.toFixed(0)+"px");
      write("--edge",((composer?22:10)+(composer?78:70)*energy).toFixed(1));
      if(Math.abs(x-goalX)+Math.abs(y-goalY)>.38)pending=requestAnimationFrame(paint);
    };
    const move=e=>{
      if(e.pointerType==="touch")return;
      if(!live()||e.target.closest(".bg-surface, .border-glow")!==el){leave();return;}
      if(frame||intro){cancel();intro=0;}
      px=e.clientX;py=e.clientY;
      if(!pending)pending=requestAnimationFrame(paint);
    };
    const leave = () => {
      active=false;prev=0;metrics=null;
      if(frame || pending || intro) {cancel(); intro=0;}
      write("--edge","0");
    };
    const sweep = (e) => {
      if (e && (el.contains(e.relatedTarget) || !e.target.matches(":focus-visible"))) return;
      cancel();
      if (!live()) return;
      el.classList.add("sweep-active");
      const start = performance.now();
      const tick = (now) => {
        const ms = now - start, p = Math.min(ms / 840, 1);
        const edge = Math.min(ms / 155, 1) * Math.min((840 - ms) / 280, 1) * 100;
        set(Math.max(0, edge), 110 + 355 * (p * p * (3 - 2 * p)));
        if (p < 1) frame = requestAnimationFrame(tick);
        else leave();
      };
      frame = requestAnimationFrame(tick);
    };
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerleave", leave);
    el.addEventListener("pointercancel", leave);
    el.addEventListener("focusin", sweep);
    const startIntro=()=>{cancel();if(live())intro=setTimeout(()=>{intro=0;sweep()},225);};
    el.addEventListener("hub-entry-sweep",startIntro);el.addEventListener("hub-stop-sweep",leave);
    el.addEventListener("focusout", focusOut);
    function focusOut(e) { if (!el.contains(e.relatedTarget)) leave(); }
    // One quiet introduction; further animation is driven only by interaction.
    if (animateIntro) intro = setTimeout(() => sweep(), 400);
    window.addEventListener("scroll",invalidate,true);
    window.addEventListener("resize",invalidate);
    window.addEventListener("hub-theme", leave);
    window.addEventListener("blur", leave);
    document.addEventListener("visibilitychange",leave);
    reduced?.addEventListener?.("change",leave);
    return () => {
      cancel();
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerleave", leave);
      el.removeEventListener("pointercancel", leave);
      el.removeEventListener("focusin", sweep);
      el.removeEventListener("hub-entry-sweep",startIntro);el.removeEventListener("hub-stop-sweep",leave);
      el.removeEventListener("focusout", focusOut);
      geometry.disconnect();
      window.removeEventListener("scroll",invalidate,true);
      window.removeEventListener("resize",invalidate);
      window.removeEventListener("hub-theme", leave);
      window.removeEventListener("blur", leave);
      document.removeEventListener("visibilitychange",leave);
      reduced?.removeEventListener?.("change",leave);
    };
}

// One passive seam on the rail boundary; never a glowing sheet behind labels.
function bindRailSeam(){
 const reduce=matchMedia("(prefers-reduced-motion: reduce), (forced-colors: active)");
 let shell=null,point=null,frame=0,metrics=null,lastY="",lastAlpha="";
 const invalidate=()=>{metrics=null;};
 const watch=new ResizeObserver(invalidate);
 const clear=(resetGeometry=true)=>{
   if(frame)cancelAnimationFrame(frame);
   frame=0;point=null;
   if(shell&&lastAlpha){shell.style.removeProperty("--seam-alpha");lastAlpha="";}
   if(resetGeometry)metrics=null;
 };
 const paint=()=>{
   frame=0;const el=shell?.isConnected?shell:document.querySelector("#root > .app > .side"),p=point;
   if(!el||!p||document.hidden||reduce.matches||document.documentElement.classList.contains("hub-still")||el.hasAttribute("data-reordering")){clear();return;}
   if(shell!==el){if(shell)watch.unobserve(shell);shell=el;watch.observe(el);lastY="";metrics=null;}
   const r=metrics??=(el.getBoundingClientRect()),strength=Math.max(0,1-Math.abs(p.x-r.right)/59);
   if(p.y<r.top||p.y>r.bottom||!strength){clear(false);return;}
   const y=Math.max(0,Math.min(r.height,p.y-r.top)).toFixed(1)+"px";
   const alpha=(.76*strength*strength).toFixed(3);
   if(lastY!==y){el.style.setProperty("--seam-at",y);lastY=y;}
   if(lastAlpha!==alpha){el.style.setProperty("--seam-alpha",alpha);lastAlpha=alpha;}
 };
 document.addEventListener("pointermove",e=>{
   if(e.pointerType==="touch"||reduce.matches){clear();return;}
   point={x:e.clientX,y:e.clientY};
   if(!frame)frame=requestAnimationFrame(paint);
 },{passive:true});
 document.addEventListener("pointerleave",clear);
 document.addEventListener("pointerout",e=>{if(!e.relatedTarget)clear()},{passive:true});
 document.addEventListener("pointercancel",clear);
 document.addEventListener("visibilitychange",clear);
 window.addEventListener("resize",clear);window.addEventListener("blur",clear);
 window.addEventListener("pagehide",clear);window.addEventListener("hashchange",clear);
 window.addEventListener("scroll",invalidate,true);
 reduce.addEventListener?.("change",clear);
}

// Install the same edge effect on cards, list rows and popup surfaces, including
// menus created after navigation. Native controls remain free of decorative DOM.
export function startBorderGlow() {
  if (window.__hubBorderGlow) return;
  window.__hubBorderGlow = true;
  bindRailSeam();
  const selector = ".card, .wk-card, .delivery, .home-card, .set-card, .rooms-form, .rooms-list, .chat-wrap > .composer, .chat-wrap .chat-empty, .th-sheet > .th-setting, .page-inner > .empty";
  const bindings = new WeakMap();
  const attach = (el) => {
    if (el.closest(".mascot-zone") || el.matches(".border-glow")) return;
    if (!el.classList.contains("bg-surface")) el.classList.add("bg-surface");
    if (bindings.has(el)) return;
    if (getComputedStyle(el).position === "static") el.style.position = "relative";
    for (const cls of ["bg-edge", "bg-ring"]) {
      if(el.querySelector(":scope > ."+cls))continue;
      const span = document.createElement("span"); span.className = cls; span.setAttribute("aria-hidden", "true"); el.appendChild(span);
    }
    bindings.set(el, bindBorderGlow(el));
  };
  const visit = (node, fn) => {
    if (!(node instanceof Element) || node.closest(".mascot-zone")) return;
    if (node.matches(selector + ", .bg-surface")) fn(node);
    node.querySelectorAll(selector + ", .bg-surface").forEach(fn);
  };
  visit(document.body, attach);
  new MutationObserver((records) => {
    for (const record of records) {
      if (record.type === "attributes") {
        const t = record.target;
        if (t instanceof Element && !t.closest(".mascot-zone") && t.matches(selector)) attach(t);
        continue;
      }
      record.removedNodes.forEach((node) => visit(node, (el) => {
        if (el.isConnected) return;
        bindings.get(el)?.(); bindings.delete(el);
      }));
      record.addedNodes.forEach((node) => visit(node, attach));
    }
  }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class"] });
}
