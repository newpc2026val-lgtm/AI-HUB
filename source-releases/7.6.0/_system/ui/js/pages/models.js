// Catalogue of connectors, followed by the native model-similarity form.
import { html, useState, useEffect, useRef, Icon, BrandIcon, GET, POST, ago, cx, toast, useStore, refresh, useRoute, nav } from "../lib.js";
import { t, getLang } from "../i18n.js";
import {optionalUiEnabled} from "../picker.js";
import {BenchmarkCard} from "../optional-pages.js";
import {useModules,moduleEnabled} from "../module-registry.js";

const ROLE = { arena: "агент і 280+ моделей напряму", deepseek: "агент на ПК · простий чат", qwen: "агент на ПК · простий чат", zai: "агент на ПК · команда GLM",
  aistudio: "агент на ПК · безплатні моделі за категоріями", google: "простий чат · пошук для агентів" };

function ProviderCard({ p }) {
  const on = p.logged || p.guest;
  return html`<div class=${cx("card prov-card glow", on && "on")}>
    <div class="row" style="gap:12px;align-items:flex-start"><div class="prov-logo"><${BrandIcon} provider=${p.id} name=${p.name} size=${24} /></div>
      <div class="grow" style="min-width:0"><b class="ellipsis" style="display:block" title=${p.name}>${p.name}</b><span class="muted clamp2" style="font-size:12px;line-height:1.4">${t(ROLE[p.id] || "")}</span></div></div>
    <div class="row" style="gap:8px;margin-top:auto">
      <span class=${cx("badge", p.logged ? "ok" : p.guest ? "warn" : "")}>${p.logged ? t("ви увійшли") : p.guest ? t("гість") : t("не увійшли")}</span>
      <span class="muted ellipsis grow" style="font-size:11.5px">${p.checked ? ago(p.checked) : ""}${p.id === "arena" && p.models ? ` · ${p.models}` : ""}</span>
      <button class="btn ghost sm" onClick=${() => POST("/api/v5/arena/open", { url: p.site }).then(() => toast(t("Відкриваю в Chrome…"), "ok"))}><${Icon} name="external-link" size=${13} />${on ? t("Відкрити") : t("Увійти")}</button></div>
  </div>`;
}

