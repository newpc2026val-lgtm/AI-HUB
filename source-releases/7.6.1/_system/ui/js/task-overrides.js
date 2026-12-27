// In-context overrides here never write global CLI preferences.
import {html,useEffect,useRef,useState,GET,POST,Icon,openPop,confirmBox,toast} from "./lib.js";
import {getLang} from "./i18n.js";
const L=(u,e)=>getLang()==="en"?e:u;
const words={auto:["Автоматично","Automatic"],minimal:["Мінімальна","Minimal"],low:["Низька","Low"],medium:["Середня","Medium"],high:["Висока","High"],xhigh:["Дуже висока","Extra high"],max:["Максимум","Maximum"],default:["Стандартно","Default"]};
const pretty=v=>words[v]?L(...words[v]):v;
// Route generation separates A→B→A from the original A menu.
let routeGeneration=0;window.addEventListener("hashchange",()=>routeGeneration++);
export function scopedMenuGuard(anchor){const route=location.hash,stamp=routeGeneration;return ()=>anchor?.isConnected===true&&location.hash===route&&stamp===routeGeneration}
export function mergeOverrides(current,patch){const n={...(current||{})};for(const [k,v] of Object.entries(patch)){if(v===null)delete n[k];else n[k]=v}return n}
export async function patchConversation(chatId,patch,guard=()=>true){
 if(!guard()||location.hash.replace(/^#/,"")!=="/chat/"+chatId||!Object.keys(patch).length)throw Error("stale");
 const r=await POST("/api/v5/chats/"+encodeURIComponent(chatId)+"/settings",{provider_opts_patch:{cli_overrides_patch:patch}},{quiet:true});
 if(!r?.ok)throw Error("not saved");return guard()
}
function useSettings(open){const [data,set]=useState(null),[failed,setFailed]=useState(false);
 useEffect(()=>{let live=true;if(open&&!data)GET("/api/wb/cli/preferences",{quiet:true,timeout:6000}).then(r=>{if(!r?.groups)throw Error();if(live)set(r)}).catch(()=>{if(live)setFailed(true)});return()=>{live=false}},[open]);return [data,failed]}
export function TaskOverrides({initial={},onApply}){
 const [open,toggle]=useState(false),[v,write]=useState(initial||{}),[data,fail]=useSettings(open);const queue=useRef(Promise.resolve());
 const [custom,setCustom]=useState(!!v.context_window&&!["auto","200k","400k","1m","default","max"].includes(v.context_window));
 const field=(data?.groups||[]).flatMap(g=>g.fields).find(f=>f.key==="effort");
 const apply=(key,x)=>{const delta={[key]:x===""?null:x};queue.current=queue.current.catch(()=>{}).then(async()=>{try{await onApply(delta);write(prev=>mergeOverrides(prev,delta))}catch{toast(L("Зміни не збережено.","Changes were not saved."),"warn")}});return queue.current};
 return html`<details class="task-overrides" data-task-overrides="" onToggle=${e=>toggle(e.currentTarget.open)}><summary><${Icon} name="sliders-horizontal" size=${14}/>${L("Мислення та контекст","Reasoning & context")}<${Icon} name="chevron-down" size=${12}/></summary>
 ${open&&html`<div class="task-overrides-body"><small>${L("Для цього чату","This conversation only")}</small>
 ${field?html`<label>${L("Глибина мислення","Reasoning effort")}<select data-task-effort="" value=${v.effort??""} onChange=${e=>apply("effort",e.currentTarget.value)}><option value="">${L("Типово","Use default")}</option>${field.options.map(x=>html`<option value=${x}>${pretty(x)}</option>`)}</select></label>
 <label>${L("Вікно контексту","Context window")}<select data-task-context="" value=${custom?"custom":v.context_window??""} onChange=${e=>{const x=e.currentTarget.value;setCustom(x==="custom");if(x!=="custom")apply("context_window",x)}}><option value="">${L("Типово","Use default")}</option>${["auto","200k","400k","1m","default","max"].map(x=>html`<option value=${x}>${pretty(x)}</option>`)}<option value="custom">${L("Власне…","Custom…")}</option></select></label>
 ${custom&&html`<label>${L("Токенів","Tokens")}<input placeholder="400k" aria-label=${L("Вікно токенів","Token window")} value=${v.context_window||""} onChange=${e=>{const x=e.currentTarget.value.toLowerCase().trim();if(!x||/^[1-9][0-9]{0,8}[km]?$/.test(x))apply("context_window",x);else toast(L("Вкажіть число токенів, наприклад 400k.","Enter a token count such as 400k."),"warn")}}/></label>`}<details class="extra-task-fields"><summary>${L("Додатково","Advanced")}</summary><${SpecificFields} data=${data} keys=${["thinking","auto_compact","compact_window"]} base=${v} onApply=${async delta=>{await onApply(delta);write(prev=>mergeOverrides(prev,delta))}}/></details>`:html`<span>${fail?L("Параметри недоступні.","Preferences unavailable."):L("Читаємо…","Loading…")}</span>`}</div>`}</details>`
}
function MemoryMenu({initial,folder,onApply}){
 const [v,write]=useState(initial||{}),[data]=useSettings(true);
 const fields=data?.groups?.find(g=>g.id==="memory")?.fields.filter(f=>f.type==="boolean"&&f.workflow==="workspace")||[];
 return html`<div class="task-memory-pop"><div class="am-head">${L("Пам’ять робочої папки","Workspace memory")}</div><small>${folder.name} · ${L("для цього чату","this conversation")}</small>
 ${fields.map(f=>html`<label key=${f.key}>${getLang()==="en"?f.label_en:f.label_uk}<select aria-label=${getLang()==="en"?f.label_en:f.label_uk} value=${typeof v[f.key]==="boolean"?String(v[f.key]):""} onChange=${async e=>{const a=e.currentTarget.value,delta={[f.key]:a===""?null:a==="true"};try{await onApply(delta);write(prev=>mergeOverrides(prev,delta))}catch{toast(L("Зміни не збережено.","Changes were not saved."),"warn")}}}>
 <option value="">${L("Типово","Use default")}</option><option value="true">${L("Увімкнено","On")}</option><option value="false">${L("Вимкнено","Off")}</option></select></label>`)}</div>`
}
export function WorkspaceMemory({folder,initial,onApply}){
 if(!folder?.path)return null;
 return html`<button class="strip-btn memory-anchor" type="button" data-workspace-memory="" aria-label=${L("Пам’ять цієї папки","Memory for this workspace")} onClick=${e=>{const guard=scopedMenuGuard(e.currentTarget);openPop(e,()=>html`<${MemoryMenu} folder=${folder} initial=${initial} onApply=${patch=>{if(!guard())throw Error("stale");return onApply(patch,guard)}}/>`,{align:"left"})}}><${Icon} name="book-open" size=${14}/></button>`
}
export function CurrentCliRun({chatId,provider}){
 const [runs,set]=useState([]),[pending,act]=useState(""),rev=useRef(0);
 const load=async()=>{const ticket=rev.current;try{const r=await GET("/api/wb/cli/runs",{quiet:true,timeout:4000});if(rev.current===ticket&&r?.ok)set((r.runs||[]).filter(x=>typeof x.id==="string"&&x.chat_id===chatId))}catch{}};
 useEffect(()=>{rev.current++;set([]);if(provider!=="workbuddy"||!chatId)return;load();const id=setInterval(()=>{if(!document.hidden)load()},3300);return()=>{rev.current++;clearInterval(id)}},[chatId,provider]);
 if(provider!=="workbuddy"||!runs.length)return null;
 async function stop(run){
  if(pending||!await confirmBox(L("Зупинити цей запит?","Stop this request?"),L("Інші чати продовжать роботу.","Other conversations will keep running."),L("Зупинити","Stop"),true))return;
  act(run.id);try{const r=await POST("/api/wb/cli/interrupt",{id:run.id,chat_id:chatId,confirm:true},{quiet:true,timeout:8000});if(!r?.ok)throw Error();await load()}
  catch{toast(L("Не вдалося підтвердити зупинку запиту.","Could not confirm that the request stopped."),"warn")}finally{act("")}}
 return html`<div class="current-cli-runs" data-current-cli-run="">${runs.map(run=>html`<div key=${run.id}><span aria-live="polite">${run.preview||L("Запит виконується…","Request in progress…")}</span>
 <button type="button" class="btn sm" disabled=${!!pending} onClick=${()=>stop(run)}><${Icon} name="square" size=${12}/>${L("Зупинити","Stop")}</button></div>`)}</div>`
}
function SpecificFields({data,keys,base,onApply}){
 const [values,set]=useState({}),[ack,setAck]=useState({}),[busy,wait]=useState(false),[saved,signal]=useState(false),[bad,flag]=useState(false);
 const fields=(data?.groups||[]).flatMap(g=>g.fields).filter(f=>keys.includes(f.key)&&f.workflow==="task");
 if(!fields.length)return null;
 const change=(key,v)=>{set(prev=>({...prev,[key]:v===""?null:v}));signal(false);flag(false)};
 const save=async()=>{if(!Object.keys(values).length)return;wait(true);try{const delta={};for(const [k,raw] of Object.entries(values)){if(!keys.includes(k))continue;let v=raw;const f=fields.find(f=>f.key===k);if(f?.type==="integer"&&v!==null){v=Number(v);if(!Number.isInteger(v)||v<f.min||v>f.max)throw Error()}delta[k]=v}
  await onApply(delta);setAck(prev=>({...prev,...delta}));set({});signal(true)}catch{flag(true)}finally{wait(false)}};
 return html`<div class="task-overrides-body advanced-fields">${fields.map(f=>{const n=getLang()==="en"?f.label_en:f.label_uk,v=Object.hasOwn(values,f.key)?values[f.key]:Object.hasOwn(ack,f.key)?ack[f.key]:base[f.key],sel=f.type==="select"?f.options.filter(o=>!(f.key==="permission_mode"&&data.values?.permission_mode==="plan"&&o==="default")):f.type==="boolean"?[true,false]:f.key==="compact_window"?["auto","100k","200k","400k","1m"]:null;
 return html`<label key=${f.key}><span>${n}</span>${sel?html`<select aria-label=${n} disabled=${busy} value=${v==null?"":String(v)} onChange=${e=>{const raw=e.currentTarget.value;change(f.key,raw===""?"":f.type==="boolean"?raw==="true":raw)}}><option value="">${L("Типово","Use default")}</option>${sel.map(o=>html`<option value=${String(o)}>${o===true?L("Увімкнено","On"):o===false?L("Вимкнено","Off"):pretty(o)}</option>`)}</select>`:html`<input type="number" aria-label=${n} disabled=${busy} min=${f.min} max=${f.max} step="1" placeholder=${L("Типово","Default")} value=${v??""} onInput=${e=>change(f.key,e.currentTarget.value)}/>`}</label>`})}
 ${bad&&html`<small role="alert">${L("Перевірте вибрані значення.","Check the selected values.")}</small>`}
 <div class="scoped-actions"><button class="btn sm" disabled=${busy||!Object.keys(values).length} onClick=${save}>${saved?L("Збережено","Saved"):L("Застосувати","Apply")}</button></div></div>`
}
function ChatRunSettings({chat,onSaved,guard}){
 const [data,failed]=useSettings(true),opts=chat.provider_opts?.cli_overrides||{};
 return html`<div class="task-memory-pop" data-conversation-options=""><div class="am-head">${L("Ця розмова","This conversation")}</div><small>${L("Зміни діють із наступного запиту.","Changes apply to the next request.")}</small>
 ${data?html`<${SpecificFields} data=${data} keys=${["persist_session","resume_session","stream_preview","permission_mode","max_turns"]} base=${opts} onApply=${async patch=>{if(await patchConversation(chat.id,patch,guard))await onSaved?.()}}/>`:failed?L("Налаштування недоступні.","Preferences unavailable."):L("Читаємо…","Loading…")}</div>`
}
export function ChatRunControl({chat,onSaved}){
 if(chat?.engine?.provider!=="workbuddy")return null;
 return html`<button type="button" class="btn sm ghost icon-only" aria-label=${L("Параметри цієї розмови","Settings for this conversation")} data-conversation-control="" onClick=${e=>{const guard=scopedMenuGuard(e.currentTarget);openPop(e,()=>html`<${ChatRunSettings} chat=${chat} onSaved=${onSaved} guard=${guard}/>`,{align:"right"})}}><${Icon} name="sliders-horizontal" size=${15}/></button>`
}
