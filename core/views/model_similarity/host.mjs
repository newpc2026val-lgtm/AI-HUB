/* Reviewed host adapter; the catalog ZIP never supplies JS, URL or executable. */
import {mountSimilarity} from "./card.mjs";

let sheet;
function style(){
 if(!sheet||!sheet.isConnected){sheet=document.createElement("link");sheet.rel="stylesheet";
 sheet.href=new URL("./card.css",import.meta.url).href;document.head.append(sheet);}
}
const shapes={
 "flask-conical":"M9 3h6M10 3v7L4 20h16l-6-10V3M7 16h10",
 layers:"m12 3 9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5",
 copy:"M8 8h12v12H8zM4 15V4h11",
 "chevron-down":"m5 9 7 7 7-7","chevron-up":"m5 15 7-7 7 7",
 list:"M8 6h13M8 12h13M8 18h13M3 6h1M3 12h1M3 18h1",
 "refresh-cw":"M20 10a8 8 0 1 0-2 8M20 4v6h-6","arrow-right":"M4 12h15m-6-6 6 6-6 6",
 info:"M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20M12 11v6M12 7h.01"
};
function icon(name,size){
 if(!shapes[name])return null;
 const e=document.createElementNS("http://www.w3.org/2000/svg","svg");
 for(const [k,v] of Object.entries({viewBox:"0 0 24 24",width:size,height:size,fill:"none",stroke:"currentColor",
 "stroke-width":1.7,"stroke-linecap":"round","stroke-linejoin":"round","aria-hidden":"true"}))e.setAttribute(k,String(v));
 const p=document.createElementNS(e.namespaceURI,"path");p.setAttribute("d",shapes[name]);e.append(p);return e;
}
export function mount(container,{language="uk"}={}){
 style();
 return mountSimilarity(container,{language,icon,
   copy:async text=>{if(typeof text!=="string"||text.length>12000)throw Error("copy");
     await navigator.clipboard.writeText(text);},
   request:async(op,payload,{signal,timeoutMs})=>{
     const ctrl=new AbortController(),abort=()=>ctrl.abort();
     signal.addEventListener("abort",abort,{once:true});
     const timer=setTimeout(abort,Math.min(100000,timeoutMs));
     try{
       if(signal.aborted)return {error:"interrupted"};
       const response=await fetch("/similarity",{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},
             body:JSON.stringify({op,payload}),signal:ctrl.signal,cache:"no-store",credentials:"omit",redirect:"error"});
       if(!response.ok)return {error:"internal"};
       return await response.json();
     }finally{clearTimeout(timer);signal.removeEventListener("abort",abort);}
   }});
}
