// Loaded only for a synthetic --smoke session.
(async()=>{
 let step="startup";
 const wait=async(name,test)=>{
  step=name;
  const until=performance.now()+4200;
  while(performance.now()<until){
   if(test())return;
   await new Promise(resolve=>setTimeout(resolve,40));
  }
  throw Error(name);
 };
 const has=(s,scope=document)=>[...scope.querySelectorAll("button")].find(b=>b.innerText.trim()===s);
 const click=async(name,s,scope=document)=>{
  await wait(name,()=>has(s,scope) && !busy);
  has(s,scope).click();
 };
 const report=result=>fetch("/smoke",{method:"POST",headers:{"Content-Type":"application/json","X-Hub":"pilot"},body:JSON.stringify({result})});
 try {
  await wait("window",()=>document.visibilityState==="visible" && innerWidth>500 && innerHeight>300 && !!document.querySelector("main h1"));
  await document.fonts.ready;
  await wait("assets",()=>document.querySelector(".brand img").naturalWidth>0 && document.fonts.check("14px InterVar","Модулі")
     && getComputedStyle(document.querySelector("section")).animationName!=="none" && document.documentElement.scrollWidth<=innerWidth);
  step="contrast";
  function luminance(rgb){
    const channels=rgb.match(/[0-9.]+/g).slice(0,3).map(n=>n/255).map(c=>c<=.04045?c/12.92:((c+.055)/1.055)**2.4);
    return channels[0]*.2126+channels[1]*.7152+channels[2]*.0722;
  }
  function checkContrast(){
   const style=getComputedStyle(document.body);
   const a=luminance(style.color),b=luminance(style.backgroundColor);
   if((Math.max(a,b)+.05)/(Math.min(a,b)+.05)<4.5)throw Error("contrast");
  }
  checkContrast();
  const normal=innerWidth;
  const fits=()=>document.documentElement.scrollWidth<=innerWidth && main.scrollWidth<=main.clientWidth
    && Array.from(document.querySelectorAll(".btn")).filter(b=>b.offsetWidth).every(b=>b.scrollWidth<=b.clientWidth+1);
  await report("COMPACT");
  await wait("compact",()=>innerWidth<normal && fits());
  await report("RESTORE");
  await wait("restore",()=>innerWidth===normal && fits());
  await click("modules-start","\u041c\u043e\u0434\u0443\u043b\u0456",document.querySelector("nav"));
  await click("details","Деталі");
  await wait("dialog-focus",()=>dialog.open && dialog.contains(document.activeElement));
  await click("install","Встановити",dialog);
  await click("enable","Увімкнути");
  await click("home","Головна");
  await click("increment","Завершити справу");
  await wait("value",()=>!busy && document.querySelector(".preview strong")?.textContent==="1");
  await wait("counter-focus",()=>document.activeElement?.classList.contains("counter"));
  await click("page","Пульс",document.querySelector("nav"));
  await click("manage","Керувати модулем");
  await click("update","Оновити до 1.1.0",document.querySelector("dialog"));
  await wait("updated",()=>!busy && main.innerText.includes("v1.1.0") && main.querySelector("strong").textContent==="1");
  await click("manage2","Керувати модулем");
  await click("rollback","Повернути 1.0.0",document.querySelector("dialog"));
  await wait("restored",()=>!busy && main.innerText.includes("v1.0.0") && main.querySelector("strong").textContent==="1");
  await click("manage3","Керувати модулем");
  await click("disable","Вимкнути",document.querySelector("dialog"));
  await wait("disabled",()=>!busy && location.hash==="#modules" && !has("Пульс",document.querySelector("nav")));
  await click("home2","Головна");
  await wait("removed",()=>!main.querySelector(".counter") && location.hash==="#home");
  await click("chat","Чат",document.querySelector("nav"));
  await click("fixture","Підключити імітатор",main);
  await wait("simulator-ready",()=>has("Нова сесія",main));
  await click("connection-for-fixture-oauth","Підключення",main);
  await click("fixture-provider","Підключити провайдера",dialog);
  await click("fixture-methods","Переглянути способи входу",dialog);
  await click("fixture-method","Продовжити",dialog);
  await click("fixture-begin","Підготувати вхід",dialog);
  await click("fixture-open","Імітувати відкриття",dialog);
  await click("fixture-confirm","Підтвердити імітацію",dialog);
  await click("fixture-poll","Перевірити стан",dialog);
  await wait("fixture-connected",()=>dialog.innerText.includes("Вхід підтверджено")&&!dialog.innerText.includes("INTERNAL-FIXTURE"));
  dialog.close();
  await click("new","Нова сесія",main);
  await click("create","Створити",dialog);
  await wait("chat-open",()=>main.querySelector("textarea") && main.innerText.includes("synthetic / echo-test"));
  const sendText=async(text,label="Надіслати")=>{
   const input=main.querySelector("textarea");
   input.value=text;
   input.dispatchEvent(new Event("input"));
   await click("send",label,main);
  };
  const progress=label=>main.querySelector(".phase")?.innerText===label;
  await sendText("UA");
  await wait("sse",()=>progress("Надходить відповідь"));
  await wait("completion",()=>progress("Завершено") && main.innerText.includes("Synthetic · UA"));
  await sendText("/reconnect");
  await wait("reconnect",()=>progress("Завершено") && main.innerText.includes("Відновлено") &&
     main.querySelectorAll(".bubble.user").length===2 && main.innerText.includes("Synthetic · /reconnect"));
  await sendText("/permission");
  await click("reject","Відхилити",main);
  await wait("rejected",()=>progress("Завершено") && main.innerText.includes("Decision: reject"));
  await sendText("/permission");
  await click("once","Дозволити раз",main);
  await wait("allowed-once",()=>progress("Завершено") && main.innerText.includes("Decision: once"));
  await sendText("/slow");
  await wait("running",()=>progress("Виконується"));
  await sendText("queue","У чергу");
  await click("cancel-queued","Скасувати в черзі",main);
  await wait("queue-cleared",()=>!main.querySelector(".queued"));
  await click("interrupt","Зупинити",main);
  await wait("interrupted",()=>progress("Зупинено"));
  await sendText("/format");
  await wait("typed-code-diff",()=>progress("Завершено")&&main.querySelector(".chat-code pre>code")&&main.querySelector(".chat-diff-add")&&!main.textContent.includes("INTERNAL-FIXTURE-CONTENT"));
  await click("session-options","Параметри сесії",main);
  await click("read-changes","Змінені файли",dialog);
  await wait("no-implicit-file-read",()=>dialog.innerText.includes("ще не запитували"));
  await click("project-changes","Оновити список змін",dialog);
  await wait("safe-relative-file",()=>dialog.innerText.includes("sample.md")&&!dialog.innerText.includes("INTERNAL-FIXTURE-CONTENT"));
  await click("return-options","Назад",dialog);
  const variant=dialog.querySelector('select[aria-label="Варіант моделі"]');
  if(!variant||!Array.from(variant.options).some(o=>o.value==="fixture-low"))throw Error("variant catalog");
  variant.value="fixture-low";await click("model-variant","Змінити модель",dialog);
  await wait("variant-applied",()=>!dialog.open&&main.innerText.includes("fixture-low"));
  await sendText("/fail");
  await wait("failure",()=>progress("Помилка виконання"));
  await sendText("/timeout");
  await wait("timeout",()=>main.querySelector(".chat-warning") && main.innerText.includes("Synthetic · /timeout"));
  await click("connection","Підключення",main);
  await wait("synthetic-only",()=>dialog.open && dialog.innerText.includes("Справжній рушій вимкнено"));
  dialog.close();
  step="chat-layout";
  if(!fits())throw Error("chat overflow");
  await click("rename-open","Перейменувати",main);
  await wait("title-editor",()=>dialog.open && dialog.querySelector(".session-name"));
  dialog.querySelector(".session-name").value="Synthetic 2";
  await click("rename-save","Зберегти",dialog);
  await wait("renamed",()=>main.querySelector(".chat-tools select").selectedOptions[0].text==="Synthetic 2");
  await click("delete-open","Видалити",main);
  await click("delete-confirm","Видалити сесію",dialog);
  await wait("deleted",()=>!main.querySelector(".transcript"));
  await click("chat-exit","Модулі",document.querySelector("nav"));
  await wait("catalog-back",()=>location.hash==="#modules");
  await click("language","EN");
  step="theme";
  const priorTheme=document.documentElement.dataset.theme;
  document.querySelector('button[aria-label="Theme"]').click();
  await wait("english-dark",()=>document.documentElement.dataset.theme!==priorTheme && main.querySelector("h1").innerText==="Modules");
  step="dark-contrast";
  checkContrast();
  await report("PASS");
 }catch(error){await report("FAIL "+step)}
})();