export function ModelsPage() {
  const route=useRoute();
  const {snapshot:moduleSnapshot}=useModules();
  const benchmarkEnabled=moduleEnabled(moduleSnapshot,"hub.model-similarity");
  const arenaEnabled=optionalUiEnabled(moduleSnapshot,"arena"), externalEnabled=optionalUiEnabled(moduleSnapshot,"external");
  const sitesEnabled=arenaEnabled||externalEnabled;
  const [data, setData] = useState(null);
  const [checking, setChecking] = useState(false);
  const { state } = useStore();
  const [loadError, setLoadError] = useState(false);
  const ready=!sitesEnabled||!!data||loadError;
  useEffect(()=>{
    if(!benchmarkEnabled||route!=="/models/dubias"||!ready)return;
    const token=requestAnimationFrame(()=>{
      const panel=document.getElementById("dubias-native");
      if(panel){panel.focus({preventScroll:true});panel.scrollIntoView({block:"start"});}
    });
    return ()=>cancelAnimationFrame(token);
  },[route,ready,benchmarkEnabled]);
  const requests = useRef({ live: true, pending: false, again: false, checkTimer: 0 });
  const load = async () => {
    const request = requests.current;
    if (!request.live) return;
    if (request.pending) { request.again = true; return; }
    request.pending = true;
    try {
      const next = await GET("/api/v5/models", { quiet: true, timeout: 12000 });
      if (!Array.isArray(next?.providers)) throw new Error("Invalid model list");
      if (request.live) { setData(next); setLoadError(false); }
    } catch {
      if (request.live) setLoadError(true);
    } finally {
      request.pending = false;
      if (request.again) { request.again = false; if (request.live) load(); }
    }
  };
  useEffect(() => {
    const request = requests.current;
    if(!sitesEnabled){request.live=false;setData(null);setLoadError(false);return;}
    request.live = true;
    load();
    const iv = setInterval(() => { if (!document.hidden && !request.pending) load(); }, 8000);
    return () => { request.live = false; clearInterval(iv); clearTimeout(request.checkTimer); };
  }, [sitesEnabled]);
  const warning = loadError && html`<div class="card pad warn-card" role="alert">
    <span class="grow">${t("Не вдалося оновити список моделей.")}</span>
    <button class="btn sm" onClick=${load}>${t("Спробувати знову")}</button>
  </div>`;
  const check = async () => {
    if(!arenaEnabled||!externalEnabled)return;
    setChecking(true);
    try {
      await POST("/api/v5/models/refresh");
      if (!requests.current.live) return;
      toast(t("Розширення перевіряє сайти…"), "ok");
      requests.current.checkTimer = setTimeout(() => { load(); setChecking(false); }, 9000);
    } catch { setChecking(false); }
  };
  if(!sitesEnabled) {
    const en=getLang()==="en";
    return html`<div class="page"><div class="page-inner">
      <div class="page-head"><div class="grow"><h1 class="page-title">${en?"Models":"Моделі"}</h1>
        <div class="page-sub">${en?"Manage your CodeBuddy CLI models.":"Керуйте моделями CodeBuddy CLI."}</div></div></div>
      <div class="card pad row core-model-catalog" style="gap:12px"><${Icon} name="sparkles" size=${20}/>
        <div class="grow"><b>CodeBuddy CLI</b><div class="muted" style="font-size:12px">${en?"Cloud and custom models":"Хмарні й кастомні моделі"}</div></div>
        <button class="btn sm" onClick=${()=>nav("/wb/models")}>${en?"Open model catalog":"Відкрити каталог моделей"}<${Icon} name="chevron-right" size=${14}/></button></div>
      ${benchmarkEnabled&&html`<${BenchmarkCard} route=${route} ready=${ready}/>`}
    </div></div>`;
  }
  const ext = state && state.extension && state.extension.connected;
  return html`<div class="page"><div class="page-inner">
    <div class="page-head"><div class="grow"><h1 class="page-title">${t("Моделі")}</h1>
      <div class="page-sub">${t("Сайти ШІ, на яких ви увійшли в Chrome.")}</div></div>
      <button class="btn" disabled=${checking || !ext || !arenaEnabled || !externalEnabled} onClick=${check}><${Icon} name=${checking ? "loader-circle" : "refresh-cw"} class=${checking ? "spin" : ""} />${t("Перевірити сайти")}</button></div>
    ${warning}
    ${!ext && html`<div class="card pad warn-card"><${Icon} name="plug-zap" size=${16} />${t("Розширення Chrome не підключене — відкрийте Chrome із розширенням AI Sync Hub.")}</div>`}
    ${arenaEnabled && externalEnabled && state?.extension?.pending_deletions ? html`<div class="card pad warn-card" role="status"><${Icon} name="cloud" size=${16} /><div class="grow"><b>${t("Видалення на сайтах очікує підтвердження")} · ${state.extension.pending_deletions}</b>${(state.extension.deletion_errors || []).map((e) => html`<div class="muted" style="font-size:12px;margin-top:6px">${e.error}</div>`)}</div><div class="row" style="gap:6px"><button class="btn sm" disabled=${!ext || !state.extension.deletion_errors?.length} onClick=${async () => { await POST("/api/v5/bridge/deletions/retry"); toast(t("Запит на видалення надіслано повторно"), "ok"); }}>${t("Повторити")}</button>
      <button class="btn sm ghost" onClick=${async () => { await POST("/api/v5/bridge/deletions/dismiss"); refresh(); toast(t("Прибрано"), "ok"); }}>${t("Прибрати")}</button></div></div>` : null}
    ${!data ? html`<div class="skeleton" style="height:140px"></div>` : html`
    <div class="prov-grid stagger">${data.providers.filter(p=>p.id==="arena"?arenaEnabled:externalEnabled).map((p) => html`<${ProviderCard} p=${p} key=${p.id} />`)}</div>

    `}
    ${benchmarkEnabled&&html`<${BenchmarkCard} route=${route} ready=${ready}/>`}
  </div></div>`;
}
