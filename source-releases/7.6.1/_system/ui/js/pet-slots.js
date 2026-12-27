// Proposed core slot: only explicit trusted registry state, fixed local URLs.
import {html,useState,useLayoutEffect,POST} from "./lib.js";
import {useModules} from "./module-registry.js";
import {optionalUiEnabled} from "./picker.js";

const SOURCES=Object.freeze({
 public:Object.freeze({js:"/ui/trusted-modules/hub.pet/1.0.0/orbit.js",css:"/ui/trusted-modules/hub.pet/1.0.0/orbit.css",integrity:"sha256-mUjI5pqxwrll3P9GlrsRCWVhqXc3/UunTZCOGnRRGX4="}),
 legacy:Object.freeze({js:"/ui/js/orbit.js",css:"/ui/orbit.css",integrity:null})
});
const leases=new Map();
function attachStyle(source){
  const link=document.createElement("link");link.rel="stylesheet";link.href=source.css;
  if(source.integrity)link.integrity=source.integrity;
  const loaded=new Promise((resolve,reject)=>{
    link.onload=()=>resolve();link.onerror=()=>reject(new Error("Pet stylesheet unavailable"));
  });
  // Same CSS ordering relative to the remaining core stylesheets.
  const after=document.querySelector('link[href^="/ui/modules.css"]');
  document.head.insertBefore(link,after||null);
  return {loaded,remove:()=>link.remove()};
}
export function acquirePet(mode,deps={load:source=>import(source.js),style:attachStyle,
  authorize:mode=>mode==="public"?POST("/api/modules/pet-assets/session",{}, {quiet:true,timeout:5000}):Promise.resolve()}){
  const source=SOURCES[mode];
  if(!source||!Object.hasOwn(SOURCES,mode))throw new Error("Unknown pet source");
  let entry=leases.get(mode);
  if(!entry){
    entry={refs:0,style:null,disposed:false,ready:null};
    entry.ready=Promise.resolve().then(()=>deps.authorize(mode)).then(()=>{
      if(entry.disposed)throw new Error("Pet slots released");
      const style=deps.style(source);entry.style=style;
      return Promise.all([deps.load(source),style.loaded]);
    }).then(([module])=>{
      if(typeof module.Companion!=="function"||typeof module.OrbitHost!=="function")throw new Error("Invalid pet bundle");
      return module;
    });
    leases.set(mode,entry);
  }
  entry.refs++;let released=false;
  return {ready:entry.ready,release(){
    if(released)return;released=true;
    if(--entry.refs===0){entry.disposed=true;entry.style?.remove();if(leases.get(mode)===entry)leases.delete(mode);}
  }};
}
function usePetSlot(name){
  const {snapshot}=useModules();
  const allowed=optionalUiEnabled(snapshot,"pet");
  const mode=snapshot?.installMode==="public"?"public":"legacy";
  const [ready,setReady]=useState(null);
  useLayoutEffect(()=>{
    setReady(null);
    if(!allowed)return;
    let live=true,lease;
    try{lease=acquirePet(mode);lease.ready.then(module=>{if(live)setReady({mode,module});},()=>{lease.release();});}
    catch{/* Missing or damaged package never creates a live slot. */}
    return()=>{live=false;lease?.release();};
  },[allowed,mode]);
  if(!allowed||ready?.mode!==mode)return null;
  return ready.module[name];
}
export function PetCompanion(props){const Pane=usePetSlot("Companion");return Pane?html`<${Pane} ...${props}/>`:null}
export function PetHost(props){const Pane=usePetSlot("OrbitHost");return Pane?html`<${Pane} ...${props}/>`:null}
