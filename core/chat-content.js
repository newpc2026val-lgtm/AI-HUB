"use strict";
/* This renderer is deliberately text-only. A model reply, fenced source, diff,
 * event label or selected file is never interpreted as HTML or an action. */
globalThis.hubChatContent=(()=>{
 const staged=new Map(), toolStates=new Map([
  ["pending",["Очікує","Pending"]],["running",["Виконується","Running"]],
  ["completed",["Завершено","Completed"]],["error",["Помилка","Failed"]],
  ["failed",["Помилка","Failed"]],["cancelled",["Скасовано","Cancelled"]]
 ]);
 const limit=1600,maxBytes=12000,maximumRows=4;
 const ghost=(label,fn)=>btn(label,fn,"btn ghost sm");
 const stack=(...nodes)=>div("stack",...nodes);
 const basic=s=>typeof s==="string"?s:"";
 function codeBlock(lines,language){
  const text=lines.join("\n"), code=el("code","");
  const label=language||t("Код","Code");
  if(language.toLowerCase()==="diff"||language.toLowerCase()==="patch"){
   lines.forEach((s,i)=>{
    if(i)code.append("\n");
    const cls=s.startsWith("@@")?"chat-diff-hunk":s.startsWith("+")?"chat-diff-add":s.startsWith("-")?"chat-diff-remove":"";
    code.append(cls?el("span",cls,s):document.createTextNode(s));
   });
  }else code.textContent=text;
  const copy=ghost(t("Копіювати","Copy"),async()=>{
   try{
    if(!navigator.clipboard?.writeText)throw Error();
    await navigator.clipboard.writeText(text);notify(t("Код скопійовано","Code copied"));
   }catch{
    const selection=window.getSelection();
    if(!selection){notify(t("Буфер обміну недоступний","Clipboard unavailable"));return}
    const range=document.createRange();range.selectNodeContents(code);
    selection.removeAllRanges();selection.addRange(range);
    notify(t("Код виділено. Натисніть Ctrl+C.","Code selected. Press Ctrl+C."));
   }
  });
  const pre=el("pre","",code);pre.tabIndex=0;pre.setAttribute("aria-label",label);
  return div("chat-code",div("chat-code-head",el("small","",label),copy),pre);
 }
 function textBlocks(raw){
  const frag=document.createDocumentFragment(),lines=basic(raw).split(/\r\n?|\n/);
  let plain=[], code=null, lang="", fence="";
  const flush=()=>{if(plain.length){frag.append(el("span","chat-prose",plain.join("\n")));plain=[]}};
  for(const line of lines){
   const edge=/^ {0,3}(\x60{3,12}|~{3,12})(?:[ \t]*([\w+.#-]{0,24}))?[ \t]*$/.exec(line);
   if(code===null&&edge){flush();fence=edge[1];lang=edge[2]||"";code=[];continue}
   if(code!==null){
    if(edge&&!edge[2]&&edge[1][0]===fence[0]&&edge[1].length>=fence.length){frag.append(codeBlock(code,lang));code=null}
    else code.push(line);
   }else plain.push(line);
  }
  if(code!==null)frag.append(codeBlock(code,lang));else flush();
  return frag;
 }
 function messageBody(m){
  const body=div("body",textBlocks(m.text));
  if(m.type==="assistant"&&Array.isArray(m.parts)){
   for(const x of m.parts.slice(0,24)){
    if(!x||x.type!=="tool")continue;
    const tag=basic(x.label).replace(/[\u0000-\u001f\u007f]/g," ").slice(0,64);
    const status=toolStates.get(x.status);
    if(!tag||!status)continue;
    body.append(div("chat-tool-status",el("small","",t("Дія інструмента","Tool event")),el("strong","",tag),el("span","",t(...status))));
   }
  }
  return body;
 }
 function nameOf(file){return basic(file?.name).split(/[\\/]/).at(-1).replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g,"").slice(0,96)}
 function compose(prior,item){return (prior?prior+"\n\n":"")+"📎 "+item.name+"\n"+item.preview}
 function clear(sid){if(sid===undefined)staged.clear();else staged.delete(sid)}
 function descriptors(sid){return (staged.get(sid)||[]).map(x=>({id:x.id,name:x.name,size:x.size}))}
 function restoreFiles(sid,rows){if(staged.has(sid))return;staged.set(sid,rows.filter(x=>typeof x.id==="string"&&typeof x.name==="string").map(x=>({...x,file:null,reading:false,preview:null})))}
 function attachmentPanel({sid,isCurrent,getDraft,apply,persist=null,changed=()=>{}}){
  const area=div("chat-attachment-summary");
  const input=el("input","attach-local-file");
  input.type="file";input.accept=".txt,.md,text/plain,text/markdown";input.multiple=true;input.hidden=true;
  const label=t("Додати текстовий файл","Add a text file");input.setAttribute("aria-label",label);
  let replacing=null;
  const choose=ghost(t("Прикріпити текст","Attach text"),()=>{replacing=null;input.multiple=true;input.click()});
  const group=div("actions",choose,input), list=div("stack chat-attachment-list");
  const hint=el("small","attachment-status");hint.setAttribute("role","status");
  const rows=()=>staged.get(sid)||[];
  function drop(item){let items=rows().filter(x=>x!==item);if(items.length)staged.set(sid,items);else staged.delete(sid)}
  function show(item,content){
   if(!isCurrent()||!rows().includes(item))return;
   const preview=el("pre","chat-file-preview",content);preview.tabIndex=0;
   const count=el("small","",content.length+" "+t("символів","characters"));
   const fits=compose(getDraft(),item).length<=limit;
   const add=btn(t("Додати до чернетки","Add to draft"),()=>{
    if(!isCurrent()||!rows().includes(item)||item.preview===null){dialog.close();return}
    const next=compose(getDraft(),item);
    if(next.length>limit){notify(t("Текст не вміщується у чернетку.","Text would exceed the draft limit."));return}
    drop(item);dialog.close();apply(next);refresh();changed();
   },"btn primary");
   add.disabled=!fits;
   openPanel(item.name,count,preview,p(fits?t("Текст ще не додано й не надіслано. Після додавання його можна змінити перед надсиланням.","Not yet added or sent. You can edit the text in your draft before sending."):
    t("Разом із чернеткою це перевищує 1600 символів. Нічого не обрізано. Можна скопіювати потрібний уривок.","This would exceed the 1,600-character draft limit. Nothing was truncated. You can copy an excerpt.")),
    div("actions",ghost(t("Назад","Back"),()=>dialog.close()),persist&&!item.stored&&item.file?ghost(t("Зберегти локальну копію","Keep a local copy"),async()=>{
      if(!isCurrent()||!rows().includes(item))return;
      const ok=await globalThis.hubChatDrafts.copy(persist,item.id,content);
      if(!isCurrent()||!rows().includes(item))return;
      if(ok){item.stored=true;notify(t("Копію захищено у профілі Windows","Copy saved in your Windows profile"));show(item,content)}
      else notify(t("Копію не збережено. Оригінал не змінено.","Copy was not saved. The original is unchanged."));
    }):null,add));
  }
  async function inspect(item){
   if(!isCurrent()||item.reading||!rows().includes(item))return;
   const origin=dialog.open?dialog.firstChild:null;
   const ok=()=>isCurrent()&&rows().includes(item)&&(dialog.open?dialog.firstChild:null)===origin;
   if(item.preview!==null){show(item,item.preview);return}
   item.reading=true;
   try{
    if(!item.file&&item.stored&&persist){const saved=await globalThis.hubChatDrafts.openCopy(persist,item.id);if(ok()){item.preview=saved;show(item,saved)}return}
    if(!item.file)return;
    const buf=await item.file.arrayBuffer();
    if(!ok())return;
    if(buf.byteLength>maxBytes)throw Error();
    const content=new TextDecoder("utf-8",{fatal:true}).decode(buf).replace(/\r\n?/g,"\n");
    if(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(content))throw Error();
    item.preview=content;show(item,content);
   }catch{if(ok()){hint.textContent=t("Не вдалось прочитати звичайний текст UTF-8. Дані не надіслано.","Could not read plain UTF-8 text. Nothing was sent.");notify(hint.textContent)}}
   finally{item.reading=false}
  }
  function refresh(){
   const items=rows();
   list.replaceChildren(...items.map(item=>div("row between wrap chat-attachment-item",
    el("span","",item.name+" · "+item.size+" B"+(!item.file&&!item.stored?t(" · виберіть файл знову"," · choose file again"):"")),div("actions",
    item.file||item.stored?ghost(t("Переглянути локально","Preview locally"),()=>inspect(item)):ghost(t("Вибрати файл знову","Choose file again"),()=>{replacing=item.id;input.multiple=false;input.click()}),
    ghost(t("Прибрати","Remove"),()=>{drop(item);refresh();changed()})))));
   choose.disabled=items.length>=maximumRows;
   if(items.length)hint.textContent=t("Вибрано локально. Вміст не додається до повідомлення автоматично.","Selected locally. Contents are not automatically included in messages.");
   else hint.textContent="";
  }
  input.onchange=()=>{
   if(!isCurrent())return;
   const items=[...rows()];let skipped=0;
   if(replacing){const item=items.find(x=>x.id===replacing),file=input.files?.[0];replacing=null;input.multiple=true;
    if(!item||!file||nameOf(file)!==item.name||file.size!==item.size){input.value="";hint.textContent=t("Назва й розмір не збігаються. Приберіть старий запис, щоб обрати інший файл.","Name and size differ. Remove the old entry to choose a different file.");return}
    item.file=file;item.preview=null;input.value="";refresh();changed();return;
   }
   for(const file of Array.from(input.files||[])){
    const name=nameOf(file);
    if(!name||!/\.(txt|md)$/i.test(name)||file.size>maxBytes||items.length>=maximumRows){skipped++;continue}
    items.push({id:crypto.randomUUID(),file,name,size:file.size,preview:null,reading:false,stored:false});
   }
   input.value="";
   if(items.length)staged.set(sid,items);
   refresh();changed();if(skipped)hint.textContent=t("Приймаються до 4 файлів .txt або .md, кожен до 12 000 байтів.","Choose up to four .txt or .md files, 12,000 bytes each.");
  };
  refresh();area.append(group,list,hint);return area;
 }
 return Object.freeze({messageBody,attachmentPanel,clear,descriptors,restoreFiles});
})();

/* Protected Hub-only persistence, independent of inference and the OpenCode protocol.
 * Saves are serialized and coalesced; a slow restore never replaces typed text. */
globalThis.hubChatDrafts=(()=>{
 const states=new Map(),selected=new Set();
 const api=async(body,exit=false)=>{
  const res=await fetch("/engine",{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},body:JSON.stringify(body),keepalive:exit,signal:AbortSignal.timeout(22000)});
  if(!res.ok)throw Error("private-storage");return res.json();
 };
 const key=(ws,sid)=>ws+"\n"+sid;
 const notifyState=(ctx,status)=>{
  if(ctx.current())ctx.status(status);
 };
 function record(ctx){
  const k=key(ctx.ws,ctx.sid);
  if(!states.has(k))states.set(k,{phase:"loading",timer:0,flight:null,payload:null,dirty:false,ctx});
  return states.get(k);
 }
 function snapshot(ctx){
  return {op:"saveDraft",workspaceId:ctx.ws,sid:ctx.sid,kind:"state",text:ctx.text(),files:ctx.files()};
 }
 async function flush(r,exit=false){
  clearTimeout(r.timer);
  if(r.flight){const ok=await r.flight;if(!ok)return false;if(r.payload)return flush(r,exit);return r.phase!=="error"}
  if(!r.payload)return r.phase!=="error";
  const item=r.payload;r.payload=null;
  const task=(async()=>{
   try{await api(item,exit);r.phase="ready";notifyState(r.ctx,r.payload?"saving":"saved");return true}
   catch{r.phase="error";r.payload=r.payload||item;notifyState(r.ctx,"failed");return false}
  })();
  r.flight=task;const ok=await task;r.flight=null;
  if(ok&&r.payload)return flush(r,exit);return ok;
 }
 function change(ctx,immediate=false){
  if(!ctx.ws)return;const r=record(ctx);r.dirty=true;r.payload=snapshot(ctx);
  if(r.phase==="loading")return;
  if(r.phase==="unreadable"){notifyState(ctx,"failed");return}
  clearTimeout(r.timer);notifyState(ctx,"saving");
  if(immediate)return flush(r);r.timer=setTimeout(()=>flush(r),420);
 }
 async function restore(ctx){
  if(!ctx.ws)return;const k=key(ctx.ws,ctx.sid);
  if(states.has(k)){states.get(k).ctx=ctx;return}
  const r=record(ctx);notifyState(ctx,"loading");
  try{
   const data=await api({op:"readDraft",workspaceId:ctx.ws,sid:ctx.sid});
   if(states.get(k)!==r)return;
   const alreadyDirty=r.dirty;r.phase="ready";if(!alreadyDirty)ctx.restore(typeof data.text==="string"?data.text:"",Array.isArray(data.files)?data.files:[]);
   notifyState(ctx,r.payload||r.flight?"saving":"saved");
   if(alreadyDirty){r.payload=snapshot(r.ctx);await flush(r)}
  }catch{r.phase="unreadable";ctx.refresh?.();notifyState(ctx,"failed")}
 }
 async function selection(ctx,onRestore){
  if(selected.has(ctx.ws))return;selected.add(ctx.ws);
  try{const x=await api({op:"readDraft",workspaceId:ctx.ws});if(typeof x.selected==="string")onRestore(x.selected)}catch{}
 }
 async function remember(ws,sid){try{await api({op:"rememberSession",workspaceId:ws,sid})}catch{}}
 async function copy(ctx,id,text){
  if(!ctx?.ws||!ctx.current())return false;
  const r=record(ctx);
  if(r.phase==="loading"||r.phase==="unreadable")return false;
  r.payload=snapshot(ctx);if(!await flush(r)||!ctx.current())return false;
  const bytes=new TextEncoder().encode(text);
  if(bytes.length>12000)return false;
  try{return (await api({op:"saveDraft",workspaceId:ctx.ws,sid:ctx.sid,kind:"copy",fileId:id,copy64:btoa(String.fromCharCode(...bytes)),confirm:true})).saved===true}catch{return false}
 }
 async function openCopy(ctx,id){
  const v=await api({op:"readDraft",workspaceId:ctx.ws,sid:ctx.sid,fileId:id});
  if(!ctx.current()||typeof v.copy64!=="string"||v.copy64.length>16000)throw Error("scope");
  return new TextDecoder("utf-8",{fatal:true}).decode(Uint8Array.from(atob(v.copy64),c=>c.charCodeAt(0)));
 }
 function state(ctx){const r=states.get(key(ctx.ws,ctx.sid));return !r||r.phase==="loading"?"loading":
  r.phase==="unreadable"||r.phase==="error"?"failed":r.payload||r.flight?"saving":"saved"}
 async function flushAll(exit=false){
  const waits=[];
  for(const r of states.values())if(r.phase!=="loading"&&r.phase!=="unreadable"&&(r.payload||r.flight))waits.push(flush(r,exit));
  return (await Promise.all(waits)).every(Boolean);
 }
 function reset(ws){selected.delete(ws);for(const [k,r] of states){if(k.startsWith(ws+"\n")){clearTimeout(r.timer);states.delete(k)}}}
 function forget(ws,sid){
  const k=key(ws,sid),r=states.get(k);if(r)clearTimeout(r.timer);states.delete(k);
 }
 window.addEventListener("pagehide",()=>{void flushAll(true)});
 window.addEventListener("blur",()=>{void flushAll()});
 document.addEventListener("visibilitychange",()=>{if(document.hidden)void flushAll(true)});
 return Object.freeze({restore,change,selection,remember,copy,openCopy,state,flushAll,forget,reset});
})();

