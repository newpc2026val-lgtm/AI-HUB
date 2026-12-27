// Compact account panel for the existing sidebar footer.
// Data sources: existing official-CLI bridge only (/api/wb/cli/status, /api/wb/models).
// No invented endpoints; when a value is absent the panel says so honestly.
import { html, useState, useEffect, useRef, Icon, GET, POST, confirmBox, cx, prefs, openPop, toast, saveSetting, openModal, closeModal, chooseTheme, nextThemeToggle, THEMES, nav } from "./lib.js";
import { t, getLang, getLangMode, LANGS, LANG_NAME, setLanguage, useLang } from "./i18n.js";
import { wbLoginFlow } from "./wb-login.js";
import { useModules } from "./module-registry.js";

const L = (uk, en) => getLang() === "en" ? en : uk;
// Same allow-list as the bridge (wb_bridge.py _ALLOWED_HOSTS); links come from the
// bridge payload, never from arbitrary remote data.
const SAFE_URL = /^https:\/\/(www\.)?(codebuddy\.ai|workbuddy\.ai)\//;

const ACCOUNT_TTL=60_000;
let accountCheck=null,ownerCheckTime=0;
async function onAccountOpen(legacy){
 await loadAccount(legacy);
 const cli=cache?.cli;
 if(!cli?.found||!cli?.sdk_available||cli.logged_in===true||cli.logged_in===false||Date.now()-ownerCheckTime<45000)return;
 if(accountCheck)return accountCheck;
 ownerCheckTime=Date.now();
 accountCheck=POST("/api/wb/cli/check",{},{quiet:true,timeout:22000}).then(()=>{window.dispatchEvent(new Event("hub-wb-auth-changed"))}).catch(()=>{}).finally(()=>{accountCheck=null});
 return accountCheck;
}
let cache=null,inflight=null,generation=0,wantedLegacy=false;
const listeners=new Set();
const blank=()=>({cli:{},account:{},desktop:{},ts:0,loading:!!inflight});
function emit(){for(const fn of listeners)fn();}
const cleanText=(s,n)=>typeof s==="string"?s.trim().slice(0,n):"";
const safeLink=url=>typeof url==="string"&&SAFE_URL.test(url)?url:"";
function officialAccount(cli){
  // Current public status reports sign-in, not identity/billing. Do not infer
  // a CLI identity from a desktop snapshot or derive balance from model rates.
  const x=cli?.account;
  if(cli?.logged_in!==true||x?.verified!==true||x?.source!=="official-cli")return {};
  const email=cleanText(x.email,160);
  const credits=typeof x.credits_remaining==="number"&&Number.isFinite(x.credits_remaining)&&x.credits_remaining>=0?x.credits_remaining:null;
  return {email:email.includes("@")?email:"",name:cleanText(x.user_nickname||x.user_name,96),plan:cleanText(x.plan,80),
    credits,billing_url:safeLink(x.billing_url),pricing_url:safeLink(x.pricing_url)};
}
function desktopSnapshot(response,legacy){
  // Existing legacy desktop data is an independent display-only snapshot,
  // not proof of the official CLI identity or entitlement.
  const x=legacy?response?.account:null;
  if(!x||typeof x!=="object")return {};
  return {email:cleanText(x.email,160),plan:cleanText(x.plan,80)};
}
async function loadAccount(legacy=wantedLegacy,force=false){
  wantedLegacy=legacy;
  if(force){generation++;cache=null;emit();}
  if(inflight)return inflight;
  const now=Date.now();
  if(cache&&cache.legacy===legacy&&now-cache.ts>=0&&now-cache.ts<ACCOUNT_TTL)return cache;
  const ticket=generation;cache=null;
  const task=(async()=>{
    const [cliRes,desktopRes]=await Promise.allSettled([
      GET("/api/wb/cli/status",{quiet:true,timeout:8000}),
      legacy?GET("/api/wb/models",{quiet:true,timeout:12000}):Promise.resolve(null),
    ]);
    if(ticket!==generation||legacy!==wantedLegacy)return;
    const cli=cliRes.status==="fulfilled"?(cliRes.value||{}):{};
    cache={cli,account:officialAccount(cli),desktop:desktopSnapshot(desktopRes.status==="fulfilled"?desktopRes.value:null,legacy),
      ts:Date.now(),legacy,loading:false,cliError:cliRes.status==="rejected"};
  })();
  inflight=task;emit();
  task.finally(()=>{
    if(inflight!==task)return;
    inflight=null;emit();
    if(ticket!==generation||legacy!==wantedLegacy)loadAccount(wantedLegacy);
  });
  return task;
}
const authChanged=()=>loadAccount(wantedLegacy,true);
export function useAccount(){
  const {snapshot}=useModules();
  const legacy=!!snapshot&&(snapshot.installMode==="legacy"||snapshot.installMode===undefined);
  const [,set]=useState(0);const notify=useRef(()=>set(x=>x+1));
  useEffect(()=>{
    if(!listeners.size)window.addEventListener("hub-wb-auth-changed",authChanged);
    listeners.add(notify.current);loadAccount(legacy);
    return()=>{listeners.delete(notify.current);if(!listeners.size)window.removeEventListener("hub-wb-auth-changed",authChanged);};
  },[legacy]);
  return {...(cache?.legacy===legacy?cache:blank()),legacy};
}
// Release-review is already implemented as a native Windows action in Settings.
// No invented update endpoint and no automatic update or external navigation.
const nativeRelease=()=>!!document.documentElement.dataset.desktopApps||navigator.userAgent.includes("QtWebEngine");
const reviewRelease=()=>{if(nativeRelease())location.href="/ui/__review_release__";else nav("/settings");};

