/* Synthetic UI contract fixture only. Imports no SDK and never leaves the page. */
const testHarness=(()=>{
 const events=[], logs=[], records=new Map();let mode="synthetic",on=false,chosen=null,serial=0,lag=null,lost=false;
 let home="Чернетка з Головної",taken=0;globalThis.hubHome={takeDraft(){taken++;const v=home;home="";return v}};
 const duplicate="shared";const catalog={providers:[{id:"alpha",name:"Alpha",activation:"enabled"},{id:"beta",name:"Beta",activation:"enabled"}],
  models:[{id:"echo-test",providerID:"alpha",name:"Echo",enabled:true},{id:duplicate,providerID:"alpha",name:"Shared A",enabled:true},
  {id:duplicate,providerID:"beta",name:"Shared B",enabled:true}],agents:[{id:"plan",name:"Plan",mode:"primary",description:"Roadmap inspection"},{id:"build",name:"Build",mode:"subagent",hidden:true,description:"Build support"}],
  commands:[{name:"init"}],skills:[{name:"manual"}],mcp:[],integrations:Array.from({length:95},(_,i)=>({id:"integration-"+i,name:"Integration "+i}))};
 function add(id,title,model){records.set(id,{id,title,model,status:"idle",messages:[],pending:[],queue:[],active:false});return id}
 function snapshot(){
  const online=on,real=mode==="opencode-offline";
  return {engine:mode,api:"1",contract:"2.6.7",connected:on,status:online?"ready":"disconnected",reconnects:0,
   catalog:online?catalog:{providers:[],models:[]},capabilities:{canPrompt:online&&!real,canCreate:online&&!real,canManageSessions:online&&!real,discover:online},
   discovery:{workspace:real?"isolated":"synthetic",state:on?"ready":"disconnected",errors:{}},
   sessions:[...records.values()].map(({title,id,model,status})=>({id,title,model,status})),selected:chosen,current:records.get(chosen)||null}
 }
 const response=(data,ok=true)=>({ok,json:async()=>structuredClone(data)});
 async function route(path,o){
  if(path==="/state")return response({core:"0.3.0",order:[],items:[],revision:1,issues:[]});
  if(path==="/ready")return response({});
  if(path!=="/engine")throw Error("Unrecognized fixture path");
  const req=JSON.parse(o.body);if(req.op!=="state")events.push(req);
  switch(req.op){
   case "state":break;
   case "connect":
    on=true;mode=req.engine;records.clear();chosen=null;
    if(mode==="synthetic"){
     chosen=add("s1","Огляд модуля",{id:"echo-test",providerID:"alpha"});
     add("s2","План для чату",{id:duplicate,providerID:"beta"});
    }
    break;
   case "create":chosen=add("new"+(++serial),req.title,req.model);break;
   case "rename":records.get(req.sid).title=req.title;break;
   case "select":chosen=req.sid;break;
   case "disconnect":on=false;records.clear();chosen=null;break;
   case "discover":break;
   case "prompt":{
    if(lag){const gate=lag;lag=null;await gate}
    const row=records.get(chosen);
    row.messages.push({type:"user",text:req.text},{type:"assistant",text:"Тестова відповідь · "+req.text});row.status="succeeded";
    if(lost){lost=false;return response({error:"timeout"},false)}
    break;
   }
   default:throw Error("Unsupported fixture operation: "+req.op);
  }
  return response(snapshot());
 }
 return {events,logs,route,waitFor(p){lag=p},loseAck(){lost=true},countTaken:()=>taken,snapshot};
})();
globalThis.fetch=testHarness.route;

