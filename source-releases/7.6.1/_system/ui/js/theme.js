// Normalize the retired modes even when restoring a browser profile made before this release.
const MODES=["light","warm","graphite","dark","system"];
export const normalizeTheme=value=>value==="kyiv"?"system":MODES.includes(value)?value:"light";
const systemDark=matchMedia("(prefers-color-scheme: dark)");
const restrained=matchMedia("(prefers-reduced-motion: reduce), (forced-colors: active)");
let watchingSystem=false,commitFrame=0,commitTimer=0,veil=null;
function dismissTint(){if(veil){const target=veil.effect?.target;veil.cancel();veil=null;target?.removeAttribute("data-theme-lens")}}
window.addEventListener("hashchange",dismissTint);
window.addEventListener("pagehide",dismissTint);
document.addEventListener("visibilitychange",()=>{if(document.hidden)dismissTint()});
restrained.addEventListener?.("change",()=>{if(restrained.matches)dismissTint()});
function finishCommit(){
  if(commitFrame)cancelAnimationFrame(commitFrame);
  clearTimeout(commitTimer);commitFrame=commitTimer=0;
  document.documentElement.classList.remove("theme-commit");
}
function pulse(prior){
  if(veil?.playState==="running")return;
  const wash=document.querySelector(".theme-wash");
  if(!wash?.animate)return;
  wash.style.setProperty("--theme-tint",prior==="dark"||prior==="graphite"?"#8295b7":"#fff7e5");
  wash.setAttribute("data-theme-lens","");
  const film=veil=wash.animate([{opacity:.36},{opacity:.96,offset:.16},{opacity:.73,offset:.42},{opacity:0}],
    {duration:235,easing:"cubic-bezier(.20,.62,.34,1)"});
  film.onfinish=()=>{if(veil===film){veil=null;wash.removeAttribute("data-theme-lens")}};
}
export function applyTheme(value="light",{animate=true}={}){
  value=normalizeTheme(value);
  const root=document.documentElement, pMode=root.dataset.themeMode, prior=root.dataset.theme;
  const mode=value==="system"?(systemDark.matches?"dark":"light"):value;
  if(pMode===value&&prior===mode)return value;
  // One palette commit; isolated bridge/render listeners never see the other
  // half of the change. Never load, clone, hide, or disable the live document.
  root.classList.add("theme-commit");
  root.dataset.themeMode=value;
  root.dataset.theme=mode;
  if(commitFrame)cancelAnimationFrame(commitFrame);
  clearTimeout(commitTimer);
  commitFrame=requestAnimationFrame(()=>{commitFrame=requestAnimationFrame(finishCommit)});
  commitTimer=setTimeout(finishCommit,100);
  if(pMode!==value)window.dispatchEvent(new Event("hub-theme-mode"));
  if(prior!==mode)window.dispatchEvent(new Event("hub-theme"));
  if(animate&&prior&&!document.hidden&&!root.classList.contains("hub-still")&&!restrained.matches) pulse(prior);
  else if(!animate)dismissTint();
  return value;
}

/** Coalesce writes without buffering UI. A stale save or refresh never wins. */
let settledMode="", wantedMode="", stamp=0, flushTimer=0, writing=false, saveLatest, remember;
export function synchronizeTheme(value,opts={}){
  if(wantedMode)return false;
  value=normalizeTheme(value);
  settledMode=value;
  applyTheme(value,opts);
  return true;
}
export function requestTheme(value,save,onCommitted){
  if(!MODES.includes(value))return;
  settledMode ||= document.documentElement.dataset.themeMode || "light";
  wantedMode=value;stamp+=1;saveLatest=save;remember=onCommitted;
  applyTheme(value);
  clearTimeout(flushTimer);
  if(!writing)flushTimer=setTimeout(flushTheme,65);
}
async function flushTheme(){
  flushTimer=0;
  if(!wantedMode||writing)return;
  writing=true;
  const value=wantedMode, at=stamp, persist=saveLatest, writeLocal=remember;
  let ok=false;
  try{ok=!!(await persist(value))}catch{/* Existing Settings error path reports a failure. */}
  if(ok){settledMode=value;writeLocal?.(settledMode)}
  writing=false;
  if(at!==stamp){flushTimer=setTimeout(flushTheme,0);return}
  wantedMode="";
  if(!ok)applyTheme(settledMode);
}
export function nextThemeToggle(){
  const root=document.documentElement.dataset;
  const m=wantedMode||root.theme;
  const dark=m==="system"?systemDark.matches:m==="dark"||m==="graphite";
  return dark?"light":"dark";
}
export function watchSystemTheme(){
  if(watchingSystem)return;
  watchingSystem=true;
  systemDark.addEventListener?.("change",()=>{
    if(!wantedMode&&document.documentElement.dataset.themeMode==="system")applyTheme("system");
  });
}