// Avatar: local image only, stored through the existing settings API as a data URL.
// Validation happens again before every save; the settings queue serializes writes.
const AVATAR_KEY = "avatar";
const AVATAR_MAX = 4 * 1024 * 1024;
const AVATAR_TYPES = ["image/png", "image/jpeg", "image/webp"];
const PNG_DATA_PREFIX = "data:image/png;base64,";
// Stored avatars are always local canvas re-encodes: accept only a base64 PNG
// data URI within the same size bound the crop step enforces.
function isPngDataUri(v) {
  if (typeof v !== "string" || !v.startsWith(PNG_DATA_PREFIX)) return false;
  if (v.length > AVATAR_MAX) return false;
  const b64 = v.slice(PNG_DATA_PREFIX.length).replace(/\s+/g, "");
  if (!b64 || b64.length % 4 !== 0 || /[^A-Za-z0-9+/=]/.test(b64)) return false;
  try {
    const bin = atob(b64);
    return bin.length >= 8
      && bin.charCodeAt(0) === 0x89 && bin.charCodeAt(1) === 0x50
      && bin.charCodeAt(2) === 0x4e && bin.charCodeAt(3) === 0x47; // PNG magic
  } catch { return false; }
}
function readAvatar() {
  try {
    const v = String(prefs.get("hub5:" + AVATAR_KEY, "") || "");
    return isPngDataUri(v) ? v : "";
  } catch { return ""; }
}
function pickFile(accept) {
  return new Promise((resolve) => {
    const inp = document.createElement("input");
    inp.type = "file";
    inp.accept = accept || "";
    inp.onchange = () => resolve(inp.files && inp.files[0] || null);
    inp.oncancel = () => resolve(null);
    inp.click();
  });
}
function fileToImage(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => resolve({ img, url });
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("image")); };
    img.src = url;
  });
}
export function AvatarMark({ src, name, size = 28 }) {
  const letter = String(name || "").trim().charAt(0).toUpperCase();
  return src
    ? html`<img class="acc-avatar" src=${src} width=${size} height=${size} alt="" draggable="false"/>`
    : html`<span class=${cx("acc-avatar", "letter")} style=${{ width: size + "px", height: size + "px", fontSize: Math.round(size * .42) + "px" }}>${letter||html`<${Icon} name="user-round" size=${Math.round(size*.56)} stroke=${size===26?2:1.9}/>`}</span>`;
}

