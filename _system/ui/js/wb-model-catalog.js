import { getLang } from "./i18n.js";
import { POST, GET } from "./lib.js";
const L=(uk,en)=>getLang()==="en"?en:uk;
let pending=null;
export async function refreshNativeCatalog() {
  if(!pending) pending=(async()=> {
    await POST("/api/wb/cli/catalog", {}, {quiet:true,timeout:32000});
    return GET("/api/wb/models", {quiet:true});
  })().finally(()=>{pending=null});
  return pending;
}
export function modelCatalogStatus(m,cli) {
  if(m.catalog_source==="rejected")return L("CLI відмовив цій моделі","CLI declined this model");
  if(!cli.found)return L("CLI не встановлено","CLI not installed");
  if(cli.logged_in===false)return L("Увійдіть у CLI","Sign in to the CLI");
  if(m.catalog_source==="reported" || (!m.catalog_source && m.cli_supported===true))return L("У списку CLI","Listed by CLI");
  if(m.catalog_source==="bundled")return L("У комплекті CLI · доступ не перевірено","Bundled with CLI · access unverified");
  return L("У довіднику · доступ перевірить CLI","Reference · CLI checks access on send");
}
export function modelCatalogSummary(data){
  const rows=data.cloud||[],fresh=rows.filter(m=>m.catalog_source==="reported").length;
  const prefix=fresh?L("CLI повідомив: ","Reported by CLI: ")+fresh :
      L("Актуальний доступ CLI не підтверджено","Current CLI availability unconfirmed");
  return prefix+" · "+L("у списку: ","listed: ")+rows.length;
}
export const refreshTitle=()=>L("Оновити моделі CLI","Refresh CLI models");
export const catalogFailure=()=>L("Не вдалося оновити список. Спробуйте ще раз.","Could not refresh the list. Try again.");
