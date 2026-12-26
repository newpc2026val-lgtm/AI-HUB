// Module registry: UI projection of native validated state, never executes module code.
import { GET, POST, KEY, useState, useLayoutEffect } from "./lib.js";

const endpoint="/api/modules";
const builtins = Object.freeze({
 "/desktop/thermal":"hub.temperatures", "/telegram":"hub.telegram",
 "/mistralember":"hub.mistralember", "/sky":"hub.skyline", "/control":"hub.skyline",
 "/memory":"hub.skyline", "/models/dubias":"hub.model-similarity"
});
const builtInIds=new Set(Object.values(builtins));
const isLocalId=id=>typeof id==="string"&&/^local\.[a-z0-9][a-z0-9-]{0,62}$/.test(id);
const isCustomId=id=>typeof id==="string"&&/^(local|github)\.[a-z0-9][a-z0-9-]{0,62}$/.test(id);
let state={snapshot:null,error:false,pending:false,writing:false};
const subscribers=new Set();
let queue=Promise.resolve(),generation=0,started=false,loading=null;
function emit(patch){state={...state,...patch};for(const cb of subscribers)cb(state);}
function validSnapshot(d){
 if(!d||!Number.isInteger(d.revision)||!Array.isArray(d.modules))throw new Error("invalid module registry");
 if(d.installMode!==undefined&&d.installMode!=="public"&&d.installMode!=="legacy")throw new Error("invalid installation mode");
 if(d.modules.some(m=>!m||typeof m.id!=="string"||typeof m.installed!=="boolean"||typeof m.enabled!=="boolean"||
    (m.enabled&&!m.installed)||(m.effectiveEnabled!==undefined&&(typeof m.effectiveEnabled!=="boolean"||(m.effectiveEnabled&&!m.enabled)))))throw new Error("invalid module registry row");
 if(new Set(d.modules.map(m=>m.id)).size!==d.modules.length)throw new Error("duplicate module id");
 // Older servers and legacy installations must still enumerate every builtin.
 // Only a host-marked public package may omit some or all trusted builtins.
 if(d.installMode!=="public"&&![...builtInIds].every(id=>d.modules.some(m=>m.id===id)))throw new Error("missing builtin module");
 return d;
}
export function useModules(){
 const [value,setValue]=useState(state);
 useLayoutEffect(()=>{subscribers.add(setValue);setValue(state);
   if(KEY&&!started){started=true;loadModules();}
   return()=>subscribers.delete(setValue);
 },[]);
 return value;
}
export function moduleTitle(m,lang){return String(m?.title?.[lang]??m?.title?.uk??m?.id??"");}
export function localModules(snapshot){
 return (snapshot?.modules||[]).filter(m=>moduleEnabled(snapshot,m.id)&&isCustomId(m.id)&&m.panel&&Array.isArray(m.panel.fields)&&m.routes?.includes("/module/"+m.id));
}
export function routeModule(route){
 for(const [base,id] of Object.entries(builtins))if(route===base||route.startsWith(base+"/"))return id;
 if(route==="/module"||route==="/module/")return "__unknown_module__";
 if(route.startsWith("/module/"))return route.slice("/module/".length);
 if(route==="mistralember")return "hub.mistralember";
 return null;
}
export function moduleEnabled(snapshot,id){
 if(id===null)return true; // core route, not an optional module
 const row=snapshot?.modules?.find(m=>m.id===id);
 // Fail closed before a valid snapshot, after an error, and for an omitted ID.
 return row?.installed===true&&row.enabled===true&&(row.effectiveEnabled===undefined||row.effectiveEnabled===true);
}
export const routeEnabled=(snapshot,route)=>moduleEnabled(snapshot,routeModule(route));
export function loadModules(){
 // A catalog download may finish while another page is saving a preference.
 // Read only after pending writes; a late read cannot restore old settings.
 return state.writing?queue.then(readModules):readModules();
}
async function readModules(){
 if(!KEY)return;
 if(loading)return loading;
 const serial=generation;emit({pending:true});
 loading=GET(endpoint,{quiet:true,timeout:10000}).then(validSnapshot).then(d=>{
   if(serial===generation)emit({snapshot:d,error:false});
   return d;
 }).catch(()=>{if(serial===generation)emit({snapshot:null,error:true});return null;}).finally(()=>{
   loading=null;if(serial===generation)emit({pending:false});
 });
 return loading;
}
export function moduleAction(id,op,details={}){
 const task=async()=>{
  // All actions use the latest accepted revision, no optimistic or retry writes.
  if(loading)await loading;
  const current=state.snapshot;
  const row=current?.modules?.find(m=>m.id===id);
  if(!row||!row.actions?.includes(op))throw new Error("action unavailable");
  generation++;emit({writing:true,pending:false,error:false});
  try{
    const updated=validSnapshot(await POST(endpoint,{op,id,revision:current.revision,...details},{quiet:true,timeout:20000}));
    emit({snapshot:updated,error:false});return updated;
  }catch(err){
    // A stale revision or uncertain write must re-read native state, never replay.
    await readModules();throw err;
  }finally{emit({writing:false});}
 };
 const next=queue.then(task);
 queue=next.catch(()=>{});
 return next;
}
export function targetPin(m,op){
 if(m.source==="builtin")return {};
 const target=op==="rollback"?m.previousVersion:op==="enable"?m.installedVersion:(m.availableVersion||m.version);
 const selected=m.versions?.find(v=>v.version===target);
 if(!selected?.manifestHash)return null;
 return op==="enable"?{manifestHash:selected.manifestHash}:{manifestHash:selected.manifestHash,targetVersion:target};
}
