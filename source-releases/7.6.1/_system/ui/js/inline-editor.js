import {getDraft,saveDraft,pendingDraft,needsRecovery,textOnly,prose,getParts,commitParts,getReference,makeReference,bindReference,rendered,storageFailed,hasAttachments} from "./draft-recovery.js";
export {getDraft,saveDraft,needsRecovery,hasAttachments};
import {ICONS} from "./icons.js";
import {html,Fragment,useRef,useEffect,useState,useLayoutEffect,POST,toast,confirmBox} from "./lib.js";
import {getLang} from "./i18n.js";
const L=(u,e)=>getLang()==="en"?e:u;
export function localChatDraft(id){return getDraft("chat:"+id)}
export function saveChatDraft(id,value){saveDraft("chat:"+id,value)}
const quote=p=>'"'+p+'"';
// Walk actual editor nodes, not guessed matches in serialized strings.
function partsOf(root){
 const out=[];const txt=t=>{if(t)out.push({t:t.replace(/\u200b/g,"")})};
 const walk=n=>{
  if(n.nodeType===3){txt(n.data);return}
  if(n.nodeType!==1)return;
  if(n._part){out.push({...n._part});return}
  if(n.tagName==="BR"){txt("\n");return}
  for(const c of n.childNodes){if(c.nodeType===1&&/^(DIV|P)$/.test(c.tagName)&&out.length&&!(out.at(-1)?.t||"").endsWith("\n"))txt("\n");walk(c)}
 };
 walk(root);return out
}
const ordered=(root,scope)=>rendered(scope,partsOf(root));
let held=null;
function token(part,scope){
 const ref=getReference(scope,part.id);
 const el=document.createElement("span");el._part=part;el.className="file-ref"+(ref?.path?"":" ref-pending");el.dataset.chipId=part.id;
 if(ref?.path)el.dataset.reference=ref.path;else el.dataset.pendingName=part.n;
 el.contentEditable="false";el.draggable=true;el.tabIndex=0;
 el.setAttribute("aria-label",ref?.path?L("Файл: ","File: ")+ref.path:L("Збережене вкладення: ","Saved attachment: ")+part.n);
 const label=document.createElement("span");label.textContent=part.n;
 const mark=document.createElement("i");mark.setAttribute("aria-hidden","true");const glyph=/\\.(png|jpg|jpeg|avif|gif|bmp|webp)$/i.test(part.n)?"image":"file";mark.innerHTML='<svg data-hub-icon="'+glyph+'" viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'+ICONS[glyph]+'</svg>';el.append(mark,label);
 if(ref?.preview){const pic=document.createElement("img");pic.src=ref.preview;pic.draggable=false;pic.alt="";pic.className="ref-preview";el.append(pic)}
 return el
}
function restore(el,scope,parts=getParts(scope)){
 const frag=document.createDocumentFragment();for(const x of parts)frag.append(typeof x.t==="string"?document.createTextNode(x.t):token(x,scope));el.replaceChildren(frag)
}
export async function resolvedDraftForSend(target,scope,current){
 if(!hasAttachments(scope))return current;const el=target?.current,ticket=el?._refToken;
 const r=await el?._resolveRefsForSend?.();
 if(typeof r!=="string"||!el?.isConnected||el._refToken!==ticket||el._draftScope!==scope){toast(L("Не всі вкладення доступні. Виберіть файли ще раз або «Тільки текст».","Some attachments are unavailable. Reselect them or choose Text only."),"warn");return null}
 return r
}
export function filePathUnavailable(){
 toast(L("Щоб додати оригінальний шлях, виберіть файл кнопкою + у вікні Hub.","Use + in the desktop Hub to reference the original file path."),"warn")
}
async function pasteLocalCopies(files,callback,node){
 const ticket=node?._refToken;const eligible=()=>!!ticket&&node.isConnected&&node._refToken===ticket;if(!callback||!files.length||!eligible())return;
 if(!await confirmBox(L("Зберегти вставлений файл локально?","Save the pasted file locally?"),
 L("Буфер обміну не містить шляху до оригіналу. Hub може створити локальну копію й вставити лише посилання на неї. Запит не буде надіслано.","The clipboard has no original file path. Hub can save a local copy and insert only a path reference. Nothing will be sent."),
 L("Створити копію","Create local copy")))return;
 if(eligible()){const deliver=item=>{if(eligible()){node._insertRefs?.([item]);return true}return false};deliver.valid=eligible;callback(files,deliver)}
}
export async function pickReferences(target){
 const el=target.current;if(!el||el.getAttribute("aria-readonly")==="true")return;
 const ticket=el._refToken,scope=el._draftScope;if(!ticket||el._pickerTicket===ticket)return;
 const eligible=()=>target.current===el&&el.isConnected&&el._refToken===ticket;el._pickerTicket=ticket;
 try{
   const r=await POST("/api/v5/desktop-action/files",{scope}, {quiet:true,timeout:601000});
   if(eligible())el._insertRefs?.(r.items||r.paths?.map(path=>({path}))||[]);
 }catch{if(eligible())toast(L("Не вдалося відкрити вибір файлів.","Could not open the file picker."),"warn")}
 finally{if(el._pickerTicket===ticket)delete el._pickerTicket}
}
export function InlineEditor({target,scope,value,onChange,onSend,onAnonymousFiles,placeholder,readonly=false,disabledRefs=false}){
 const last=useRef(null),props=useRef();props.current={value,onChange,onSend,onAnonymousFiles,readonly,disabledRefs};
 const node=target;const [recovering,setRecovering]=useState(false),[missing,setMissing]=useState([]),[,bumpDraft]=useState(0);
 useEffect(()=>{setRecovering(false);setMissing([])},[scope]);
 async function recover(reselect=false,forSend=false,selectedId=null){
  const snap=getParts(scope),el=node.current,ticket=el?._refToken;
  if(!ticket||recovering||el._recovery)return null;
  const pending=snap.filter(x=>x.id&&!getReference(scope,x.id)?.path);
  if(!pending.length)return rendered(scope,snap);
  el._recovery=ticket;setRecovering(true);
  const still=()=>node.current===el&&el.isConnected&&el._refToken===ticket&&getParts(scope)===snap;
  try{
   if(reselect){
    // Replace only the individually identified unavailable chip. Never guess by basename.
    const chosen=pending.find(x=>x.id===selectedId)||pending.find(x=>missing.includes(x.id))||pending[0];
    const at=snap.filter(x=>x.id&&x.n===chosen.n).indexOf(chosen)+1;
    const copies=snap.filter(x=>x.id&&x.n===chosen.n).length;
    if(!await confirmBox(L("Вибрати файл для вкладення?","Reselect this attachment?"),chosen.n+(copies>1?" · "+at+"/"+copies:""),L("Вибрати файл","Choose file"))||!still())return null;
    const r=await POST("/api/v5/desktop-action/files",{scope},{quiet:true,timeout:601000});if(!still())return null;const row=r.items?.length===1?r.items[0]:null;
    if(!row){toast(L("Виберіть один файл.","Choose one file."),"warn");return null}
    const replacement=bindReference(scope,chosen,row);if(!replacement)return null;
    const next=snap.map(x=>x.id===chosen.id?replacement:x);const result=commitParts(scope,next);restore(el,scope);last.current=null;props.current.onChange(result.value);setMissing([]);bumpDraft(n=>n+1);return result.value
   }
   const ids=[...new Set(pending.map(x=>x.r).filter(Boolean))];let items=[];
   if(ids.length){const r=await POST("/api/v5/desktop-action/draft-references",{scope,receipts:ids},{quiet:true,timeout:9000});if(!r?.ok)throw Error("not verified");items=(r.items||[]).filter(x=>x.available===true&&typeof x.path==="string")}
   if(!still())return null;
   const byId=new Map(items.map(x=>[x.receipt,x]));const unresolved=[];
   // Only receipt identity grants a restored original path. Names are not authority.
   const next=snap.map(x=>{if(!pending.includes(x))return x;const r=byId.get(x.r);if(!r){unresolved.push(x.id);return x}const p=bindReference(scope,x,r);if(!p){unresolved.push(x.id);return x}return p});
   const result=commitParts(scope,next);restore(el,scope);last.current=null;props.current.onChange(result.value);setMissing(unresolved);bumpDraft(n=>n+1);
   return unresolved.length?null:result.value
  }catch{if(still())setMissing(pending.map(x=>x.id));return null}
  finally{if(el?._recovery===ticket)delete el._recovery;if(el?.isConnected&&el._refToken===ticket)setRecovering(false)}
 }
 function selection(){
   const sel=getSelection();if(sel?.rangeCount){const r=sel.getRangeAt(0);if(node.current.contains(r.commonAncestorContainer))last.current=r.cloneRange()}
 }
 function rangeAt(x,y){
   const r=document.caretRangeFromPoint?.(x,y);
   if(r&&node.current.contains(r.commonAncestorContainer)){
     const chip=(r.startContainer.nodeType===1?r.startContainer:r.startContainer.parentElement)?.closest("[data-chip-id]");
     if(chip){const b=chip.getBoundingClientRect();const nr=document.createRange();if(x>b.x+b.width*.5)nr.setStartAfter(chip);else nr.setStartBefore(chip);nr.collapse(true);return nr}return r
   } return null
 }

 function insert(contents,r=null){
   const root=node.current;if(!root||props.current.readonly)return;
   r=r||last.current;
   if(!r||!root.contains(r.commonAncestorContainer)){r=document.createRange();r.selectNodeContents(root);r.collapse(false)}
   r.deleteContents();const f=document.createDocumentFragment();contents.forEach(n=>f.append(n));
   const tail=f.lastChild;if(!tail)return;r.insertNode(f);r.setStartAfter(tail);r.collapse(true);
   const sel=getSelection();root.focus({preventScroll:true});sel.removeAllRanges();sel.addRange(r);
   last.current=r.cloneRange();sync()
 }
 function sync(){const root=node.current;if(!root)return;
   const parts=partsOf(root),result=commitParts(scope,parts);if(!result.value&&root.querySelector("br:only-child"))root.replaceChildren();
   root.dataset.empty=String(!result.value);props.current.onChange(result.value);bumpDraft(n=>n+1);selection()
 }
 useLayoutEffect(()=>{
   const el=node.current;if(!el)return;const val=props.current.value||"";
   const changed=el._draftScope!==scope;if(changed){el._draftScope=scope;el._refToken=Symbol();last.current=null;if(held?.root===el)held=null}
   if(changed||ordered(el,scope)!==val){if(val!==getDraft(scope))saveDraft(scope,val);restore(el,scope);last.current=null}
   el._resolveRefsForSend=()=>recover(false,true);
   el.dataset.empty=String(!val);
 },[value,scope,readonly]);
 useLayoutEffect(()=>{
  const el=node.current;const ticket=el._refToken;
  el._insertRefs=(arr,r)=>{if(!el.isConnected||el._draftScope!==scope||el._refToken!==ticket||props.current.disabledRefs||props.current.readonly)return;const refs=(arr||[]).filter(x=>x&&typeof x.path==="string"&&x.path&&!/[\r\n"\0]/.test(x.path));if(!refs.length)return;
    if(getParts(scope).filter(x=>x.id).length+refs.length>64){toast(L("До 64 вкладень у запиті.","Up to 64 attachments per request."),"warn");return}
    const sequence=[];refs.forEach((x,i)=>{const part=makeReference(scope,x);if(!part)return;if(i)sequence.push(document.createTextNode(" "));sequence.push(token(part,scope))});
    sequence.push(document.createTextNode("\u200b"));insert(sequence,r)
  };
  const localDrop=e=>{const d=e.detail||{};if(d.scope!==scope)return;const dest=document.elementFromPoint(d.x,d.y);if(el.contains(dest)||dest?.closest(".home-composer,.composer")?.contains(el)){
      el._insertRefs(d.items||[],rangeAt(d.x,d.y))}};
  document.addEventListener("selectionchange",selection);window.addEventListener("hub-file-drop",localDrop);
  return()=>{if(el._refToken===ticket){delete el._insertRefs;delete el._resolveRefsForSend;delete el._draftScope;delete el._refToken}document.removeEventListener("selectionchange",selection);window.removeEventListener("hub-file-drop",localDrop);if(held?.root===el)held=null}
 },[scope]);
 const dragStart=e=>{const chip=e.target.closest("[data-chip-id]");if(!chip)return;held={root:node.current,chip};e.dataTransfer.effectAllowed="move";e.dataTransfer.setData("application/x-hub-file-ref","1")};
 const drop=e=>{e.preventDefault();e.stopPropagation();
   if(props.current.readonly||props.current.disabledRefs)return;
   const r=rangeAt(e.clientX,e.clientY);
   if(held&&held.root===node.current&&held.chip.isConnected&&e.dataTransfer.types.includes("application/x-hub-file-ref")){
      const chip=held.chip;held=null;if(!r||chip.contains(r.commonAncestorContainer))return;insert([chip,document.createTextNode("\u200b")],r);return
   }
   if(e.dataTransfer.files?.length){filePathUnavailable();return}
   const plain=e.dataTransfer.getData("text/plain");if(plain)insert([document.createTextNode(plain)],r)
 };
  const pending=pendingDraft(scope),nPending=pending?.parts.filter(x=>x.id&&!getReference(scope,x.id)?.path).length||0;
 return html`<${Fragment}>${storageFailed(scope)&&html`<div class="draft-recovery" role="alert">${L("Чернетку не збережено на диску. Збережіть текст перед закриттям.","Draft could not be saved to disk. Save your text before closing.")}</div>`}${pending&&!readonly&&html`<div class="draft-recovery" role="group" aria-label=${L("Вкладення чернетки","Draft attachments")}><span>${missing.length?L("Файли недоступні: ","Files unavailable: ")+getParts(scope).filter(x=>missing.includes(x.id)).slice(0,3).map(x=>x.n).join(", "):L("Посилання в чернетці: ","References in this draft: ")+nPending}</span>
  <button type="button" disabled=${recovering} onClick=${()=>recover(missing.length>0||!pending.parts.some(x=>x.r))}>${missing.length?L("Вибрати файли…","Reselect files…"):L("Відновити","Restore")}</button>
  <button type="button" disabled=${recovering} onClick=${()=>{const v=textOnly(scope);props.current.onChange(v);setMissing([]);bumpDraft(n=>n+1)}}>${L("Тільки текст","Text only")}</button></div>`}
 <div class="inline-editor" ref=${node} role="textbox" contenteditable=${readonly?"false":"true"} aria-readonly=${readonly?"true":"false"} aria-label=${placeholder} aria-multiline="true" data-placeholder=${placeholder} spellcheck="true"
   onInput=${sync} onMouseUp=${selection} onKeyUp=${selection}
   onKeyDown=${e=>{if(e.isComposing||e.keyCode===229||readonly)return;
      const chip=e.target.closest?.("[data-chip-id]");if(chip&&["Delete","Backspace"].includes(e.key)){e.preventDefault();chip.remove();sync();return}
      if(e.key==="Enter"){e.preventDefault();if(e.shiftKey)insert([document.createTextNode("\n")]);else if(!e.repeat)props.current.onSend?.()}}}
   onPaste=${e=>{e.preventDefault();if(readonly)return;const fs=[...(e.clipboardData?.files||[])];if(fs.length&&!disabledRefs){pasteLocalCopies(fs,props.current.onAnonymousFiles,node.current);return}const text=e.clipboardData?.getData("text/plain");if(text)insert([document.createTextNode(text)])}}
   onDragStart=${dragStart} onDragOver=${e=>{e.preventDefault();e.stopPropagation();if(held)e.dataTransfer.dropEffect="move"}} onDragEnd=${()=>{held=null}} onDblClick=${e=>{const chip=e.target.closest?.("[data-pending-name]");if(chip)recover(true,false,chip.dataset.chipId)}} onDrop=${drop}></div></${Fragment}>`;
}