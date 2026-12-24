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
 if(d.modules.some(m=>!m||typeof m.id!=="string"||typeof m.installed!=="boolean"||typeof m.enabled!=="boolean"))throw new Error("invalid module registry row");
 if(![...builtInIds].every(id=>d.modules.some(m=>m.id===id)))throw new Error("missing builtin module");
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
 return (snapshot?.modules||[]).filter(m=>m.installed&&m.enabled&&isCustomId(m.id)&&m.panel&&Array.isArray(m.panel.fields)&&m.routes?.includes("/module/"+m.id));
}
export function routeModule(route){
 for(const [base,id] of Object.entries(builtins))if(route===base||route.startsWith(base+"/"))return id;
 if(route.startsWith("/module/"))return route.slice("/module/".length);
 if(route==="mistralember")return "hub.mistralember";
 return null;
}
export function moduleEnabled(snapshot,id){
 if(!id)return true;
 const row=snapshot?.modules?.find(m=>m.id===id);
 // Existing optional panes work with pre-upgrade servers or initial loading.
 // Unknown custom modules never become executable routes on that fallback.
 return row?row.installed&&(row.effectiveEnabled??row.enabled):builtInIds.has(id);
}
export const routeEnabled=(snapshot,route)=>moduleEnabled(snapshot,routeModule(route));
export async function loadModules(){
 if(!KEY)return;
 if(loading)return loading;
 const serial=generation;emit({pending:true});
 loading=GET(endpoint,{quiet:true,timeout:10000}).then(validSnapshot).then(d=>{
   if(serial===generation)emit({snapshot:d,error:false});
   return d;
 }).catch(()=>{if(serial===generation)emit({error:true});return null;}).finally(()=>{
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
    await loadModules();throw err;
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
