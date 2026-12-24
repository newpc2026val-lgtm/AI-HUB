import { html, useState, useEffect, useRef, prefs, Icon, cx, api, copy } from "./lib.js";
import { getLang } from "./i18n.js";
const L=(uk,en)=>getLang()==="en"?en:uk;
import { duBrand, duScore, observeDuEntry } from "./dubias-appearance.js";

export function ModelHint({id}){
 const old=(prefs.get("model-checks:reports:1",{})||{})[id], lead=old?.candidates?.[0];
 if(!lead||old.source!=="Dubias"||old.origin!=="manual")return null;
 return html`<details class="fingerprint-chat-chip"><summary><${Icon} name="flask-conical" size=${13}/> ${lead.name}</summary>
  <p>${L("Раніше імпортований рейтинг. Не доказ назви моделі.","Previously imported ranking, not proof of identity.")}</p></details>`;
}

function Report({value}){
 const [expanded,setExpanded]=useState(false);
 const models=Array.isArray(value.models)?value.models:[];
 const locale=getLang()==="en"?"en":"uk";
 const calibrated=models.some(x=>duScore(x.probability,value.used,locale)!==null);
 const list=expanded?models:models.slice(0,5);
 return html`<section class="du-result" aria-label=${L("Результат порівняння","Comparison result")} role="status">
  <div class="du-result-head"><h3>${L("Найближчі моделі","Closest models")}</h3>
   <span>${L("Зараховано: ","Valid replies: ")}${value.used}</span></div>
  ${models.length?html`<ol>${list.map((x,i)=>{
   const brand=duBrand(x.id,x.label),score=duScore(x.probability,value.used,locale);
   const icon=brand?.icon?"/ui/assets/dubias-lobe/"+brand.icon+".svg":null;
   return html`<li key=${x.id+":"+i}><span class="du-rank" aria-hidden="true">${String(i+1).padStart(2,"0")}</span>
    <span class="du-brand" aria-hidden="true" title=${brand?.name||undefined}>${icon?(brand.mono?html`<span class="du-mask" style=${ {"--du-logo":"url("+icon+")"} }></span>`:html`<img src=${icon} alt="" loading="lazy" width="19" height="19"/>`):html`<${Icon} name="layers" size=${16}/>`}</span>
    <span class="du-name" dir="auto">${x.label||x.id}</span>
    ${score&&html`<span class="du-score"><strong class="du-prob">${score.text}</strong><i class="du-meter" aria-hidden="true" style=${ {"--du-width":score.width+"%"} }></i></span>`}
   </li>`;
  })}</ol>
  ${models.length>5&&html`<button type="button" class="btn ghost sm du-more" aria-expanded=${expanded} onClick=${()=>setExpanded(!expanded)}>${expanded?L("Згорнути рейтинг","Show fewer candidates"):L("Усі кандидати","Show all candidates")}</button>`}
  <p>${calibrated?L("Відсотки показують схожість лише серед моделей з еталонної бази.","Percentages compare only models in the reference set."):L("Для цього рейтингу відсотки недоступні.","Percentages aren’t available for this ranking.")}</p>`:html`
  <p>${value.decision==="not_model"?L("Числа не схожі на відповіді мовної моделі. Рейтинг не побудовано.","These numbers do not look like a language model’s replies. No ranking was produced."):L("Недостатньо придатних відповідей. Звірте їх із запитами.","Not enough valid replies. Check each answer against its prompt.")}</p>`}
  ${value.reference&&html`<p class="du-reference">${L("Оновлено еталони: ","Reference updated: ")}<time dateTime=${value.reference}>${value.reference.slice(0,10)}</time></p>`}
 </section>`;
}
function Sample({c,i,answer,busy,validation,onEdit}){
 const [open,setOpen]=useState(false);
 const panelId="du-prompt-"+i,fieldId="du-answer-"+i,countId="du-count-"+i;
 const entered=(answer.match(/[+-]?\d+/g)||[]).length;
 const accepted=validation?!!validation.accepted:null;
 const status=validation?(accepted?L("Зараховано","Accepted"):L("Не зараховано","Not accepted")):
  answer.trim()?L("Чернетка","Draft"):L("Очікує","Waiting");
 return html`<article class="du-sample">
  <div class="du-sample-head"><h3>${L("Запит ","Prompt ")}${i+1}</h3><span class=${cx("du-state",accepted===true&&"ok",accepted===false&&"bad")}>${status}</span></div>
  <p id=${panelId} class=${cx("du-preview",open&&"open")} dir="auto">${c.prompt}</p>
  <div class="du-sample-tools"><button type="button" class="btn sm ghost du-expand" aria-controls=${panelId} aria-expanded=${open} onClick=${()=>setOpen(!open)}>${open?L("Згорнути","Collapse"):L("Розгорнути","Expand")} <${Icon} name=${open?"chevron-up":"chevron-down"} size=${13}/></button>
   <button type="button" class="btn sm ghost du-copy" aria-label=${L("Копіювати повний запит ","Copy full prompt ")+(i+1)} onClick=${()=>copy(c.prompt)}><${Icon} name="copy" size=${13}/> ${L("Копіювати","Copy")}</button></div>
  <label for=${fieldId}>${L("Відповідь моделі","Model’s reply")}</label>
  <textarea id=${fieldId} rows="4" maxLength="12000" aria-describedby=${countId} placeholder=${L("Вставте повну відповідь…","Paste the full reply…")} spellcheck="false" disabled=${!!busy} value=${answer} onInput=${e=>onEdit(e.currentTarget.value)}></textarea>
  <small id=${countId} class="du-count">${L("Чисел: ","Numbers: ")}<b>${validation?validation.count:entered}</b> / ${c.expected_count}</small>
 </article>`;
}
export function BenchmarkCard({route,ready}){
 const [n,setN]=useState(3),[round,setRound]=useState(null),[answers,setAnswers]=useState([]),[busy,setBusy]=useState(""),
   [hint,setHint]=useState(""),[result,setResult]=useState(null),[bad,setBad]=useState(false);
 const run=useRef({live:true,seq:0,busy:false});
 useEffect(()=>{
   run.current.live=true;
   const disconnected=()=>{
     const op=run.current;op.seq++;op.busy=false;
     setBusy("");setResult(null);setHint(L("Недоступно без інтернету.","Unavailable offline."));setBad(true);
   };
   window.addEventListener("offline",disconnected);
   return ()=>{run.current.live=false;run.current.seq++;run.current.busy=false;window.removeEventListener("offline",disconnected);};
 },[]);
 const call=async (path,data,mode,apply)=>{
   const op=run.current;
   if(op.busy)return;
   const seq=++op.seq;op.busy=true;
   const current=()=>op.live&&op.seq===seq;
   setBusy(mode);setHint("");setBad(false);
   try {
     const r=await api("POST","/api/v5/dubias/"+path,data,{quiet:true,timeout:100000});
     if(!current())return;
     if(r?.error){
       const m={
         offline:L("Сервіс недоступний. Перевірте інтернет-з’єднання.","Could not reach the reference service. Check your internet connection."),
         reference:L("Формат еталонів змінився або завантаження пошкоджено. Результат не пораховано.","Reference data changed or failed validation. No result was calculated."),
         sdk:L("Не вдалося запустити перевірку в цій збірці Hub.","This build couldn’t start the comparison module."),
         expired:L("Цей набір запитів більше не активний. Почніть спочатку.","This round has expired. Start over to get new prompts."),
       };
       setBad(true);setHint(m[r.error]||L("Перевірте відповіді та повторіть спробу.","Check the replies and try again."));
     } else apply(r);
   } catch {
     if(current()){setBad(true);setHint(L("Перевірка не завершилася. Спробуйте ще раз.","The check didn’t finish. Try again."));}
   } finally {
     if(current()){op.busy=false;setBusy("");}
   }
 };
 const changeMode=(m)=>{
   if(n===m||busy)return;
   setN(m);setRound(null);setAnswers([]);setResult(null);setHint("");setBad(false);
 };
 const start=()=>{
   setRound(null);setAnswers([]);setResult(null);
   call("round",{count:n},"round",r=>{setRound(r);setAnswers(Array(n).fill(""));});
 };
 const verify=()=>{
   if(!round||answers.length!==n||answers.some(x=>!x.trim()))return;
   setResult(null);
   call("verify",{round:round.round,answers},"verify",r=>setResult(r));
 };
 const card=useRef(null);
 // Wait for the provider grid (or its terminal error) before treating the bottom card
 // as visible. A short skeleton otherwise makes an off-screen entrance run too early.
 useEffect(()=>{if(ready)return observeDuEntry(card.current)},[route,ready]);
 return html`<section id="dubias-native" ref=${card} class="du-native card" aria-labelledby="du-title" aria-busy=${!!busy} tabindex="-1">
  <div class="home-card-head du-header">
    <h2 id="du-title"><${Icon} name="flask-conical" size=${20}/> ${L("Тест схожості моделі","Model similarity test")}</h2>
    <p>${L("Надішліть запити одній моделі, потім вставте її відповіді в поля нижче.","Send the prompts to one model, then paste its replies below.")}</p>
  </div>
  <div class="du-toolbar"><fieldset class="du-modes" disabled=${!!busy} aria-labelledby="du-mode-label"><span class="du-mode-label" id="du-mode-label">${L("Кількість відповідей","Number of replies")}</span><div class="du-segment">
    ${[1,3].map(m=>html`<label key=${m} class=${cx("du-mode",m===n&&"chosen")}><input type="radio" name="du-count" value=${m} checked=${n===m} onChange=${()=>changeMode(m)}/>${m===1?L("Одна","One"):L("Три","Three")}</label>`)}
  </div></fieldset></div>
  ${round&&html`<div class="du-samples" data-count=${n}>${round.challenges.map((c,i)=>html`<${Sample} key=${round.round+":"+i} c=${c} i=${i} answer=${answers[i]||""} busy=${busy} validation=${result?.validation?.[i]} onEdit=${v=>{setAnswers(a=>a.map((s,j)=>i===j?v:s));setResult(null)}}/>`)}</div>`}
  <div class="du-actionrow">
   <button type="button" class=${round?"btn ghost sm du-new":"btn primary du-new"} disabled=${!!busy} onClick=${start}><${Icon} name=${round?"refresh-cw":"list"} size=${14}/> ${round?L("Нові запити","New prompts"):L("Підготувати запити","Get prompts")}</button>
   ${round&&html`<button type="button" class="btn primary du-verify" disabled=${!!busy||answers.length!==n||answers.some(x=>!x.trim())} onClick=${verify}>${L("Перевірити","Verify")} <${Icon} name="arrow-right" size=${15}/></button>`}
  </div>
  <p role=${bad?"alert":"status"} class=${cx("du-status",bad&&"bad")}>${busy?(busy==="round"?L("Готуємо запити…","Preparing prompts…"):L("Порівнюємо відповіді…","Comparing replies…")):hint}</p>
  ${result&&html`<${Report} key=${round.round+":"+result.reference} value=${result}/>`}
  <p class="du-disclaimer"><${Icon} name="info" size=${13}/> <span>${L("Потрібен інтернет для оновлення еталонів. Відповіді залишаються на ПК. Результат показує схожість, а не підтверджує назву моделі.","Internet is required to update references. Replies stay on your PC. Results indicate similarity, not model identity.")}</span></p>
 </section>`;
}
