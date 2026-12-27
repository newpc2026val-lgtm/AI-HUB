const notifyCatalog=()=>{window.dispatchEvent(new Event("hub-wb-auth-changed"));try{localStorage.setItem("hub:cli-descriptors-updated",String(Date.now()))}catch{}};
// Hub-scoped, explicit custom model descriptors for the official CLI. No API keys are accepted.
import {html,useState,useEffect,Icon,GET,POST,toast,confirmBox} from "./lib.js";
import {getLang} from "./i18n.js";
const L=(u,e)=>getLang()==="en"?e:u;
const protocols=["chat-completions","openai-responses","tencent-aihub"];
const empty=()=>({id:"",name:"",url:"",api:protocols[0],key_env:"",max_input:128000,max_output:4096,tools:false,images:false});
function validUrl(url,api){
 try{const u=new URL(url);return u.protocol==="https:"&&!u.username&&!u.password&&!u.search&&!u.hash&&
  (api==="openai-responses"||u.pathname.replace(/\/$/,"").endsWith("/chat/completions"))}catch{return false}
}
const envOk=s=>s===""||/^AI_SYNC_HUB_PROVIDER_[A-Z][A-Z0-9_]*_KEY$/.test(s);
const valid=m=>!!m&&m.id.trim().length>0&&m.name.trim().length>0&&protocols.includes(m.api)&&envOk(m.key_env.trim())&&validUrl(m.url.trim(),m.api)&&
  [m.max_input,m.max_output].every(v=>v!==""&&Number.isSafeInteger(Number(v))&&Number(v)>0);
function parse(payload){if(payload?.ok!==true||!Array.isArray(payload.providers))throw Error("invalid");
 return payload.providers.filter(m=>m&&typeof m.id==="string").map(m=>Object.fromEntries(Object.keys(empty()).map(k=>[k,m[k]??empty()[k]])))}
