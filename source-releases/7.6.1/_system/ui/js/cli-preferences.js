import {CliRuns} from "./cli-runs.js";
// Only the installed CLI's supported, typed allowlist is rendered. No generic shell, secrets or raw config editor.
import {html,useState,useEffect,GET,POST,Icon,Switch,toast,confirmBox} from "./lib.js";
import {getLang} from "./i18n.js";
const label=(x,stem,fallback="")=>{const en=getLang()==="en";
 if(typeof x?.[stem]==="object")return String(x[stem][en?"en":"uk"]||x[stem][en?"uk":"en"]||fallback);
 return String(x?.[stem+(en?"_en":"_uk")]||x?.[stem]||fallback)};
const equal=(a,b)=>Array.isArray(a)&&Array.isArray(b)?a.length===b.length&&a.every((v,i)=>v===b[i]):a===b;
const L=(uk,en)=>getLang()==="en"?en:uk;
const types={boolean:"bool",bool:"bool",toggle:"bool",enum:"select",select:"select",multiselect:"multi",choice:"select",int:"integer",integer:"integer",number:"number",text:"text",string:"text"};
const validKey=k=>typeof k==="string"&&/^[a-zA-Z][a-zA-Z0-9_.:-]{0,95}$/.test(k)&&!["__proto__","constructor","prototype"].includes(k);
const option=(o)=> typeof o==="object"&&o!==null?{value:o.value??o.id,label:label(o,"label",o.value??o.id)}:{value:o,label:String(o)};
function build(payload){
 if(payload?.schema!==1||!Array.isArray(payload.groups))throw Error("schema");
 const used=new Set(),groups=[];
 for(const raw of payload.groups.slice(0,40)){
   if(!Array.isArray(raw?.fields))continue;
   const fields=[];
   for(const item of raw.fields.slice(0,100)){
    if(!validKey(item?.key)||used.has(item.key)||item.sensitive===true||/password|credential|api[_-]?key|secret|access[_-]?token|refresh[_-]?token|bearer/i.test(item.key))continue;
    const kind=types[item.type];if(!kind)continue;
    const f={...item,kind};if(kind==="select"||kind==="multi"){f.choices=(item.options||[]).map(option).filter(o=>["boolean","string","number"].includes(typeof o.value));if(!f.choices.length)continue}
    used.add(f.key);fields.push(f);
   }if(fields.length)groups.push({...raw,fields})
 }return {...payload,groups,values:payload.values&&typeof payload.values==="object"?payload.values:{}}
}
const NAMES={auto:["Автоматично","Automatic"],default:["Стандартно","Default"],minimal:["Мінімальна","Minimal"],low:["Низька","Low"],medium:["Середня","Medium"],high:["Висока","High"],xhigh:["Дуже висока","Extra high"],max:["Максимум","Maximum"],on:["Увімкнено","On"],off:["Вимкнено","Off"],concise:["Стисло","Concise"],plan:["Планування","Plan"]};
const displayNames={agent_name:["Профіль агента","Agent profile"],structured_schema:["Формат відповіді","Response format"],brief:["Повідомлення про перебіг","Progress messages"],language:["Мова відповідей","Response language"],output_style:["Стиль відповіді","Response style"],persist_session:["Зберігати історію розмов","Save conversation history"],tool_mode:["Профіль інструментів","Tool profile"],retention_days:["Зберігати журнали (днів)","Keep logs (days)"],approve_native_search:["Вебпошук без повторного запиту","Web search without another prompt"]};
const fieldLabel=f=>displayNames[f.key]?L(...displayNames[f.key]):label(f,"label",f.key);
const displayHints={output_style:["Інші встановлені стилі можна вибрати в консолі.","Choose other installed styles in the console."],retention_days:["Лише службові журнали. Особисті чати не видаляються.","Applies only to service logs. Your chats are not deleted."]};
const shown=v=>NAMES[v]?L(...NAMES[v]):String(v);
function ContextOverrides({value,write,busy}){
 const read=()=>{try{return Object.entries(JSON.parse(value||"{}"))}catch{return []}};
 const [id,setId]=useState(""),[size,setSize]=useState("");
 const add=()=>{const key=id.trim(),val=size.trim();if(!key||!val||!Object.hasOwn(Object.fromEntries(read()),key)&&read().length>=24)return;
  if(!/^[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,150}$/.test(key)||!/^([1-9][0-9]{0,8}[km]?|default|max|auto)$/.test(val)){toast(L("Перевірте ID та розмір вікна.","Check the model ID and window size."),"warn");return}
  const rows=new Map(read());rows.set(key,val);write(JSON.stringify(Object.fromEntries(rows)));setId("");setSize("")};
 return html`<div class="ctx-pairs">${read().map(([k,v])=>html`<div class="ctx-pair"><code>${k}</code><span>${v}</span><button type="button" aria-label=${L("Прибрати ","Remove ")+k} onClick=${()=>{const all=new Map(read());all.delete(k);write(all.size?JSON.stringify(Object.fromEntries(all)):"")}}>×</button></div>`)}
 <div class="ctx-pair"><input aria-label=${L("ID моделі","Model ID")} placeholder=${L("ID моделі","Model ID")} value=${id} disabled=${busy} onInput=${e=>setId(e.currentTarget.value)}/><input aria-label=${L("Вікно","Window")} placeholder="400k" value=${size} disabled=${busy} onInput=${e=>setSize(e.currentTarget.value)}/><button type="button" aria-label=${L("Додати","Add")} disabled=${busy||!id||!size} onClick=${add}>+</button></div></div>`
}
function StructuredResponse({value,write,busy}){
 const presets={"":L("Звичайний текст","Plain text"),'{"type":"object","properties":{"summary":{"type":"string"}},"required":["summary"]}':L("Об’єкт із підсумком","Summary object"),'{"type":"array","items":{"type":"string"}}':L("Список рядків","List of text")};
 const [expert,setExpert]=useState(!!value&&!Object.hasOwn(presets,value));
 return html`<div class="schema-guide"><select class="cli-pref-control" aria-label=${L("Формат відповіді","Response format")} disabled=${busy} value=${expert?"custom":value||""} onChange=${e=>{const v=e.currentTarget.value;setExpert(v==="custom");if(v!=="custom")write(v)}}>
 ${Object.entries(presets).map(([v,n])=>html`<option value=${v}>${n}</option>`)}<option value="custom">${L("Власна схема…","Custom schema…")}</option></select>
 ${expert&&html`<textarea aria-label="JSON Schema" placeholder='{"type":"object"}' value=${value||""} disabled=${busy} maxlength="2400" onInput=${e=>write(e.currentTarget.value)}></textarea>`}</div>`
}
function TokenWindow({f,value,write,busy}){
 const opts=f.key==="compact_window"?["auto","100k","200k","400k","1m"]:["auto","default","max","200k","400k","1m"];
 const [custom,setCustom]=useState(!opts.includes(value));
 return html`<div class="token-window"><select aria-label=${fieldLabel(f)} class="cli-pref-control" disabled=${busy} value=${custom?"other":value} onChange=${e=>{const v=e.currentTarget.value;setCustom(v==="other");if(v!=="other")write(v)}}>
 ${opts.map(v=>html`<option value=${v}>${shown(v)}</option>`)}<option value="other">${L("Власне…","Custom…")}</option></select>
 ${custom&&html`<input class="cli-pref-control" aria-label=${L("Власний розмір","Custom size")} value=${value} placeholder="400k" onInput=${e=>write(e.currentTarget.value)}/>`}</div>`
}
export function CliPreferences({active=false,cliAvailable=false,initial=null,groupId=null,query="",onSaved=null}){
 const [data,setData]=useState(()=>initial?build(initial):null),[error,setError]=useState(false),[busy,setBusy]=useState(false),[patch,setPatch]=useState({}),[again,retry]=useState(0);
 useEffect(()=>{if(!active||data)return;let live=true;setError(false);
  GET("/api/wb/cli/preferences",{quiet:true,timeout:10000}).then(build).then(v=>{if(live)setData(v)}).catch(()=>{if(live)setError(true)});
  return()=>{live=false};
 },[active,again,!!data]);
 const [topic,setTopic]=useState("main"),[reference,setReference]=useState(""),[refBusy,readBusy]=useState(false);
 useEffect(()=>{if(initial?.schema===1)setData(build(initial))},[initial]);
 async function readRef(){
  if(refBusy||!cliAvailable||!(data?.reference_topics||[]).includes(topic))return;readBusy(true);setReference("");
  try{const r=await POST("/api/wb/cli/reference",{topic},{quiet:true,timeout:21000});if(!r?.ok||typeof r.reference!=="string")throw Error("no reference");setReference(r.reference.slice(0,36000))}
  catch{toast(L("Не вдалося прочитати довідку CLI.","Could not read the installed CLI reference."),"warn")}finally{readBusy(false)}
 }
 const current=f=>Object.hasOwn(patch,f.key)?patch[f.key]:(data?.values?.[f.key]??f.default);
 const write=(f,v)=>setPatch(old=>{const next={...old},base=data?.values?.[f.key]??f.default;
  if(equal(v,base))delete next[f.key];else next[f.key]=v;return next});
 const valueOk=(f,v)=>{if(f.kind==="integer"||f.kind==="number"){if(v===""||!Number.isFinite(Number(v)))return false;
  const n=Number(v);return (f.kind!=="integer"||Number.isInteger(n))&&(f.min==null||n>=f.min)&&(f.max==null||n<=f.max)}
  if(f.kind==="multi")return Array.isArray(v)&&v.every(z=>f.choices.some(c=>c.value===z));
  if(f.kind==="select")return f.choices.some(o=>o.value===v);if(f.kind==="bool")return typeof v==="boolean";
  return typeof v==="string"&&v.length<=Math.min(Number(f.max_length??f.maxLength)||1024,4096)};
 const changed=Object.keys(patch),fields=data?.groups.flatMap(g=>g.fields)||[];
 const bad=fields.some(f=>Object.hasOwn(patch,f.key)&&!valueOk(f,current(f)));
 async function commit(){
  if(!changed.length||bad||busy)return;setBusy(true);
  const values=Object.fromEntries(changed.map(k=>{const f=fields.find(x=>x.key===k);return[k,["integer","number"].includes(f.kind)?Number(patch[k]):patch[k]]}));
  try{
   const r=await POST("/api/wb/cli/preferences",{values},{quiet:true,timeout:20000});if(r?.ok!==true)throw Error("not-saved");
   const v=await GET("/api/wb/cli/preferences",{quiet:true,timeout:10000});const fresh=build(v);setData(fresh);onSaved?.(v);
   if(changed.some(k=>!equal(fresh.values[k]??fields.find(f=>f.key===k)?.default,values[k])))throw Error("not-verified");
   setPatch({});toast(L("Налаштування CLI збережено.","CLI settings saved."),"ok");
  }catch{toast(L("CLI не підтвердив ці зміни. Перевірте вибрані значення.","The CLI did not confirm these changes. Check the selected values."),"warn")}finally{setBusy(false)}
 }
 async function openConsole(native=false){
  if(!cliAvailable||busy)return;if(native&&!await confirmBox(L("Відкрити офіційну консоль CLI?","Open the official CLI console?"),L("Hub не надсилатиме команд або завдання.","Hub will not enter a command or start a task."),L("Відкрити","Open")))return;setBusy(true);
  try{const result=await POST(native?"/api/wb/cli/native-console":"/api/wb/cli/open",native?{confirm:true}:{}, {quiet:true,timeout:15000});if(result?.ok!==true)throw Error("not-opened");toast(L("Відкрито офіційний CLI.","Official CLI opened."),"ok")}
  catch{toast(L("Офіційний CLI не вдалося відкрити.","Could not open the official CLI."),"warn")}finally{setBusy(false)}
 }
 const fieldRow=f=>{const value=current(f),title=fieldLabel(f),help=displayHints[f.key]?L(...displayHints[f.key]):f.key==="model_contexts"?L("Окремий розмір контексту для вибраних моделей.","Override the context size for specific models."):f.key==="context_window"?L("Залежить від можливостей вибраної моделі.","Subject to the selected model’s limits."):label(f,"help",label(f,"description",""));
  return html`<div key=${f.key} class="set-row cli-pref-row" data-cli-field=${f.key}>
   <div class="grow"><div class="set-title">${title}</div>${help&&html`<div class="set-hint">${help}</div>`}</div>
   ${f.kind==="bool"?html`<${Switch} label=${title} on=${value===true} onChange=${v=>!busy&&write(f,v)}/>`
   :f.kind==="multi"?html`<details class="cli-multi"><summary>${L("Вибрано","Selected")}: ${Array.isArray(value)?value.length:0}</summary><div>${f.choices.map(o=>html`<label><input type="checkbox" checked=${(value||[]).includes(o.value)} disabled=${busy} onChange=${e=>{const next=new Set(Array.isArray(value)?value:[]);if(e.currentTarget.checked)next.add(o.value);else next.delete(o.value);write(f,f.choices.map(it=>it.value).filter(v=>next.has(v)))}}/>${o.label}</label>`)}</div></details>`
   :f.kind==="select"?html`<select class="cli-pref-control" aria-label=${title} disabled=${busy} onChange=${e=>write(f,f.choices[Number(e.currentTarget.value)].value)} value=${String(f.choices.findIndex(o=>o.value===value))}>
     ${f.choices.map((o,i)=>html`<option key=${String(o.value)} value=${String(i)}>${typeof o.value==="string"?shown(o.label):o.label}</option>`)}</select>`
   :f.key==="structured_schema"?html`<${StructuredResponse} value=${value} write=${v=>write(f,v)} busy=${busy}/>`
   :f.key==="model_contexts"?html`<${ContextOverrides} value=${value} write=${v=>write(f,v)} busy=${busy}/>`
   :["compact_window","context_window"].includes(f.key)?html`<${TokenWindow} f=${f} value=${value} write=${v=>write(f,v)} busy=${busy}/>`
   :html`<input class="cli-pref-control" aria-label=${title} aria-invalid=${!valueOk(f,value)} disabled=${busy} type=${f.kind==="text"?"text":"number"} value=${value??""}
     min=${f.min} max=${f.max} step=${f.kind==="integer"?1:undefined} maxlength=${f.kind==="text"?Math.min(Number(f.max_length??f.maxLength)||1024,4096):undefined} autocomplete="off" onInput=${e=>write(f,e.currentTarget.value)}/>`}
   </div>`};
 if(!active&&!data)return null;
 if(error&&!data)return html`<div class="cli-pref-note"><span>${L("Налаштування цієї версії CLI не вдалося прочитати.","Settings for this CLI version could not be read.")}</span><button type="button" class="btn sm" onClick=${()=>retry(v=>v+1)}>${L("Повторити","Retry")}</button></div>`;
 if(!data)return html`<p class="set-hint" role="status">${L("Читаємо підтримувані параметри…","Reading supported settings…")}</p>`;
 if(!data.groups.length)return html`<p class="set-hint">${L("CLI не надав доступних параметрів для цієї версії.","This CLI version has not provided editable settings.")}</p>`;
 const selected=data.groups.filter(g=>!groupId||g.id===groupId);
 const q=(query||"").trim().toLocaleLowerCase();
 const visibleFields=g=>{const matches=s=>String(s||"").toLocaleLowerCase().includes(q);if(!q||[g.label_uk,g.label_en].some(matches))return g.fields;return g.fields.filter(f=>[f.key,f.label_uk,f.label_en,f.description_uk,f.description_en].some(matches))};
 const advanced=new Set(["structured_schema","model_contexts","fallback_model","image_generate_model","image_edit_model"]);
 return html`<div class="cli-pref-groups">${selected.map(g=>html`<div key=${g.id} data-cli-group=${g.id}><div class="card set-card">${visibleFields(g).filter(f=>!advanced.has(f.key)).map(fieldRow)}</div>
  ${visibleFields(g).some(f=>advanced.has(f.key))&&html`<details class="cli-advanced" open=${!!q}><summary><${Icon} name="chevron-down" size=${13}/>${L("Додатково","Advanced")}</summary><div class="card set-card">${visibleFields(g).filter(f=>advanced.has(f.key)).map(fieldRow)}</div></details>`}</div>`)}
  ${groupId==="session"&&html`<${CliRuns} active=${active}/>`}
  ${groupId==="official"&&html`<div class="card set-card" data-cli-interactive="">
    <div class="set-row"><div class="grow"><div class="set-title">${L("Окреме вікно","Separate window")}</div><div class="set-hint">${cliAvailable?L("Ці команди виконуються в офіційному CLI. Hub сам їх не запускає.","These commands run in the official CLI. Hub never starts them automatically."):L("Спочатку встановіть офіційний CLI.","Install the official CLI first.")}</div></div>
      <button type="button" class="btn sm" disabled=${!cliAvailable||busy} onClick=${()=>openConsole(true)}>${L("Відкрити офіційний CLI","Open official CLI")}</button></div>
      ${(data.capabilities||[]).filter(item=>item?.mode==="official_cli"&&Array.isArray(item.commands)).map(item=>html`<div class="set-row" key=${item.id}><div class="grow"><div class="set-title">${label(item,"label",item.id)}</div><div class="set-hint cli-commands">${item.commands.slice(0,35).filter(c=>typeof c==="string").map(c=>html`<code>${c}</code>`)}</div></div></div>`)}
    </div>`}
  ${groupId==="official"&&Array.isArray(data.reference_topics)&&data.reference_topics.length>0&&html`<details class="cli-pref-group"><summary><${Icon} name="book-open" size=${13}/>${L("Довідка CLI","CLI reference")}</summary>
   <div class="card set-card"><div class="set-row"><div class="grow"><strong class="set-title">${L("Довідка","Reference")}</strong><div class="set-hint">${L("Вихід локального --help або --version; без запуску завдання.","Local --help or --version output, not an agent task.")}</div></div>
    <select class="cli-pref-control" aria-label=${L("Тема довідки","Reference topic")} value=${topic} onChange=${e=>{setTopic(e.currentTarget.value);setReference("")}}>${data.reference_topics.map(x=>html`<option value=${x}>${x}</option>`)}</select>
    <button class="btn sm" type="button" onClick=${readRef} disabled=${!cliAvailable||refBusy}>${L("Прочитати","Read")}</button></div>
    ${reference&&html`<pre class="cli-native-ref">${reference}</pre>`}</div></details>`}
  ${changed.length>0&&html`<div class="cli-pref-save" role="group" aria-label=${L("Зміни налаштувань","Settings changes")}><button class="btn sm" type="button" disabled=${busy} onClick=${()=>setPatch({})}>${L("Скасувати зміни","Discard changes")}</button>
   <button class="btn sm accent" type="button" disabled=${busy||bad} onClick=${commit}>${busy?L("Зберігаємо…","Saving…"):L("Застосувати","Apply")}</button></div>`}</div>`
}
