import {html, Icon, useState, useRef} from "./lib.js";
import {getLang} from "./i18n.js";

const tr=(uk,en)=>getLang()==="en"?en:uk;
const managedHost=/^https:\/\/(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/i;
const localHost=/^https:\/\/(?!admin\.|www\.|api\.|blog\.|docs\.|ssh\.)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.){1,2}(?:lhr\.life|lhr\.rocks|localhost\.run)$/;
const bookHost=/^https:\/\/(?:extendsclass\.com\/api\/json-storage|json\.extendsclass\.com)\/bin\/[a-zA-Z0-9_-]{5,64}$/;

export function startupURL(info) {
  if(info?.state!=="online")return "";
  if(info.provider==="managed" && info.startup_room && managedHost.test(info.url))return info.url;
  if(info.provider==="localhost.run" && info.startup_room && localHost.test(info.url))return info.url;
  return /^https:\/\/[a-z0-9]+(?:-[a-z0-9]+)*\.trycloudflare\.com$/.test(info.url)?info.url:"";
}
// A configured directory may still be copied when the provider is offline.
// It must never be represented as published or included in a new invitation.
export function savedDirectory(plan) {
  return plan?.enabled && plan.mode==="localhost.run" && !plan.blocked &&
    bookHost.test(plan?.directory) ? plan.directory : "";
}
export function registryURL(info) {
  return info?.provider==="localhost.run" && info.registry_state==="verified" &&
    bookHost.test(info.registry_url) && startupURL(info) ? info.registry_url : "";
}

export function connectionNote(info,plan) {
  const failure = plan?.failure || info?.registry_state;
  switch(failure) {
    case "missing-ssh":return tr("Немає системного клієнта OpenSSH.","Windows OpenSSH Client is missing.");
    case "ssh-identity":return tr("Не підтверджено сервер localhost.run. Тунель не відкрито.","Could not verify localhost.run. No tunnel was opened.");
    case "ssh-client":return tr("Не вдалося запустити системний OpenSSH.","Windows OpenSSH could not start.");
    case "ssh-dns":return tr("Адресу localhost.run не знайдено.","Could not resolve localhost.run.");
    case "ssh-exchange":return tr("OpenSSH не погодив шифрування із сервером.","OpenSSH could not negotiate encryption.");
    case "ssh-refused":return tr("Сервер відхилив SSH-з’єднання.","The server refused the SSH connection.");
    case "ssh-health":return tr("Адреса отримана, але зовнішня HTTPS-перевірка кімнати не пройшла.","An address was issued, but the room failed its external HTTPS check.");
    case "ssh-offline":case "ssh-failed":return tr("Не вдалося отримати адресу localhost.run.","Could not get a localhost.run address.");
    case "locked":return tr("Відновіть доступ у налаштуваннях.","Resume access in Settings.");
    case "legacy-inactive":return tr("Попередній тунель вимкнено. Виберіть «Налаштувати тунель», щоб перейти на localhost.run.","Previous tunnel disabled. Choose “Set up tunnel” to switch to localhost.run.");
    case "invalid-settings":return tr("Параметри пошкоджені. Налаштуйте тунель знову.","Invalid settings. Set up the tunnel again.");
    case "listener":case "missing-client":case "quick-failed":case "start-failed":return tr("Тунель недоступний. Спробуйте ще раз.","Tunnel unavailable. Try again.");
    case "address-changed":return tr("Адреса змінилася. Запустіть тунель знову.","The address changed. Start the tunnel again.");
    case "transport-closed":return tr("З’єднання розірвано. Спробуйте ще раз.","Disconnected. Try again.");
    case "room-expired":return tr("Час чату минув. Потрібне нове запрошення.","This chat has expired. A new invitation is needed.");
    case "directory-missing":return tr("Довідника за цією адресою не знайдено.","No directory was found at this URL.");
    case "directory-quota":return tr("Ліміт ExtendsClass вичерпано. Оновіть пізніше.","ExtendsClass quota reached. Retry later.");
    case "directory-format":return tr("Довідник не прийняв оновлення JSON.","The directory rejected this JSON update.");
    case "pending":return tr("Оновлюю довідник…","Updating directory…");
    case "directory-invalid":return tr("Перевірте формат довідника.","Check the directory format.");
    case "directory-storage":return tr("Ключ недоступний у цьому профілі Windows.","Key unavailable for this Windows account.");
    case "directory-conflict":return tr("Поле ai_sync_room зайняте. Нічого не змінено.","The ai_sync_room field is in use. Nothing was changed.");
    case "directory-private":return tr("Приватний довідник не підходить. Надішліть пряме запрошення.","Private directory. Send a direct invitation instead.");
    case "directory-denied":return tr("Немає прав запису в довідник. Доступне пряме запрошення.","Directory write denied. Direct invitations still work.");
    case "directory-failed":case "directory-readback":return tr("Не підтверджено оновлення довідника. Доступне пряме запрошення.","Directory update unconfirmed. Direct invitations still work.");
    default:return "";
  }
}