export function CustomCliModels({active=true,flat=false}){
 const [opened,toggle]=useState(false),[rows,setRows]=useState(null),[failed,fail]=useState(false),[busy,setBusy]=useState(false);
 const [form,edit]=useState(null),[original,setOriginal]=useState(null),[attempt,attempted]=useState(false);
 async function load(){fail(false);try{const list=parse(await GET("/api/wb/cli/providers",{quiet:true,timeout:9000}));setRows(list);return list}catch{fail(true);return null}}
 useEffect(()=>{if(flat&&active&&rows===null&&!failed&&!busy)load()},[flat,active]);
 function start(m){setOriginal(m?.id||null);edit(m?{...empty(),...m}:empty());attempted(false)}
 function set(k,v){edit(o=>({...o,[k]:v}))}
 async function save(){
  if(busy||!form)return;attempted(true);if(!valid(form))return;
  const m={...form,id:form.id.trim(),name:form.name.trim(),url:form.url.trim(),key_env:form.key_env.trim(),max_input:Number(form.max_input),max_output:Number(form.max_output)};
  if(original===null&&rows.some(item=>item.id===m.id)){toast(L("Такий ID вже існує. Відкрийте його для редагування.","That ID already exists. Edit its current entry instead."),"warn");return}
  setBusy(true);try{
    const r=await POST("/api/wb/cli/providers",{op:"save",model:m},{quiet:true,timeout:15000});if(!r?.ok)throw Error("not saved");
    const confirmed=await load();if(!confirmed?.some(e=>e.id===m.id&&e.name===m.name&&e.api===m.api))throw Error("not verified");
    notifyCatalog();edit(null);toast(L("Власну модель збережено.","Custom model saved."),"ok");
  }catch{toast(L("Запис не підтверджено. Перевірте ID, адресу та параметри.","The entry was not confirmed. Check its ID, URL and limits."),"warn")}
  finally{setBusy(false)}
 }
 async function remove(m){
  if(busy||!await confirmBox(L("Прибрати власну модель?","Remove this custom model?"),m.name+" · "+m.id,L("Прибрати","Remove"),true))return;
  setBusy(true);try{const r=await POST("/api/wb/cli/providers",{op:"remove",id:m.id,confirm:true},{quiet:true,timeout:15000});
   if(!r?.ok)throw Error("failed");const actual=await load();if(!actual||actual.some(n=>n.id===m.id))throw Error("not verified");
   notifyCatalog();if(original===m.id)edit(null);toast(L("Модель прибрано з цього профілю.","Model removed from this profile."),"ok")
  }catch{toast(L("Видалення не підтверджено.","Removal was not confirmed."),"warn")}finally{setBusy(false)}
 }
 const field=(k,title,type="text",hint="")=>html`<label class="custom-cli-input"><span>${title}</span><input type=${type} value=${form[k]} autocomplete="off" spellcheck="false" disabled=${busy||(k==="id"&&!!original)} maxlength=${k==="url"?2000:160}
  min=${type==="number"?1:undefined} aria-label=${title} required=${!["key_env"].includes(k)} placeholder=${hint} data-field=${k} onInput=${e=>set(k,e.currentTarget.value)}/></label>`;
 return html`<div class="custom-cli-wrap">${!flat&&html`<button type="button" class="cli-open-models" aria-expanded=${opened} onClick=${()=>{toggle(!opened);if(!opened&&rows===null&&!busy)load()}}>
  <${Icon} name="boxes" size=${15}/><span>${L("Власні моделі","Custom models")}</span><${Icon} name="chevron-down" size=${13}/></button>`}
  ${(flat?active:opened)&&html`<div class="card set-card custom-cli-body">${failed?html`<div class="set-row"><div class="grow set-hint">${L("Налаштування провайдерів недоступні.","Provider settings unavailable.")}</div><button class="btn sm" onClick=${load}>${L("Повторити","Retry")}</button></div>`:rows===null?html`<div class="set-row set-hint" role="status">${L("Читаємо локальні моделі…","Reading local models…")}</div>`:html`
   ${rows.map(m=>html`<div class="set-row" key=${m.id}><div class="grow"><div class="set-title">${m.name}</div><div class="set-hint">${m.id} · ${m.api}</div></div><button class="btn sm" disabled=${busy} onClick=${()=>start(m)}>${L("Редагувати","Edit")}</button><button class="icon-btn" aria-label=${L("Прибрати ","Remove ")+m.name} onClick=${()=>remove(m)} disabled=${busy}><${Icon} name="trash-2" size=${14}/></button></div>`)}
   ${!form&&html`<div class="set-row"><div class="grow set-hint">${L("Лише профіль цього Hub. Глобальні налаштування CodeBuddy не змінюються.","Only this Hub profile; global CodeBuddy settings are unchanged.")}</div><button type="button" class="btn sm" data-add-custom-cli="" onClick=${()=>start(null)}><${Icon} name="plus" size=${13}/>${L("Додати модель","Add model")}</button></div>`}
   ${form&&html`<div class="custom-cli-form">
    ${field("name",L("Назва","Display name"))}${field("id",L("ID моделі","Model ID"))}
    <label class="custom-cli-input"><span>${L("Протокол","Protocol")}</span><select value=${form.api} data-field="api" disabled=${busy} onChange=${e=>set("api",e.currentTarget.value)}>${protocols.map(s=>html`<option value=${s}>${s}</option>`)}</select></label>
    ${field("url",L("Адреса HTTPS","HTTPS endpoint"),"url",form.api==="openai-responses"?"https://api.example.org/v1":"https://api.example.org/v1/chat/completions")}
    ${field("key_env",L("Змінна середовища для ключа (необов’язково)","Key environment variable (optional)"),"text","AI_SYNC_HUB_PROVIDER_EXAMPLE_KEY")}
    <small class="set-hint">${L("Вкажіть лише ім’я змінної середовища, не сам ключ.","Use the environment variable name, never the key itself.")}</small>
    <div class="cli-limits">${field("max_input",L("Макс. вхідних токенів","Max input tokens"),"number")}${field("max_output",L("Макс. вихідних токенів","Max output tokens"),"number")}</div>
    <div class="cli-limits">${["tools","images"].map(k=>html`<label><input type="checkbox" checked=${form[k]} disabled=${busy} onChange=${e=>set(k,e.currentTarget.checked)}/>${k==="tools"?L("Інструменти","Tool use"):L("Зображення","Image input")}</label>`)}</div>
    ${attempt&&!valid(form)&&html`<p class="set-hint" role="alert">${L("Перевірте ID й назву, HTTPS-адресу без секретів, ліміти та ім’я змінної.","Check the ID, name, HTTPS URL without credentials, token limits and variable name.")}</p>`}
    <div class="cli-pref-save"><button type="button" class="btn sm" disabled=${busy} onClick=${()=>edit(null)}>${L("Скасувати","Cancel")}</button><button type="button" class="btn sm accent" data-save-custom-cli="" disabled=${busy} onClick=${save}>${L("Зберегти модель","Save model")}</button></div>
   </div>`}`}</div>`}</div>`
}
