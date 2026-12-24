// Temperature preferences only. No launch or privileged action.
import {html,useStore,useRef,useState,saveSetting,Icon,nav} from "./lib.js";
import {useLang} from "./i18n.js";
const text=(lang,ua,en)=>lang==="en"?en:ua;
function SettingRow({name,title,help,value,options,icon,T,getSaved}) {
 const lock=useRef(false);
 const [busy,setBusy]=useState(false), [failed,setFailed]=useState(false);
 async function choose(id) {
  if (lock.current || value===id) return;
  lock.current=true;
  setBusy(true);
  setFailed(false);
  try {
   // Only the refreshed settings snapshot chooses the pressed option.
   // A successful POST followed by a failed refresh is not confirmation.
   const saved=await saveSetting(name,id);
   if (!saved || getSaved()!==id) setFailed(true);
  } catch {
   setFailed(true);
  } finally {
   lock.current=false;
   setBusy(false);
  }
 }
 const note=name+"-result";
 return html`<div class="th-setting">
  <div class="th-setting-name"><span aria-hidden="true" class="th-mark"><${Icon} name=${icon} size=${17}/></span>
   <div><h2 id=${name+"-caption"}>${title}</h2><p>${help}</p>
    ${busy ? html`<p id=${note} role="status">${T("Збереження…","Saving…")}</p>` :
      failed ? html`<p id=${note} role="alert"><strong>${T("Не вдалося підтвердити збереження. Спробуйте ще раз.","Couldn't confirm this setting was saved. Try again.")}</strong></p>` : null}
   </div>
  </div>
  <div class="th-options" role="group" aria-labelledby=${name+"-caption"} aria-busy=${busy?"true":"false"}
    aria-describedby=${busy || failed ? note : undefined}>
   ${options.map(([id,label])=>html`<button type="button" key=${id} aria-pressed=${value===id}
     aria-disabled=${busy?"true":"false"} onClick=${()=>choose(id)}>${label}</button>`)}
  </div>
 </div>`;
}
export function ThermalSettings() {
 const lang=useLang(), T=(a,b)=>text(lang,a,b), store=useStore(), s=store.state?.settings||{};
 const entries=[
  ["thermal_unit",T("Одиниці температури","Temperature units"),T("Для датчиків, температурних меж і віджетів.","For sensor readings, temperature limits and widgets."),"C",[["C","°C"],["F","°F"]]],
  ["thermal_refresh",T("Інтервал оновлення","Refresh interval"),T("Як часто Hub опитує джерела показників.","How often Hub polls the available sensors."),"quick",[["quick",T("0,9 с","0.9 s")],["balanced",T("1,5 с","1.5 s")],["calm",T("2,5 с","2.5 s")]]],
  ["thermal_graph",T("Графік показників","Reading history"),T("Мініграфік у картках процесора й відеокарти.","Show a trend line in the CPU and GPU cards."),"show",[["show",T("Показувати","Show")],["hide",T("Сховати","Hide")]]]
 ];
 return html`<section class="page th-page" data-thermal-settings aria-labelledby="th-title"><div class="page-inner th-inner">
  <div class="th-breadcrumb"><button type="button" onClick=${()=>nav("/desktop/thermal")}>${T("Температури","Temperatures")}</button><span aria-hidden="true">/</span>${T("Налаштування","Settings")}</div>
  <h1 id="th-title">${T("Налаштування показників","Reading preferences")}</h1>
  <p class="th-intro">${T("Ці параметри спільні для панелей у Hub і на робочому столі.","These settings apply to panels in Hub and on your desktop.")}</p>
  <div class="th-sheet">${entries.map(([key,title,help,fallback,options],i)=>html`<${SettingRow}
   key=${key} name=${key} title=${title} help=${help} T=${T} icon=${["gauge","clock","activity","activity"][i]}
   value=${options.some(([v])=>s[key]===v)?s[key]:fallback} options=${options}
   getSaved=${()=>store.state?.settings?.[key]}/>`)}</div></div></section>`;
}
