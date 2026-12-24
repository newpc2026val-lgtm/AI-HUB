// Local projection only; no executable bridge or API keys in the web layer.
import {html,Icon} from "./lib.js";
import {getLang,useLang} from "./i18n.js";
export const skyPanes = [
  ["control","mouse-pointer-click","Керування","Control"],
  ["browser","globe","Браузер","Browser"],
  ["memory","brain-circuit","Пам’ять","Memory"],
  ["options","settings","Налаштування","Settings"]
];
export const compassNav = () => skyPanes.map(([id,icon,ua,en])=>({path:"/sky/"+id,icon,label:"Skyline · "+(getLang()==="en"?en:ua)}));
export function CompassPage({pane}) {
 const en=useLang()==="en", row=skyPanes.find(x=>x[0]===pane)||skyPanes[0];
 return html`<section class="me-slot" data-compass-pane=${row[0]} aria-label=${row[en?3:2]}>
   <article class="me-placeholder"><${Icon} name=${row[1]} size=${32}/>
   <strong>Skyline</strong><p>${en?"Open in Hub for Windows.":"Відкрий у Hub для Windows."}</p>
   </article></section>`;
}