function AvatarCrop({ file, onDone }) {
  const [ready, setReady] = useState(false);
  const [pos, setPos] = useState({ x: 50, y: 50 });
  const state = useRef(null);
  useEffect(() => {
    let live = true;
    fileToImage(file).then(({ img, url }) => {
      if (!live) { URL.revokeObjectURL(url); return; }
      state.current = { img, url };
      setReady(true);
    }).catch(() => { toast(t("Не вдалося прочитати зображення"), "bad"); onDone(null); });
    return () => { live = false; if (state.current) URL.revokeObjectURL(state.current.url); };
  }, []);
  if (!ready) return html`<div class="acc-crop-loading"><span class="ring-loader" style="width:18px;height:18px"></span></div>`;
  const img = state.current.img;
  const side = Math.min(img.naturalWidth, img.naturalHeight);
  // Square crop of at most 256px source area, re-encoded as PNG: never the raw file.
  const cropW = Math.min(256, side), cropH = cropW;
  const build = () => {
    try {
      const cv = document.createElement("canvas");
      cv.width = cropW; cv.height = cropH;
      const ctx = cv.getContext("2d");
      if (!ctx) throw new Error("canvas");
      const sx = (img.naturalWidth - side) * pos.x / 100;
      const sy = (img.naturalHeight - side) * pos.y / 100;
      ctx.drawImage(img, sx, sy, side, side, 0, 0, cropW, cropH);
      const data = cv.toDataURL("image/png");
      if (data.length > AVATAR_MAX) { toast(t("Зображення завелике після обрізання"), "warn"); return; }
      if (!isPngDataUri(data)) throw new Error("encode");
      onDone(data);
    } catch { toast(t("Не вдалося обробити зображення"), "bad"); onDone(null); }
  };
  return html`<div class="acc-crop">
    <div class="acc-crop-frame" style=${{ aspectRatio: "1 / 1", backgroundImage: `url(${state.current.url})`,
      backgroundSize: `${img.naturalWidth / side * 100}% ${img.naturalHeight / side * 100}%`,
      backgroundPosition: `${pos.x}% ${pos.y}%` }} aria-hidden="true"></div>
    <label class="acc-crop-pos">${L("Розташування", "Position")}
      <span>X</span><input type="range" min="0" max="100" value=${pos.x} onInput=${e => setPos(p => ({ ...p, x: Number(e.target.value) }))}/>
      <span>Y</span><input type="range" min="0" max="100" value=${pos.y} onInput=${e => setPos(p => ({ ...p, y: Number(e.target.value) }))}/>
    </label>
    <div class="row" style="justify-content:flex-end;gap:6px">
      <button type="button" class="btn sm ghost" onClick=${() => onDone(null)}>${t("Скасувати")}</button>
      <button type="button" class="btn sm accent" onClick=${build}>${t("Зберегти")}</button>
    </div>
  </div>`;
}

export function openAvatarFlow(onSaved) {
  const run = async () => {
    const file = await pickFile(AVATAR_TYPES.join(","));
    if (!file) return;
    if (!AVATAR_TYPES.includes(file.type)) { toast(t("Підтримуються PNG, JPEG або WebP"), "warn"); return; }
    if (file.size > AVATAR_MAX) { toast(t("Файл більший за 4 МБ"), "warn"); return; }
    openModal(() => html`<${AvatarCrop} file=${file} onDone=${async (data) => {
      closeModal();
      if (!data) return;
      if (!isPngDataUri(data)) { toast(t("Не вдалося обробити зображення"), "bad"); return; }
      if (await saveSetting(AVATAR_KEY, data)) {
        // Same prefs key the removal path clears, so both paths stay in sync.
        prefs.set("hub5:" + AVATAR_KEY, data);
        toast(t("Аватар оновлено"), "ok"); window.dispatchEvent(new Event("hub-account-avatar")); onSaved?.(data);
      }
    }}/>`);
  };
  run();
}

