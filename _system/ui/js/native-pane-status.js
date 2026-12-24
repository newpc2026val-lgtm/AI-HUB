// Paint only while opening/failing. No provider, file, or privileged command
// crosses this presentation path.
import {html,useLayoutEffect,useRef,useState} from "./lib.js";

export function NativePaneStatus({pane,title,en}){
 const anchor=useRef(null), retryAction=useRef(null);
 const [status,set]=useState("opening");
 useLayoutEffect(()=>{
   const slot=anchor.current?.parentElement;
   if(!slot)return;
   let timer=null;
   const observe=()=>{
     clearTimeout(timer);
     switch(slot.dataset.nativeState){
       case "ready": case "covered": set("mounted"); break;
       case "error": set("error");break;
       default: set("opening");timer=setTimeout(()=>set("error"),3500);
     }
   };
   retryAction.current=()=>{
     delete slot.dataset.nativeState;
     observe();
     slot.dispatchEvent(new Event("hub-native-pane-retry",{bubbles:true}));
   };
   const observer=new MutationObserver(observe);
   observer.observe(slot,{attributes:true,attributeFilter:["data-native-state"]});
   observe();
   return ()=>{observer.disconnect();clearTimeout(timer);retryAction.current=null;};
 },[pane]);
 return html`<span ref=${anchor} hidden></span>${status==="mounted" ? null : html`
  <article class="me-placeholder native-pane-note" role=${status==="error"?"alert":"status"}>
    <strong>${title}</strong>
    <p>${status==="error"?(en?"This tab could not open.":"Не вдалося відкрити вкладку."):
      (en?"Opening the tab…":"Відкриваємо вкладку…")}</p>
    ${status==="error"?html`<button class="btn" type="button" onClick=${()=>retryAction.current?.()}>
      ${en?"Try again":"Спробувати ще раз"}
    </button>`:null}
  </article>`}`;
}
