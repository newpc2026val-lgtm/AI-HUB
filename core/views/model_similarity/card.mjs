// Standalone host adapter for the existing Hub comparison card.
// No raw HTML, account state, persistence, fetch(), or direct command access.
import {duBrand, duScore, observeDuEntry} from "./appearance.mjs";

export function mountSimilarity(container, host) {
  if (!container || !host || typeof host.request !== "function" || typeof host.copy !== "function")
    throw new TypeError("A scoped module host is required");
  let lang = host.language === "en" ? "en" : "uk";
  const L = (uk,en) => lang === "en" ? en : uk;
  const node = (tag, cls, ...children) => {
    const e = document.createElement(tag);
    if (cls) e.className=cls;
    for (const c of children) if (c !== null && c !== undefined) e.append(c);
    return e;
  };
  const icon = (name,size=16) => typeof host.icon === "function" ? host.icon(name,size) : null;
  const button=(cls,label,action,glyph,size=14)=> {
    const b=node("button",cls,icon(glyph,size),label);
    b.type="button"; b.addEventListener("click",action); return b;
  };
  const setText=(el,label,glyph,size=14)=>el.replaceChildren(icon(glyph,size)||document.createTextNode(""),label);
  let n=3, round=null, answers=[], result=null, busy="", stale=false, generation=0, dead=false, controller=null, stopEntry=null;
  let statusText="", bad=false, expanded=false;
  const fields=[];
  const card=node("section","du-native card");
  card.id="model-similarity"; card.tabIndex=-1;
  card.setAttribute("aria-labelledby","du-title");
  const header=node("div","home-card-head du-header"),
    title=node("h2","",icon("flask-conical",20),L("Тест схожості моделі","Model similarity test")),
    summary=node("p","",L("Надішліть запити одній моделі, а потім вставте її відповіді нижче.","Send the prompts to one model, then paste its replies below."));
  title.id="du-title"; header.append(title,summary);
  const toolbar=node("div","du-toolbar"), chooser=node("fieldset","du-modes"),
      modeLabel=node("span","du-mode-label",L("Кількість відповідей","Number of replies")), modes=node("div","du-segment");
  modeLabel.id="du-mode-label"; chooser.setAttribute("aria-labelledby",modeLabel.id);
  const radios=[1,3].map(m=>{
    const input=node("input",""); input.type="radio"; input.name="model-similarity-count"; input.value=String(m); input.checked=m===n;
    const labelText=document.createTextNode(m===1?L("Одна","One"):L("Три","Three"));
    const label=node("label","du-mode"+(m===n?" chosen":""),input,labelText);
    input.addEventListener("change",()=>{if(!busy&&n!==m){n=m;clearRound();sync();}});
    modes.append(label); return {input,label,labelText,m};
  });
  chooser.append(modeLabel,modes); toolbar.append(chooser);
  const samples=node("div","du-samples"), actions=node("div","du-actionrow"),
    get=button("btn primary du-new",L("Підготувати запити","Get prompts"),()=>invoke("round",{count:n}),"list"),
    verify=button("btn primary du-verify",L("Перевірити","Verify"),()=>{if(canVerify())invoke("verify",{round:round.round,answers:[...answers]});},"arrow-right"),
    status=node("p","du-status"), report=node("div","du-report"), disclaimer=node("p","du-disclaimer",
      icon("info",13),node("span","",L("Інтернет потрібен для оновлення еталонів. Відповіді залишаються на вашому ПК. Результат показує схожість, а не підтверджує назву моделі.","Internet is required to update references. Replies stay on your PC. Results indicate similarity, not model identity.")));
  actions.append(get,verify); status.setAttribute("role","status");
  card.append(header,toolbar,samples,actions,status,report,disclaimer);
  container.append(card);

  function setStatus(text="",isBad=false) {statusText=text;bad=isBad;status.textContent=text;status.classList.toggle("bad",bad);status.setAttribute("role",bad?"alert":"status");}
  function canVerify(){return !!round&&!busy&&!stale&&answers.length===n&&answers.every(v=>typeof v==="string"&&v.trim());}
  function updateField(f,i) {
    const val=result?.validation?.[i], has=answers[i]?.trim();
    f.pill.className="du-state"+(val?.accepted===true?" ok":val?.accepted===false?" bad":"");
    f.pill.textContent=val?(val.accepted?L("Зараховано","Accepted"):L("Не зараховано","Not accepted")):has?L("Чернетка","Draft"):L("Очікує","Waiting");
    f.counter.textContent=String(val?.count??(f.area.value.match(/[+-]?\d+/g)||[]).length);
    f.area.disabled=!!busy;
  }
  function clearResult(){result=null;expanded=false;report.replaceChildren();fields.forEach(updateField);}
  function clearRound(){round=null;answers=[];stale=false;fields.length=0;samples.replaceChildren();clearResult();setStatus();}
  function sync(){
    card.setAttribute("aria-busy",String(!!busy));chooser.disabled=!!busy;
    for(const {input,label,m} of radios){input.checked=m===n;label.classList.toggle("chosen",m===n);}
    get.disabled=!!busy;get.className=round?"btn ghost sm du-new":"btn primary du-new";
    setText(get,round?L("Нові запити","New prompts"):L("Підготувати запити","Get prompts"),round?"refresh-cw":"list");
    verify.hidden=!round;verify.disabled=!canVerify();
    samples.hidden=!round;samples.dataset.count=String(n);
    fields.forEach(updateField);
  }
  function buildSamples(){
    samples.replaceChildren();fields.length=0;
    if(!round)return;
    round.challenges.forEach((c,i)=>{
      const pId="du-prompt-"+i, aId="du-answer-"+i, cntId="du-count-"+i;
      const pill=node("span","du-state");
      const head=node("div","du-sample-head",node("h3","",L("Запит ","Prompt ")+(i+1)),pill);
      const preview=node("p","du-preview",c.prompt);preview.id=pId;preview.dir="auto";
      let open=false;
      const expand=button("btn sm ghost du-expand",L("Розгорнути","Expand"),()=>{
        open=!open;preview.classList.toggle("open",open);expand.setAttribute("aria-expanded",String(open));
        setText(expand,open?L("Згорнути","Collapse"):L("Розгорнути","Expand"),open?"chevron-up":"chevron-down",13);
      },"chevron-down",13);
      expand.setAttribute("aria-controls",pId);expand.setAttribute("aria-expanded","false");
      const copy=button("btn sm ghost du-copy",L("Копія","Copy"),async()=>{
        try{await host.copy(c.prompt);}catch{if(!dead)setStatus(L("Не вдалося скопіювати.","Copy failed."),true);}
      },"copy",13);
      copy.setAttribute("aria-label",L("Копіювати повний запит ","Copy full prompt ")+(i+1));
      const tools=node("div","du-sample-tools",expand,copy);
      const label=node("label","",L("Відповідь моделі","Model's reply"));label.htmlFor=aId;
      const area=node("textarea","");area.id=aId;area.rows=4;area.maxLength=12000;area.spellcheck=false;
      area.placeholder=L("Вставте повну відповідь:","Paste the full reply:");
      area.setAttribute("aria-describedby",cntId);area.value=answers[i]||"";
      const counter=node("b","", "0"), count=node("small","du-count",L("Чисел: ","Numbers: "),counter," / "+c.expected_count);count.id=cntId;
      area.addEventListener("input",()=>{
        answers[i]=area.value;clearResult();sync();
      });
      fields.push({pill,area,counter});
      samples.append(node("article","du-sample",head,preview,tools,label,area,count));
    });
  }
  function renderReport(){
    report.replaceChildren();if(!result)return;
    const r=result, models=Array.isArray(r.models)?r.models:[];
    const section=node("section","du-result");section.setAttribute("role","status");
    section.setAttribute("aria-label",L("Результат порівняння","Comparison result"));
    section.append(node("div","du-result-head",node("h3","",L("Найближчі моделі","Closest models")),node("span","",L("Зараховано: ","Valid replies: ")+r.used)));
    const list=node("ol","");
    (expanded?models:models.slice(0,5)).forEach((m,i)=>{
      const brand=duBrand(m.id,m.label),score=duScore(m.probability,r.used,lang),
        rank=node("span","du-rank",String(i+1).padStart(2,"0")), box=node("span","du-brand"),
        name=node("span","du-name",typeof m.label==="string"&&m.label?m.label:m.id);
      rank.setAttribute("aria-hidden","true");box.setAttribute("aria-hidden","true");name.dir="auto";
      if(brand?.icon) {
        // duBrand returns only the fixed, packaged icon allowlist, never a path from the response.
        const src=new URL("./assets/"+brand.icon+".svg",import.meta.url).href;
        box.title=brand.name;
        if(brand.mono) {const mask=node("span","du-mask");mask.style.setProperty("--du-logo","url("+JSON.stringify(src)+")");box.append(mask);}
        else {const img=node("img","");img.src=src;img.alt="";img.width=19;img.height=19;box.append(img);}
      }else {const glyph=icon("layers",16);if(glyph)box.append(glyph);}
      const item=node("li","",rank,box,name);
      if(score!==null){const meter=node("i","du-meter");meter.setAttribute("aria-hidden","true");meter.style.setProperty("--du-width",score.width+"%");
        item.append(node("span","du-score",node("strong","du-prob",score.text),meter));}
      list.append(item);
    });
    if(models.length){
      section.append(list);
      if(models.length>5){const more=button("btn ghost sm du-more",expanded?L("Менше кандидатів","Show fewer candidates"):L("Усі кандидати","Show all candidates"),()=>{
        expanded=!expanded;renderReport();report.querySelector(".du-more")?.focus();
      });more.setAttribute("aria-expanded",String(expanded));section.append(more);}
      section.append(node("p","",models.some(m=>duScore(m.probability,r.used,lang)!==null)?
        L("Відсотки порівнюють лише моделі серед еталонів.","Percentages compare only models in the reference set."):
        L("Для цього рейтингу відсотки недоступні.","Percentages aren't available for this ranking.")));
    }else section.append(node("p","",r.decision==="not_model"?L("Ці числа не схожі на відповіді мовної моделі. Рейтинг не побудовано.","These numbers do not look like a language model's replies. No ranking was produced."):L("Недостатньо придатних відповідей. Зіставте їх із запитами.","Not enough valid replies. Check each answer against its prompt.")));
    if(typeof r.reference==="string"){const date=node("time","",r.reference.slice(0,10));date.dateTime=r.reference;section.append(node("p","du-reference",L("Оновлено еталони: ","Reference updated: "),date));}
    report.append(section);
  }
  function errorText(error){
    return {
      offline:L("Сервіс недоступний. Перевірте інтернет-з’єднання.","Could not reach the reference service. Check your internet connection."),
      reference:L("Формат еталонів змінився або їх перевірку не пройдено. Результат не обчислено.","Reference data changed or failed validation. No result was calculated."),
      sdk:L("Не вдалося запустити модуль перевірки.","This build couldn't start the comparison module."),
      expired:L("Цей раунд більше не активний. Підготуйте нові запити.","This round has expired. Start over to get new prompts."),
    }[error]||L("Перевірте відповіді та спробуйте знову.","Check the replies and try again.");
  }
  async function invoke(op,payload){
    if(dead||busy)return;
    if(op==="verify"&&!canVerify())return;
    if(op==="round")clearRound();else clearResult();
    busy=op;let seq=++generation;controller=new AbortController();
    sync();setStatus(op==="round"?L("Готуємо запити…","Preparing prompts…"):L("Порівнюємо відповіді…","Comparing replies…"));
    try {
      // The host alone validates and routes this typed request over the private worker pipe.
      const r=await host.request(op,payload,{signal:controller.signal,timeoutMs:100000});
      if(dead||generation!==seq)return;
      if(!r||r.error) {
        if(r?.error==="expired") stale=true;
        setStatus(errorText(r?.error),true);
      } else if(op==="round"){
        if(typeof r.round!=="string"||!Array.isArray(r.challenges)||r.challenges.length!==n||
          r.challenges.some(x=>typeof x.prompt!=="string"||!Number.isInteger(x.expected_count)))throw new TypeError("Invalid worker response");
        round=r;answers=Array(n).fill("");buildSamples();setStatus();
      } else {
        // Core validates the response schema before it reaches this view.
        if(!Array.isArray(r.models)||!Array.isArray(r.validation)||!Number.isInteger(r.used))throw new TypeError("Invalid worker response");
        result=r;renderReport();setStatus();
      }
    } catch {if(!dead&&generation===seq)setStatus(L("Перевірка не завершилася. Спробуйте ще раз.","The check didn't finish. Try again."),true);}
    finally {if(!dead&&generation===seq){busy="";controller=null;sync();}}
  }
  function offline(){
    generation++;controller?.abort();controller=null;busy="";clearResult();
    setStatus(L("Недоступно без інтернету.","Unavailable offline."),true);sync();
  }
  window.addEventListener("offline",offline);
  sync();
  return {
    ready(){if(!dead&&!stopEntry)stopEntry=observeDuEntry(card)||(()=>{});},
    focus(){if(!dead){card.scrollIntoView({block:"start",behavior:"auto"});card.focus({preventScroll:true});}},
    // Language changes can be rendered WITHOUT losing round, answers or result.
    setLanguage(language){
      if(dead)return;lang=language==="en"?"en":"uk";setText(title,L("Тест схожості моделі","Model similarity test"),"flask-conical",20);
      summary.textContent=L("Надішліть запити одній моделі, а потім вставте її відповіді нижче.","Send the prompts to one model, then paste its replies below.");
      modeLabel.textContent=L("Кількість відповідей","Number of replies");
      for(const x of radios)x.labelText.data=x.m===1?L("Одна","One"):L("Три","Three");
      setText(verify,L("Перевірити","Verify"),"arrow-right",15);
      disclaimer.querySelector("span").textContent=L("Інтернет потрібен для оновлення еталонів. Відповіді залишаються на вашому ПК. Результат показує схожість, а не підтверджує назву моделі.","Internet is required to update references. Replies stay on your PC. Results indicate similarity, not model identity.");
      buildSamples();renderReport();sync();
      if(busy)setStatus(busy==="round"?L("Готуємо запити…","Preparing prompts…"):L("Порівнюємо відповіді…","Comparing replies…"));
      else if(!statusText||!bad)setStatus();
    },
    dispose(){if(dead)return;dead=true;generation++;controller?.abort();stopEntry?.();window.removeEventListener("offline",offline);round=null;answers=[];result=null;fields.length=0;card.remove();}
  };
}