function statusOf(data){
 const cli=data.cli||{};
 if(data.loading&&!data.ts)return {cls:"",text:L("Перевіряємо стан входу…","Checking sign-in…")};
 if(data.cliError)return {cls:"warn",text:L("Не вдалося перевірити стан входу","Could not verify sign-in status")};
 if(cli.logged_in===true)return {cls:"ok",text:L("CLI підключено","CLI signed in")};
 if(cli.logged_in===false)return {cls:"warn",text:L("Вхід не виконано","Signed out")};
 return {cls:"",text:L("Стан входу невідомий","Sign-in status unknown")};
}
function useAvatar(){
 const [avatar,setAvatar]=useState(readAvatar);
 useEffect(()=>{const sync=()=>setAvatar(readAvatar());window.addEventListener("hub-account-avatar",sync);return()=>window.removeEventListener("hub-account-avatar",sync);},[]);
 return [avatar,setAvatar];
}
function AccountAction({icon,label,sub,more=false,onClick,disabled=false,selected=false}){
 return html`<button type="button" class=${cx("account-action menu-item",selected&&"checked",disabled&&"off")} disabled=${disabled} onClick=${onClick}>
  <${Icon} name=${icon} size=${16}/><span class="account-action-text"><b>${label}</b>${sub&&html`<small title=${sub}>${sub}</small>`}</span>
  ${selected?html`<${Icon} name="check" size=${15} class="account-selected"/>`:more?html`<${Icon} name="chevron-right" size=${14} class="muted"/>`:null}
 </button>`;
}
function AccountCard({close}){
 useLang();const data=useAccount(),status=statusOf(data),acc=data.account||{},signed=data.cli?.logged_in===true;
 const [avatar,setAvatar]=useAvatar(),[view,setView]=useState("main"),card=useRef(null);
 const [theme,setTheme]=useState(document.documentElement.dataset.themeMode||"light");
 useEffect(()=>{const sync=()=>setTheme(document.documentElement.dataset.themeMode||"light");window.addEventListener("hub-theme-mode",sync);return()=>window.removeEventListener("hub-theme-mode",sync);},[]);
 useEffect(()=>{if(view!=="main")card.current?.querySelector("button")?.focus({preventScroll:true});},[view]);
 const label=acc.email||acc.name||L("Акаунт","Account"),plan=acc.plan||"";
 const pickAvatar=()=>{close();openAvatarFlow(setAvatar)};
 const removeAvatar=async()=>{if(await saveSetting(AVATAR_KEY,"")){prefs.set("hub5:"+AVATAR_KEY,"");setAvatar("");window.dispatchEvent(new Event("hub-account-avatar"));}};
 const manage=url=>{close();window.open(url,"_blank","noopener")};
 const themeLabel=t((THEMES.find(x=>x.id===theme)||THEMES[0]).name);
 const langLabel=getLangMode()==="auto"?t("Авто"):LANG_NAME[getLangMode()]||getLangMode();
 const pickTheme=id=>{chooseTheme(id);close()};
 const pickLanguage=id=>{saveSetting("language",id,()=>setLanguage(id));close()};
 const back=()=>setView("main");
 const [signingOut,setSigningOut]=useState(false);
 const signOut=async()=>{
   if(signingOut||data.cli?.sdk_available!==true)return;
   if(!await confirmBox(L("Вийти з CodeBuddy CLI?","Sign out of CodeBuddy CLI?"),L("Вихід виконає офіційний CLI. Це також може вплинути на його інші сеанси.","The official CLI will sign out. This may affect its other sessions."),L("Вийти","Sign out"),true))return;
   setSigningOut(true);
   try{
     const r=await POST("/api/wb/cli/logout",{confirm:true},{quiet:true,timeout:35000});
     if(r?.ok&&r.state==="signed_out"){await loadAccount(data.legacy,true);close();
       toast(r.cache_cleared===false?L("Вихід виконано; оновіть стан CLI.","Signed out; refresh CLI status."):L("Вихід виконано","Signed out"),r.cache_cleared===false?"warn":"ok");}
     else toast(L("Не вдалося підтвердити вихід з CLI.","Could not confirm CLI sign-out."),"warn");
   }catch{toast(L("Не вдалося підтвердити вихід з CLI.","Could not confirm CLI sign-out."),"warn");}
   finally{setSigningOut(false);}
 };
 if(view==="theme"||view==="language")return html`<div class="account-card-body" ref=${card}>
  <${AccountAction} icon="chevron-left" label=${L("Акаунт","Account")} onClick=${back}/>
  <div class="account-card-group-title">${view==="theme"?L("Тема програми","App theme"):L("Мова інтерфейсу","Interface language")}</div>
  <div class="account-card-group">${view==="theme"?THEMES.map(th=>html`<${AccountAction} key=${th.id} icon=${th.id==="dark"||th.id==="graphite"?"moon":th.id==="system"?"monitor":"sun"} label=${t(th.name)} selected=${theme===th.id} onClick=${()=>pickTheme(th.id)}/>`):
      LANGS.map(l=>html`<${AccountAction} key=${l.id} icon="globe" label=${l.id==="auto"?t("Авто"):l.name} selected=${getLangMode()===l.id} onClick=${()=>pickLanguage(l.id)}/>`)}
  ${view==="theme"&&html`<${AccountAction} icon="refresh-cw" label=${L("Перемкнути світлу / темну","Switch light / dark")} onClick=${()=>pickTheme(nextThemeToggle())}/>`}
  </div></div>`;
 const hasCredits=typeof acc.credits==="number";
 const credits=hasCredits?new Intl.NumberFormat(getLang()==="en"?"en-US":"uk-UA",{maximumFractionDigits:2}).format(acc.credits):"";
 return html`<div class="account-card-body" ref=${card}>
   <div class="account-card-head">
     <button type="button" class="account-avatar-control" onClick=${pickAvatar} title=${L("Змінити аватар","Change avatar")} aria-label=${L("Змінити аватар","Change avatar")}>
       <${AvatarMark} src=${avatar} name=${acc.email||acc.name||""} size=${54}/><span class="account-avatar-edit"><${Icon} name="pencil" size=${12}/></span>
     </button>
     <b class="account-card-name" title=${label}>${label}</b><span class=${cx("acc-status",status.cls)} role="status">${status.text}</span>
     ${avatar&&html`<button class="account-avatar-remove" type="button" onClick=${removeAvatar}>${L("Прибрати аватар","Remove avatar")}</button>`}
   </div>
   ${signed&&(plan||hasCredits||acc.billing_url||acc.pricing_url)?html`<div class="account-balance" aria-label=${L("Підписка й кредити","Plan and credits")}>
     ${(plan||acc.billing_url)&&html`<div class="account-balance-row"><${Icon} name="tag" size=${15}/><div class="grow"><small>${L("Підписка","Plan")}</small>${plan&&html`<b>${plan}</b>`}</div>${acc.billing_url&&html`<button type="button" class="btn sm" onClick=${()=>manage(acc.billing_url)}>${L("Керувати","Manage plan")}</button>`}</div>`}
     ${(hasCredits||acc.pricing_url)&&html`<div class="account-balance-row"><${Icon} name="sparkles" size=${15}/><div class="grow"><small>${L("Залишок кредитів","Credits remaining")}</small>${hasCredits&&html`<b data-verified-credits="">${credits}</b>`}</div>${acc.pricing_url&&html`<button type="button" class="btn sm" onClick=${()=>manage(acc.pricing_url)}>${L("Купити","Buy credits")}</button>`}</div>`}
   </div>`:signed?html`<p class="account-card-note">${L("CLI не надав дані підписки та балансу.","The CLI has not provided plan or balance details.")}</p>`:html`<div class="account-card-group"><${AccountAction} icon="key-round" label=${L("Увійти в CodeBuddy CLI","Sign in to CodeBuddy CLI")} onClick=${()=>{close();wbLoginFlow()}}/></div>`}
   ${data.legacy&&(data.desktop?.email||data.desktop?.plan)&&html`<div class="account-card-note"><b>${L("Локальний знімок WorkBuddy","WorkBuddy desktop snapshot")}</b><span>${[data.desktop.email,data.desktop.plan].filter(Boolean).join(" · ")}</span><small>${L("Не підтверджує акаунт CLI","Not verified as the CLI account")}</small></div>`}
   <div class="account-card-group">
     <${AccountAction} icon="settings" label=${t("Налаштування")} onClick=${()=>{close();nav("/settings")}}/>
     <${AccountAction} icon="palette" label=${L("Вигляд","Appearance")} sub=${themeLabel} more onClick=${()=>setView("theme")}/>
     <${AccountAction} icon="globe" label=${L("Мова інтерфейсу","Language")} sub=${langLabel} more onClick=${()=>setView("language")}/>
     <${AccountAction} icon="download" label=${L("Перевірити оновлення","Check for updates")} sub=${L("Огляд випуску","Review release")} onClick=${()=>{close();reviewRelease()}}/>
   </div>
   ${signed&&data.cli?.sdk_available===true&&html`<div class="account-card-group"><${AccountAction} icon="log-out" label=${L("Вийти","Sign out")} disabled=${signingOut} onClick=${signOut}/></div>`}
   <small class="account-card-foot" title=${data.cli?.sdk_available===false?L("Офіційний SDK встановлюється окремо. Для виходу відкрийте CLI та введіть /logout.","The official SDK is installed separately. Open CLI and enter /logout to sign out."):""}>${data.cli?.sdk_available===false?L("Вхід і вихід: офіційний CLI · /logout","Sign-in and sign-out: official CLI · /logout"):L("Вхід і вихід керуються офіційним CLI.","Sign-in and sign-out are managed by the official CLI.")}</small>
 </div>`;
}
export function AccountPanel({collapsed}){
 useLang();const data=useAccount(),status=statusOf(data),[avatar]=useAvatar(),acc=data.account||{};
 const label=acc.email||acc.name||(data.cli?.logged_in===true?L("Вхід виконано","Signed in"):data.cli?.logged_in===false?L("Увійти","Sign in"):L("Акаунт","Account"));
 const description=L("Меню акаунта","Account menu")+" — "+label;
 const menu=e=>{
   onAccountOpen(data.legacy); // Only an explicit click may check the official CLI; no browser/model launch.
   openPop(e,({close})=>html`<${AccountCard} close=${close}/>`,{cls:"account-card-pop",above:true,preferAboveMin:180,maxHeight:580});
 };
 return html`<button type="button" class=${cx("acc-panel",collapsed&&"collapsed")} aria-haspopup="dialog" aria-expanded="false" aria-label=${description} onClick=${menu} data-account-footer="">
  <${AvatarMark} src=${avatar} name=${acc.email||acc.name||""} size=${26}/>
  ${!collapsed&&html`<span class="acc-panel-text"><span class="acc-name ellipsis">${label}</span></span>`}
 </button>`;
}

