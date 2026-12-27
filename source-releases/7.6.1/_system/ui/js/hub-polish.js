let installed=false;
export function startDesktopPolish(){
 if(installed)return;installed=true;

 let active=[],last=0,cold=false,wasHidden=false;
 const reduced=()=>matchMedia("(prefers-reduced-motion: reduce)").matches||document.documentElement.classList.contains("hub-still");
 const stop=()=>{for(const a of active)a.cancel();active=[]};
 const trace=[];
 const motion=(node,frames,duration,delay)=>{if(!node||!node.animate)return;const a=node.animate(frames,{duration,delay,easing:"cubic-bezier(.18,.8,.2,1)",fill:"backwards"});active.push(a);a.finished.catch(()=>{});};
 function play(kind){
   const app=document.querySelector("#root>.app"),t=performance.now();if(!app||document.hidden||t-last<180&&last)return;
   if(kind==="cold"&&cold)return;if(kind==="cold")cold=true;last=t;stop();
   trace.push({kind,at:Math.round(t)});if(trace.length>8)trace.shift();
   if(reduced())return;
   const rail=app.querySelector(".side");
   motion(rail,[{opacity:0,transform:"translate3d(-26px,0,0)"},{opacity:1,transform:"translate3d(0,0,0)"}],kind==="cold"?268:185,0);
   const rows=[...app.querySelectorAll(".hub-nav>[data-row],.workspace-title,.account-footer-main")].filter(n=>n.getClientRects().length>0);
   rows.forEach((n,i)=>motion(n,[{opacity:0,transform:"translate3d(-12px,0,0)"},{opacity:1,transform:"translate3d(0,0,0)"}],220,80+Math.min(i,6)*(kind==="cold"?43:20)));
   const children=app.querySelectorAll(".main .home-page .hero,.main .home-page .home-composer,.main .home-page .home-below");
   const delay=kind==="cold"?125+Math.min(rows.length,6)*43:150;
   [...(children.length?children:[app.querySelector(".main>.page")])].forEach((n,i)=>motion(n,[{opacity:0,transform:"translate3d(0,9px,0)",filter:"blur(2px)"},{opacity:1,transform:"translate3d(0,0,0)",filter:"blur(0px)"}],340,delay+i*48));
 }
 window.addEventListener("hub-window-ready",()=>play("cold"));
 window.addEventListener("hub-window-restored",()=>play("restore"));
 document.addEventListener("visibilitychange",()=>{if(document.hidden)wasHidden=true;else if(wasHidden){wasHidden=false;if(cold)requestAnimationFrame(()=>play("restore"))}});
 window.addEventListener("pointerdown",stop,{capture:true,passive:true});window.addEventListener("keydown",stop,{capture:true,passive:true});
 // Strip only duplicate/native label tooltips, retaining accessible names and deliberate descriptive help.
 document.addEventListener("pointerover",e=>{const n=e.target.closest?.("[title]");if(!n)return;
   const title=n.title?.trim();if(!title)return;
   const label=n.getAttribute("aria-label")||n.textContent.trim();
   if(!label&&n.matches("button,a,input,[role=button]"))n.setAttribute("aria-label",title);
   if(!label||label.includes(title)||title===n.dataset.tip||n.matches("button[aria-label],.nav-item,.side-head,.hub-grip"))n.removeAttribute("title");
 },{capture:true,passive:true});
 if(new URLSearchParams(location.search).has("settingsWindow"))return;
 window.__hubMotionHistory=()=>trace.map(x=>({...x}));
 if(!/QtWebEngine/i.test(navigator.userAgent)){
  const wait=()=>{if(document.querySelector("#root>.app")&&!document.getElementById("first-paint")){requestAnimationFrame(()=>play("cold"));return}
     if(performance.now()<16000)requestAnimationFrame(wait)};requestAnimationFrame(wait);
 }
}