export function StartupSettings({plan, info, busy, configure, directoryPage=false}) {
  const [publish,setPublish]=useState(directoryPage);
  const [editing,setEditing]=useState(false);
  const [address,setAddress]=useState(plan?.directory || plan?.suggested_directory || "");
  const [validWriter,setValidWriter]=useState(false);
  const writer=useRef(null);
  if(!plan)return null;
  const off=info?.state==="off", live=info?.state==="online";
  const linked=!!plan.directory;
  const valid=!publish||(bookHost.test(address)&&validWriter);
  const locked=busy || plan.blocked || plan.starting || plan.reconnecting || info?.refreshing || info?.state==="pending";
  const canLink=plan.enabled && plan.mode==="localhost.run";
  const reset=()=>{
    if(writer.current)writer.current.value="";
    setValidWriter(false);
  };
  const save=async()=>{
    if(!valid||locked||(!plan.enabled && !off))return;
    const body=plan.enabled?{action:"directory",directory_id:plan.directory_id}:
      {action:"enable",mode:"localhost.run",confirm_localhost:true,confirm_startup_chat:true};
    if(publish) {
      if(!writer.current?.value)return;
      Object.assign(body,{directory:address,security_key:writer.current.value,confirm_directory:true});
      reset();
    }
    try {
      if(await configure(body))setEditing(false);
    } finally {delete body.security_key}
  };
  const fields=html`<div class="room-directory-fields">
    <label>${tr("Адреса довідника","Directory URL")}
      <input class="room-directory-url" type="url" inputmode="url" placeholder="https://extendsclass.com/api/json-storage/bin/…" maxLength="120"
        disabled=${locked||linked&&editing} autoComplete="off" spellCheck="false" value=${address} onInput=${e=>setAddress(e.currentTarget.value.trim())} />
    </label>
    <label>Security-key
      <input class="room-directory-key" type="password" placeholder=${tr("Ключ запису довідника","Directory write key")} ref=${writer} disabled=${locked} autoComplete="new-password" spellCheck="false" maxLength="256"
        onInput=${e=>setValidWriter(/^[!-~]{1,256}$/.test(e.currentTarget.value))} />
    </label>
    <small>${tr("Власний довідник із публічним читанням. Windows захистить ключ запису. Публікується лише зашифрована адреса, не код запрошення.","Use a public-read directory you own. Windows protects the write key. Only encrypted address data is published, never the invitation code.")}</small>
  </div>`;
  const provider=plan.mode==="managed"?plan.origin:plan.mode==="localhost.run"?"localhost.run":tr("Попередній провайдер","Previous provider");
  if(plan.blocked)return html`<div class="room-startup"><p role="status">${tr("Цей запуск лише локальний. Для тунелю відкрийте Hub без параметра --no-tunnel.","Local-only launch. To use a tunnel, open Hub without --no-tunnel.")}</p></div>`;
  if(plan.enabled && directoryPage)return html`<div class="room-startup">
    ${!canLink?html`<p>${tr("Довідник доступний для localhost.run.","The directory works with localhost.run.")}</p>`:
      html`<div class="room-start-form">
        ${linked&&!editing ? html`
          <strong>${tr("Оновлення з Hub","Updates with Hub")}</strong>
          <code class="room-registry-address">${plan.directory}</code>
          <small>${registryURL(info)?tr("Адресу підтверджено. Hub оновлює її кожні 10 хвилин.","Address verified. Hub refreshes it every 10 minutes."):live?tr("Оновлення ще не підтверджено.","The update is not confirmed yet."):tr("Запис оновиться, коли тунель отримає адресу.","The entry updates once the tunnel has a URL.")}</small>
          <div class="gateway-actions">
            <button type="button" class="btn sm room-directory-edit" disabled=${locked||info?.registry_state==="pending"} onClick=${()=>{setAddress(plan.directory);setEditing(true)}}>${tr("Змінити ключ","Change key")}</button>
            <button type="button" class="btn sm room-directory-unlink" disabled=${locked||info?.registry_state==="pending"} onClick=${()=>configure({action:"unlink-directory",directory_id:plan.directory_id})}>${tr("Від’єднати довідник","Unlink directory")}</button>
          </div>`:html`
          ${fields}
          <button type="button" class="btn primary room-directory-save" disabled=${locked||!valid||!publish||linked&&address!==plan.directory} onClick=${save}>
            ${live?tr("Оновити зараз і при запуску","Update now and on launch"):tr("Оновлювати при запуску","Update on launch")}</button>
          ${editing&&html`<button type="button" class="btn sm" disabled=${busy} onClick=${()=>{reset();setEditing(false)}}>${tr("Скасувати","Cancel")}</button>`}
        `}
      </div>`}
  </div>`;
  if(plan.enabled)return html`<div class="room-startup"><div class="room-start-enabled">
    <div class="connection-provider"><span class="connection-orb"><${Icon} name="radio" size=${16}/></span>
      <div><strong>${provider}</strong><small>${tr("Автозапуск із Hub","Starts with Hub")}</small></div>
    </div>
    ${off&&html`<button class="btn primary sm room-start-retry" disabled=${locked} onClick=${()=>configure({action:"retry"})}>${tr("Запустити зараз","Start now")}</button>`}
    <button type="button" class="btn sm room-start-disable" disabled=${busy} onClick=${()=>configure({action:"disable"})}>${tr("Зупинити й вимкнути автозапуск","Stop and disable automatic startup")}</button>
  </div></div>`;
  if(!off)return null;
  return html`<div class="room-startup"><div class="room-start-form">
    <div class="connection-provider"><span class="connection-orb"><${Icon} name="radio" size=${16}/></span>
      <div><strong>localhost.run</strong><small>${tr("Нова HTTPS-адреса з кожним запуском","A new HTTPS address on every launch")}</small></div>
    </div>
    <p>${tr("Тунель для одного чату через localhost.run, до 60 хв. Без доступу до ПК. Якщо з’єднання обірветься, Hub спробує відновити той самий чат до закінчення його строку.","One chat through localhost.run for up to 60 minutes. No PC access. If disconnected, Hub tries to reconnect the same chat before its lease expires.")}</p>
    ${!directoryPage&&html`<label class="room-check"><input class="room-directory-switch" type="checkbox" checked=${publish} disabled=${locked} onChange=${e=>{setPublish(e.currentTarget.checked);reset()}}/>
      <span>${tr("Оновлювати довідник ExtendsClass","Update my ExtendsClass directory")}</span>
    </label>`}
    ${publish&&fields}
    <button type="button" class="btn primary room-start-enable" disabled=${locked||!valid} onClick=${save}>
      <${Icon} name="radio" size=${15}/>${publish?tr("Запускати з Hub та оновлювати довідник","Start with Hub and update directory"):tr("Запустити зараз і разом із Hub","Start now and with Hub")}
    </button>
  </div></div>`;
}

