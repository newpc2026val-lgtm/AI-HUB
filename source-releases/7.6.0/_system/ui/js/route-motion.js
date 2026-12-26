// Route entry is presentation, never a mount gate. Targets are real page groups.
const motion=matchMedia("(prefers-reduced-motion: reduce), (forced-colors: active)");
const native=/^\/(?:mistralember|telegram|sky)(?:\/|$)|^\/(?:control|memory|desktop\/thermal)\/?$/;
const common=".page-inner > :is(.page-head,.section-title,.set-card,.warn-card,.card,.empty)";
const selectors={
 "/":".hero-copy > h1,.hero-copy > p,.home-composer,.home-below > .home-card",
 "/rooms":".rooms-page > .page-head,.rooms-layout > :is(.rooms-form,.rooms-list)",
 "/settings":common,
 "/notifications":".notifications-page .page-inner > .page-head,.notification-list,.notification-empty,.notification-note",
 "/modules":".modules-page .page-inner > .page-head,.modules-toolbar,.modules-grid>.modules-card,.modules-local-tip,.modules-page .warn-card",
 "/module":".modules-page .page-inner > .page-head,.modules-settings,.modules-page .empty",
 "/models":".page-inner > .page-head,.page-inner > .warn-card,.prov-grid > :not(.skeleton),.page-inner > .card:not(.du-native)",
 "/chat":".chat-wrap > .topbar,.chat-wrap > .composer,.chat-wrap .chat-empty,.chat-wrap .messages-inner > :is(.turn,.at-turn,.msg)",
 "/crew":".page-inner > .empty",
 "/desktop/thermal/settings":".th-inner > .th-breadcrumb,.th-inner > h1,.th-inner > .th-intro,.th-sheet > .th-setting"
};
const input=["pointerdown","keydown","wheel","touchstart"];
function reduced(){return motion.matches||document.hidden||document.documentElement.classList.contains("hub-still");}

function classicHome(main){
 const root=document.documentElement,contrast=matchMedia("(forced-colors: active)");
 if(contrast.matches)return;
 const controller=new AbortController(),signal=controller.signal;
 let timer=0,observer=null;
 const stop=()=>{clearTimeout(timer);observer?.disconnect();controller.abort();
   root.classList.remove("hub-home-return","hub-arrive");};
 const play=()=>{if(!main.querySelector(".home-page .home-composer"))return;
   observer?.disconnect();clearTimeout(timer);
   root.classList.add("hub-home-return","hub-arrive");timer=setTimeout(stop,1410);};
 observer=new MutationObserver(play);observer.observe(main,{childList:true,subtree:true});
 for(const type of input)document.addEventListener(type,stop,{signal,capture:true,passive:true});
 window.addEventListener("hashchange",stop,{signal});
 window.addEventListener("pagehide",stop,{signal});
 motion.addEventListener("change",stop,{signal});contrast.addEventListener("change",stop,{signal});
 document.addEventListener("visibilitychange",()=>{if(document.hidden)stop()},{signal});
 timer=setTimeout(stop,1800);play();return stop;
}

function routeKey(route){return route.startsWith("/chat/")?"/chat":route.startsWith("/modules/")?"/modules":route.startsWith("/module/")?"/module":route;}
export function homeRouteKey(route){const key=routeKey(route);return key!=="/" && Object.hasOwn(selectors,key)?key:null;}
export function animateRoute(main,route){
 if(native.test(route)||reduced())return;
 if(route==="/")return classicHome(main);
 const key=routeKey(route);
 if(!Object.hasOwn(selectors,key))return;
 let finished=false,timer=0,frame=0,observer=null,chosen=[],listening=true,edge=null,playing=false;
 const cleanup=()=>{
   if(finished)return;finished=true;observer?.disconnect();clearTimeout(timer);cancelAnimationFrame(frame);
   for(const type of input)document.removeEventListener(type,cleanup,true);
   window.removeEventListener("hashchange",cleanup);window.removeEventListener("pagehide",cleanup);
   motion.removeEventListener("change",cleanup);document.removeEventListener("visibilitychange",cleanup);
   for(const el of chosen){el.removeAttribute("data-hub-arrival");el.style.removeProperty("--hub-arrival-delay");el.style.removeProperty("--from-x");el.style.removeProperty("--from-y");}
   main.removeAttribute("data-hub-entry");edge?.dispatchEvent(new Event("hub-stop-sweep"));chosen=[];
 };
 const start=()=>{
   if(finished||reduced()||!main.isConnected)return cleanup();
   const viewport=main.getBoundingClientRect(),items=[...main.querySelectorAll(selectors[key])];
   for(const node of items){
     if(chosen.includes(node)||chosen.length>=7||node.matches(".skeleton,.route-loading,.page-loader")||
        chosen.some(n=>n.contains(node)||node.contains(n))||!node.isConnected)continue;
     const rect=node.getBoundingClientRect();
     if(rect.width<12||rect.height<12||rect.top>=viewport.bottom||rect.bottom<=viewport.top)continue;
     const header=node.matches(".topbar,.page-head,h1,.th-breadcrumb,.section-title,.th-intro"),
           isCard=node.matches(".card,.set-card,.rooms-form,.rooms-list,.composer,.th-setting,.empty,.chat-empty"),
           kind=header?"lean":isCard?"dock":"type";
     // These are the actual CSS keyframes from the Home route. Only group distance is scaled.
     // Frozen layout/scroll containers and all rail/portal rectangles remain outside the transforms.
     if(!playing){playing=true;main.dataset.hubEntry="home";}
     const i=chosen.length;
     node.style.setProperty("--hub-arrival-delay",(header?25:Math.min(230,92+i*37))+"ms");
     if(kind==="dock"){
       node.style.setProperty("--from-y",Math.min(52,Math.round(rect.height*.19)+8)+"px");
       node.style.setProperty("--from-x",(i<2?0:(i%2?-1:1)*Math.min(27,Math.round(rect.width*.047)))+"px");
     }
     node.dataset.hubArrival=kind;chosen.push(node);
     // One focal sweep per viewport; no shimmer on every row and none on a later data refresh.
     if(!edge&&isCard){
       edge=node.matches(".card,.rooms-form,.rooms-list,.composer,.th-setting,.chat-empty,.empty")?node:null;
       if(edge)requestAnimationFrame(()=>{if(!finished&&edge.isConnected)edge.dispatchEvent(new Event("hub-entry-sweep"))});
     }
   }
   // One short mount window includes providers arriving behind the Models skeleton. Subsequent
   // state changes (messages, polling, forms) must not reanimate or replace working controls.
   if(chosen.length){clearTimeout(timer);if(listening){listening=false;setTimeout(()=>observer?.disconnect(),180);}
     timer=setTimeout(cleanup,1350);}
 };
 observer=new MutationObserver(()=>{cancelAnimationFrame(frame);frame=requestAnimationFrame(start)});
 observer.observe(main,{childList:true,subtree:true});
 timer=setTimeout(cleanup,1800); // bounded wait for lazy markup, never a later refresh
 for(const name of input)document.addEventListener(name,cleanup,{capture:true,passive:true});
 window.addEventListener("hashchange",cleanup);window.addEventListener("pagehide",cleanup);
 motion.addEventListener("change",cleanup);document.addEventListener("visibilitychange",cleanup);
 start();return cleanup;
}
