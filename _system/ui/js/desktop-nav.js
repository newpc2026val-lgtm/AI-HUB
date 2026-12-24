// Qt announces one native thermal panel. No shortcut catalogue or external launch UI.
import {html, useState, useLayoutEffect, Icon, nav} from "./lib.js";
import {useLang,t} from "./i18n.js";

const thermalPath = "/desktop/thermal";
const available = () => document.documentElement.dataset.desktopThermal === "1";

export function chooseDesktop() {
  if (location.hash !== "#" + thermalPath) nav(thermalPath);
}

export function useDesktopNavigation() {
  useLang();
  const [ready,setReady] = useState(available);
  useLayoutEffect(() => {
    const sync = () => setReady(available());
    const observer = new MutationObserver(sync);
    observer.observe(document.documentElement,{attributes:true,attributeFilter:["data-desktop-thermal"]});
    sync();
    return () => observer.disconnect();
  }, []);
  return ready ? [{path:thermalPath,desktop:true,label:t("Температури"),icon:"activity"}] : [];
}

export function DesktopPage() {
  const lang=useLang();
  const [state,setState]=useState("");
  useLayoutEffect(()=>{
    const update=()=>setState(document.documentElement.dataset.desktopState||"");
    const observer=new MutationObserver(update);
    observer.observe(document.documentElement,{attributes:true,attributeFilter:["data-desktop-state"]});
    update();
    const timer=setTimeout(()=>setState(v=>v||"missing"),3200);
    return ()=>{clearTimeout(timer);observer.disconnect()};
  },[]);
  return html`<section class="me-slot thermal-slot" data-desktop-pane="thermal" data-desktop-lang=${lang} aria-label=${t("Температури")}>
    <article class="me-placeholder" aria-live="polite">
      <${Icon} name="activity" size=${32}/>
      <strong>${t("Температури")}</strong>
      <p>${state==="missing"||state==="error"?
          t("Відкрийте AI Sync Hub у вікні Windows, щоб переглянути температури."):
          t("Відкриваємо панель…")}</p>
    </article>
  </section>`;
}