export function StartupInvite({info, grant, control, busy, go, inline=false}) {
  const [value,setValue]=useState("");
  if(!info?.startup_room || !startupURL(info))return null;
  if(info.verification==="origin-pending")return html`<div class="room-proof">
    <strong>${tr("Підтвердьте власну адресу","Verify your own host")}</strong>
    <p>${tr("Скопіюйте адресу довідника й відкрийте її у браузері. Перевірте домен: не використовуйте перенаправлення. Вставте setup_check з цієї сторінки. Без перевірки запрошення немає.","Copy the directory URL and open it in your browser. Check the hostname; do not follow redirects. Enter setup_check from that page. No invitation is issued until verified.")}</p>
    <input class="room-proof-value" autocomplete="off" placeholder="setup_check" aria-label="setup_check" maxLength="16" value=${value} onInput=${e=>setValue(e.currentTarget.value.trim())} />
    <button type="button" class="btn primary sm room-verify" disabled=${busy||!/^[a-f0-9]{16}$/.test(value)} onClick=${()=>control("verify",{id:info.id,setup_check:value})}>${tr("Підтвердити адресу","Verify host")}</button>
  </div>`;
  const replace=!!info.invite_ready;
  if(inline && grant && info.verification==="address-only")return null;
  return html`<div class="room-start-invite">
    ${!grant && info.verification!=="joined" && html`
      ${replace&&html`<small>${tr("Новий код скасує попередній і очистить очікувані повідомлення.","A new code invalidates the old one and clears pending messages.")}</small>`}
      <button type="button" class="btn primary sm room-issue" disabled=${busy} onClick=${()=>control("issue",{id:info.id,epoch:info.epoch,replace})}>
        <${Icon} name="copy" size=${13}/>${replace?tr("Замінити код і скопіювати","Replace code and copy"):tr("Скопіювати запрошення","Copy invitation")}</button>`}
    ${(!inline || info.verification==="joined") && html`<button type="button" class="btn sm room-open-active" disabled=${busy} onClick=${go}>${tr("Відкрити чат","Open chat")}</button>`}
  </div>`;
}
