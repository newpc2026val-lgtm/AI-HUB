// One atomic renderer draft record; all selected original paths stay either in RAM or in DPAPI.
const prefix="hub:composer:2:",v1="hub:composer-receipts:1:",valid=/^(?:home|chat:[a-zA-Z0-9_-]{1,120})$/,RID=/^[a-f0-9]{40}$/,CID=/^[a-f0-9]{32}$/;
export const records=new Map(),live=new Map();
const docs=new Map(),failed=new Set(),MAX=590000;
const old=scope=>scope==="home"?"hub:home-draft:1":"draft:"+scope.slice(5);
export const newId=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,"0")).join("");
const caption=n=>"〔"+n+"〕", nameOK=n=>typeof n==="string"&&n.length>0&&n.length<300&&!/[\\/\x00-\x1f]/.test(n);
const base=p=>p.split(/[\\/]/).at(-1)||"file";
const key=scope=>prefix+scope;
export const prose=parts=>parts.map(x=>x.t??caption(x.n)).join("");
function parse(raw,version){
 if(!raw||raw.length>MAX)return null;const doc=JSON.parse(raw);
 if(doc?.v!==version||!Array.isArray(doc.parts)||doc.parts.length>2200)return null;
 const seen=new Set();let count=0;const parts=[];
 for(const x of doc.parts){
  if(x&&typeof x.t==="string"&&Object.keys(x).length===1){parts.push({t:x.t});continue}
  if(!x||typeof x!=="object"||!nameOK(x.n)||Object.keys(x).some(k=>!["n","r","id"].includes(k))||(x.r!==undefined&&!RID.test(x.r))||++count>64)return null;
  const id=version===1?newId():x.id;if(!CID.test(id)||seen.has(id))return null;seen.add(id);parts.push({id,n:x.n,...(x.r?{r:x.r}:{})})
 }return parts;
}
function load(scope){
 if(!valid.test(scope))return [];
 if(docs.has(scope))return docs.get(scope);
 let p=[];
 try{
  const current=localStorage.getItem(key(scope));
  if(current!==null){p=parse(current,2);if(!p){p=[];failed.add(scope)}}
  else {
   const oldText=localStorage.getItem(old(scope))||"",oldRecord=localStorage.getItem(v1+scope);
   if(oldRecord){p=parse(oldRecord,1);if(!p||prose(p)!==oldText){docs.set(scope,[]);failed.add(scope);return []}}
   else p=oldText?[{t:oldText}]:[];
   if(oldRecord||oldText)persist(scope,p)
  }
 }catch{failed.add(scope);p=[]}
 docs.set(scope,p);return p;
}
function persist(scope,p){
 // A failing setItem is atomic: never leave a second independently written receipt record.
 // If quota prevents updating, remove obsolete copies and retain the current draft in RAM.
 try{
  const json=JSON.stringify({v:2,parts:p});if(json.length>MAX)throw Error("draft size");
  localStorage.setItem(key(scope),json);failed.delete(scope);
  for(const k of [old(scope),v1+scope]){try{localStorage.removeItem(k)}catch{}}
  return true
 }catch{
  failed.add(scope);for(const k of [key(scope),old(scope),v1+scope]){try{localStorage.removeItem(k)}catch{}}
  return false
 }
}
function sanitized(scope,parts){
 // Attachment identity comes only from controlled nodes; text is never parsed into a file.
 // If a path was copied from a selected chip into prose, do not leave that picker path in storage.
 const paths=[...(records.get(scope)?.values()||[])].filter(x=>typeof x.path==="string"&&x.path).sort((a,b)=>b.path.length-a.path.length);
 return parts.map(x=>{if(typeof x.t!=="string")return x;let t=x.t;for(const r of paths){t=t.split(r.path).join(caption(base(r.path)));const alt=r.path.replaceAll("\\","/");if(alt!==r.path)t=t.split(alt).join(caption(base(r.path)))}return {t}})
}
const refMap=scope=>{if(!records.has(scope))records.set(scope,new Map());return records.get(scope)};
export const getReference=(scope,id)=>refMap(scope).get(id);
export const getParts=scope=>load(scope);
export const storageFailed=scope=>failed.has(scope);
export const needsRecovery=scope=>load(scope).some(x=>x.id&&!getReference(scope,x.id)?.path);
export const pendingDraft=scope=>needsRecovery(scope)?{v:2,parts:load(scope)}:null;
export const hasAttachments=scope=>load(scope).some(x=>x.id);
export const rendered=(scope,parts=load(scope))=>parts.map(x=>x.t??(getReference(scope,x.id)?.path?'"'+getReference(scope,x.id).path+'"':caption(x.n))).join("");
export function makeReference(scope,r,id=newId()){
 if(!valid.test(scope)||!CID.test(id)||typeof r.path!=="string"||!r.path||/[\r\n"\0]/.test(r.path)||r.path.length>2000||!nameOK(base(r.path)))return null;
 const part={id,n:base(r.path),...(RID.test(r.receipt||"")?{r:r.receipt}:{})};
 refMap(scope).set(id,{...r});return part
}
export function bindReference(scope,part,r){return makeReference(scope,r,part.id)}
export function commitParts(scope,parts){
 if(!valid.test(scope))return {value:"",ok:false};
 const next=[];const seen=new Set();let count=0;
 for(const x of parts){
  if(typeof x.t==="string"){if(x.t){const last=next.at(-1);if(last&&typeof last.t==="string")last.t+=x.t;else next.push({t:x.t})}continue}
  if(!CID.test(x.id)||!nameOK(x.n)||++count>64)continue;
  const p={id:x.id,n:x.n,...(RID.test(x.r||"")?{r:x.r}:{})};if(seen.has(p.id)){const r=getReference(scope,p.id);p.id=newId();if(r)refMap(scope).set(p.id,r)}seen.add(p.id);next.push(p)
 }
 docs.set(scope,next);const value=rendered(scope,next);live.set(scope,value);const ok=persist(scope,sanitized(scope,next));return {value,ok}
}
export function getDraft(scope){return valid.test(scope)?rendered(scope):""}
export function saveDraft(scope,value){
 if(!valid.test(scope)||typeof value!=="string")return;
 // Parent state receives this exact projection after a structural editor commit.
 // A stale display-string update must never reconstruct or match chips.
 if(value===rendered(scope))return;
 if(!value){commitParts(scope,[]);return}
 commitParts(scope,[{t:value}])
}
export function textOnly(scope){const p=load(scope),plain=p.map(x=>x.t??x.n).join("");commitParts(scope,[{t:plain}]);return plain}