window.addEventListener("load",async()=>{
 const pass=[],record=(ok,k)=>{if(!ok)throw Error(k);pass.push(k)};
 async function wait(k,fn){for(let i=0;i<150;i++){const v=fn();if(v)return v;await new Promise(r=>setTimeout(r,16))}throw Error(k)}
 const one=(s,base=document)=>base.querySelector(s);
 const button=(s,base=document)=>Array.from(base.querySelectorAll("button")).find(e=>e.textContent.trim()===s);
 const click=async(s,base=document)=>{const b=await wait("button: "+s,()=>button(s,base));if(b.disabled)throw Error("disabled: "+s);b.click();await Promise.resolve()};
 const value=(e,v)=>{e.value=v;e.dispatchEvent(new Event(e.tagName==="SELECT"?"change":"input",{bubbles:true}))};
 const current=(q)=>one("main "+q),box=()=>current("textarea");
 const engineCall=(op)=>testHarness.events.filter(e=>e.op===op);
 const nextButton=async(s,base=document)=>{const e=await wait("visible: "+s,()=>button(s,base));return e};
 const dialog=one("dialog");
 try{
  await wait("shell",()=>button("Підключити імітатор",one("main")));
  record(!engineCall("connect").length,"no automatic engine launch");
  await click("Підключити імітатор",one("main"));
  await wait("session",()=>box());
  record(box().value==="Чернетка з Головної","home draft transferred, not sent");
  record(!engineCall("prompt").length,"draft does not send");
  value(box(),"Чернетка A");
  await click("Знайти сесію",one("main"));const search=one("input",dialog);
  value(search,"ПЛАН beta");
  record(dialog.querySelectorAll(".session-result").length===1,"search combines case-insensitive name and provider");
  search.dispatchEvent(new KeyboardEvent("keydown",{key:"Enter",bubbles:true}));
  await wait("select",()=>testHarness.snapshot().selected==="s2"&&box().value==="");
  value(box(),"Чернетка B");
  value(current(".chat-tools select"),"s1");await wait("draft restored",()=>box().value==="Чернетка A");
  record(box().value==="Чернетка A","per-session drafts survive switch");
  await click("Нова сесія",one("main"));
  const name=one(".session-name",dialog);name.value="Матриця модулів";
  const prov=one('select[aria-label="Провайдер"]',dialog);
  value(prov,"beta");const model=one('select[aria-label="Модель"]',dialog);
  record(model.options.length===1&&model.selectedOptions[0].text==="Shared B","models filtered by provider");
  await click("Створити",dialog);await wait("created",()=>testHarness.snapshot().current?.title==="Матриця модулів"&&!dialog.open);
  const [create]=engineCall("create");
  record(create.model.providerID==="beta"&&create.model.id==="shared","provider/model pair disambiguates equal IDs");
  let release;testHarness.waitFor(new Promise(r=>{release=r}));
  value(box(),"Перший запит");await click("Надіслати",one("main"));value(box(),"Наступна чернетка");release();
  await wait("ack",()=>current(".bubble.assistant"));
  record(box().value==="Наступна чернетка","typing during pending ACK survives");
  testHarness.loseAck();value(box(),"Запит без підтвердження");await click("Надіслати",one("main"));
  await wait("uncertain",()=>current(".chat-warning"));
  record(button("Надіслати",one("main")).disabled,"lost ACK blocks identical duplicate");
  box().dispatchEvent(new KeyboardEvent("keydown",{key:"Enter",bubbles:true}));
  record(engineCall("prompt").length===2,"no automatic retry after ambiguous ACK");
  await click("Я перевірив історію · розблокувати повтор",one("main"));
  record(!button("Надіслати",one("main")).disabled,"explicit unlock after history review");
  // The fixture contains markup-like input to ensure text nodes, never HTML injection.
  value(box(),"<b>Тест видимості</b>");await click("Надіслати",one("main"));
  await wait("escape",()=>[...one("main").querySelectorAll(".bubble.user .body")].some(x=>x.textContent.includes("<b>")));
  record(!current(".bubble.user .body b"),"provider and user text is plain text");
  await click("Підключення",one("main"));await click("Від’єднати",dialog);
  record(dialog.innerText.includes("Тестові сесії та їхні чернетки буде очищено"),"disconnect discloses data loss");
  await click("Назад",dialog);record(!engineCall("disconnect").length,"cancel disconnect has no side effect");
  await click("Підключення",one("main"));await click("Від’єднати",dialog);await click("Від’єднати",dialog);
  await wait("disconnected",()=>button("Локальний OpenCode",one("main")));
  await click("Локальний OpenCode",one("main"));
  await wait("real state",()=>current(".discovery-list"));
  record(!box()&&!button("Нова сесія",one("main")),"offline real mode has no generation controls");
  await click("Агенти · 2",one("main"));
  value(one("input[type=search]",dialog),"build");
  record(dialog.querySelectorAll(".discovery-row").length===1&&dialog.innerText.includes("Build"),"agents list searchable without invoking an agent");
  dialog.querySelector("summary").click();
  record(dialog.querySelector("details[open]")?.innerText.includes("Прихований агент")&&dialog.innerText.includes("Build support"),"agent details show explicit hidden flag and mode");
  value(one("select",dialog),"integrations");value(one("input[type=search]",dialog),"");
  record(dialog.innerText.includes("не кількість підключених акаунтів")&&dialog.querySelectorAll("summary").length===40,"integration descriptions, not connected accounts; bounded result page");
  await click("Показати ще",dialog);
  record(dialog.querySelectorAll("summary").length===80,"incremental catalog pagination");
  value(one("input[type=search]",dialog),"integration-92");
  record(dialog.querySelectorAll("summary").length===1&&dialog.innerText.includes("Integration 92"),"search covers beyond loaded rows");
  value(one("select",dialog),"tools");value(one("input[type=search]",dialog),"");
  record(dialog.innerText.includes("Кількість невідома")&&dialog.innerText.includes("не надає"),"unsupported tool listing is unknown, not zero");
  value(one("select",dialog),"mcp");value(one("input[type=search]",dialog),"");
  record(dialog.innerText.includes("Немає записів"),"empty catalog is explicit");
  dialog.close();await click("Межі доступу",one("main"));
  record(dialog.innerText.includes("Ізольована робоча папка")&&dialog.innerText.includes("Вимкнено"),"read-only scope and workspace explained in settings");
  await click("Назад",dialog);record(dialog.getAttribute("aria-label")==="Підключення","settings back navigation");
  dialog.close();await click("Оновити каталог",one("main"));await wait("refreshed",()=>engineCall("discover").length===1);
  record(engineCall("prompt").length===3,"discovery never sends a prompt");
  if(document.body.dataset.scene==="catalog"){
   await click("Увесь каталог",one("main"));value(one("select",dialog),"agents");
  }else{
   await click("Підключення",one("main"));await click("Від’єднати",dialog);await click("Від’єднати",dialog);
   await wait("disconnect before snapshot",()=>button("Підключити імітатор",one("main")));
   await click("Підключити імітатор",one("main"));await wait("fixture before snapshot",()=>box());
   value(box(),"Перевір інтерфейс нового чату.");await click("Надіслати",one("main"));await wait("preview bubble",()=>current(".bubble.assistant"));
   value(box(),"Наступний крок: перевірити пошук сесій");
  }
  record(document.documentElement.scrollWidth<=innerWidth,"no horizontal overflow");
  await document.fonts.ready;
  document.body.dataset.testResult="pass:"+pass.length;
  document.body.dataset.checks=JSON.stringify(pass);
 }catch(e){document.body.dataset.testResult="fail:"+String(e.message).slice(0,140);document.body.dataset.checks=JSON.stringify(pass)}
});
