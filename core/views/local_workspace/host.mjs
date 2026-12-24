/* Only Core supplies this renderer. Manifests contain text, choices and local defaults. */
const labels={uk:{saved:"Збережено",saving:"Збереження…",failed:"Зміну не збережено.",on:"Увімкнено",off:"Вимкнено",desc:"Локальний модуль · налаштування на цьому ПК"},en:{saved:"Saved",saving:"Saving…",failed:"Changes were not saved.",on:"On",off:"Off",desc:"Local module · preferences on this computer"}};
function el(tag,cls,value){const e=document.createElement(tag);if(cls)e.className=cls;if(value!=null)e.textContent=value;return e;}
let sheet;function style(){if(sheet?.isConnected)return;sheet=el("link");sheet.rel="stylesheet";sheet.href=new URL("./workspace.css",import.meta.url).href;document.head.append(sheet);}
export function mount(container,{module:m,language="uk",save}={}){
 if(!m?.local||!m.enabled||!m.valid||m.view?.type!=="workspace")throw Error("Inactive workspace");
 style();const lang=language==="en"?"en":"uk",t=labels[lang];let live=true,writing=false,values={...m.controls};
 const s=el("section","lws");const read=v=>typeof v?.[lang]==="string"?v[lang]:"";
 s.append(el("h1",null,read(m.view.label)),el("p","lws-caption",t.desc));const only=el("div","lws-fields");s.append(only);const status=el("p","lws-status");status.setAttribute("role","status");s.append(status);container.replaceChildren(s);
 function draw(){
  if(!live)return;only.replaceChildren();for(const field of m.view.fields){
   const row=el("section","lws-row"),head=el("h2",null,read(field.label));row.append(head);
   if(field.type==="note"){row.classList.add("lws-note");row.append(el("p",null,read(field.text)));only.append(row);continue;}
   async function choose(value,focusOpt){
    if(writing||!live)return;writing=true;status.textContent=t.saving;draw();
    try{const ack=await save(field.id,value);if(!ack||ack[field.id]!==value)throw Error("not committed");values={...ack};status.textContent=t.saved;}
    catch{status.textContent=t.failed;}finally{writing=false;if(live){draw();only.querySelector('[data-ctl="'+field.id+'"][data-option="'+focusOpt+'"]')?.focus({preventScroll:true});}}
   }
   if(field.type==="toggle"){const v=values[field.id]===true,b=el("button","lws-switch");b.type="button";b.setAttribute("role","switch");b.setAttribute("aria-checked",String(v));b.setAttribute("aria-label",read(field.label));b.dataset.ctl=field.id;b.dataset.option="toggle";b.disabled=writing;const track=el("span","lws-track");track.append(el("i"));b.append(el("span",null,v?t.on:t.off),track);b.onclick=()=>choose(!v,"toggle");row.append(b);}
   if(field.type==="choice"){const list=el("div","lws-choices");list.setAttribute("role","group");list.setAttribute("aria-label",read(field.label));for(const opt of field.options){const b=el("button",null,read(opt.label));b.type="button";b.dataset.ctl=field.id;b.dataset.option=opt.id;b.disabled=writing;b.setAttribute("aria-pressed",String(values[field.id]===opt.id));b.onclick=()=>{if(values[field.id]!==opt.id)choose(opt.id,opt.id);};list.append(b);}row.append(list);}
   only.append(row);
  }
 }draw();return{dispose(){live=false;s.remove();}};
}