// Profile is a destination, not a copy of the account footer menu.
export function ProfileIdentity({active}){
 useLang();const data=useAccount(),cli=data.cli||{},a=data.account||{},status=statusOf(data),[avatar]=useAvatar(),[busy,working]=useState(false);
 useEffect(()=>{if(active)onAccountOpen(data.legacy)},[active]);
 const label=a.email||a.name||(cli.logged_in===true?L("Акаунт CodeBuddy","CodeBuddy account"):L("Локальний профіль","Local profile"));
 const missing=cli.found===false;
 async function change(){
  if(busy)return;if(missing){
   if(!data.legacy){return}
   if(!await confirmBox(L("Встановити офіційний CLI?","Install the official CLI?"),L("Hub завантажить офіційний клієнт CodeBuddy. Це не входить в акаунт.","Hub will download the official CodeBuddy client. This does not sign you in."),L("Встановити","Install")))return;
   working(true);try{const install=await POST("/api/wb/cli/install",{},{quiet:true,timeout:180000});if(install?.ok!==true)throw Error("unconfirmed");window.dispatchEvent(new Event("hub-wb-auth-changed"));toast(L("CLI підготовлено.","CLI prepared."),"ok")}
   catch{toast(L("CLI не вдалося встановити.","Could not install the CLI."),"warn")}finally{working(false)}return
  }
  if(cli.logged_in!==true){wbLoginFlow(()=>window.dispatchEvent(new Event("hub-wb-auth-changed")));return}
  if(!cli.sdk_available)return;
  if(!await confirmBox(L("Вийти з CodeBuddy CLI?","Sign out of CodeBuddy CLI?"),L("Це також може вплинути на інші сеанси цього CLI.","Other sessions using this CLI may also be affected."),L("Вийти","Sign out"),true))return;
  working(true);try{const r=await POST("/api/wb/cli/logout",{confirm:true},{quiet:true,timeout:30000});if(r?.ok!==true||r?.state!=="signed_out")throw Error("unconfirmed");window.dispatchEvent(new Event("hub-wb-auth-changed"))}
  catch{toast(L("Не вдалося підтвердити вихід.","Sign-out could not be confirmed."),"warn")}finally{working(false)}
 }
 return html`<div class="profile-summary"><div class="profile-portrait"><${AvatarMark} src=${avatar} name=${a.email||a.name||""} size=${50}/></div>
  <div class="grow"><div class="profile-name">${label}</div><div class="profile-status">${missing?L("CLI не встановлено","CLI is not installed"):status.text}</div>
  ${(a.plan||a.credits!=null)&&html`<div class="set-hint">${[a.plan,a.credits!=null?String(a.credits)+" "+L("кредитів","credits"):""].filter(Boolean).join(" · ")}</div>`}
  </div>${missing&&!data.legacy?html`<a class="prefs-command" href="https://www.codebuddy.ai/docs/cli/installation">${L("Як встановити CLI","How to install CLI")}</a>`:(cli.logged_in!==true||cli.sdk_available===true)&&html`<button type="button" class="prefs-command" disabled=${busy||!!data.loading} onClick=${change}>${missing?L("Встановити CLI…","Install CLI…"):cli.logged_in===true?L("Вийти","Sign out"):L("Увійти","Sign in")}</button>`}</div>`
}
