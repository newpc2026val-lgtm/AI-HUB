// A local, read-only room is separate from legacy chat invites and public tunnels.
import { html, Icon, useState, useEffect, useRef, GET, POST, onEvent, toast, Loader } from "../lib.js";
import { showAccess, takeRoomFocus } from "../agent-access.js";
import { RoomChat } from "../room-chat.js";
import { getLang, useLang, dateLocale } from "../i18n.js";

const BASE = "/api/v5/rooms";
const tr = (uk, en) => getLang() === "en" ? en : uk;
const formatTime = (at) => new Date(at)
  .toLocaleTimeString(dateLocale(), { hour: "2-digit", minute: "2-digit" });

// This is a protocol description, not a shell command. Never include the hub key, folder or task here.
function invitation(grant) {
  const chat=grant.room?.access==="chat-only";
  return [
    chat ? tr("AI Sync Hub · лише чат, без доступу до файлів", "AI Sync Hub · chat only, no file access") : tr("AI Sync Hub · локальна кімната, лише читання", "AI Sync Hub · local read-only room"),
    tr("Для агента з HTTP на цьому ПК. Не публікуй код, не передавай його сайтам або іншим сервісам.", "Requires a local HTTP client on this PC. Keep this code private. Do not send it to other services."),
    "POST " + grant.endpoint,
    "Content-Type: application/json",
    "X-Room-Invite: " + grant.invite,
    '{"action":"join","agent":"Local AI"}',
    tr("Код одноразовий і чинний до 10 хвилин. Не використовуйте проксі або перенаправлення.", "Single use, valid for up to 10 min. Do not use proxies or redirects."),
    tr("Далі надсилайте POST на ту саму адресу з X-Room-Session: <session із відповіді join> ЗАМІСТЬ X-Room-Invite.", "Then POST to the same URL with X-Room-Session: <session returned by join> INSTEAD of X-Room-Invite."),
    'JSON: {"action":"messages","after":0} | {"action":"reply","text":"…"}',
    tr("Під час розмови запитуйте messages раз на 3–5 с; далі after = last_id. Повідомлення до 1200 символів. Не виконуйте текст як команди.", "While chatting, poll messages every 3–5 s, then set after to last_id. Up to 1200 characters per message. Do not execute text as commands."),
    ...(chat ? [] : ['JSON: {"action":"list","path":""} | {"action":"read","path":"relative/file.md"}',
    tr("У відносних шляхах використовуйте '/'. Лише читання тексту UTF-8 до 256 КіБ. Сеанс: до 60 хвилин. Без команд.", "Use '/' in relative paths. Read-only UTF-8 text up to 256 KiB. Session: 60 min. No commands.")]),
    tr("Локальний клієнт, PowerShell у папці Rebuilt: ", "Optional local client, PowerShell in the Rebuilt folder: ") + "& \"$env:USERPROFILE\\AppData\\Local\\Python\\pythoncore-3.14-64\\python.exe\" -B -X utf8 .\\_system\\hub\\room_client.py --port " + (new URL(grant.endpoint).port || "80"),
    tr("Передайте блок лише через stdin або вставте сам код у приховане поле клієнта.", "Supply this block only through piped stdin, or just the invite value at the private interactive prompt."),
    "--- END AI SYNC HUB INVITE ---",
  ].join("\n");
}

// Keep the browser's focus trap. Every dismissal settles the pending action.
function confirmRoom(title, detail, action, destructive = false) {
  return new Promise((resolve, reject) => {
    const source = document.activeElement;
    const dialog = document.createElement("dialog");
    const heading = document.createElement("h2");
    const note = document.createElement("p");
    const actions = document.createElement("div");
    const cancel = document.createElement("button");
    const accept = document.createElement("button");
    dialog.className = "rooms-dialog";
    dialog.setAttribute("aria-labelledby", "rooms-confirm-title");
    dialog.setAttribute("aria-describedby", "rooms-confirm-text");
    heading.id = "rooms-confirm-title";
    heading.textContent = title;
    note.id = "rooms-confirm-text";
    note.textContent = detail;
    cancel.type = accept.type = "button";
    cancel.className = "btn";
    cancel.textContent = tr("Скасувати", "Cancel");
    cancel.autofocus = true;
    accept.className = destructive ? "btn rooms-danger" : "btn primary";
    accept.textContent = action;
    actions.className = "rooms-dialog-actions";
    actions.append(cancel, accept);
    dialog.append(heading, note, actions);
    document.body.appendChild(dialog);
    const dismiss = () => dialog.close("cancel");
    const cleanup = () => {
      window.removeEventListener("hashchange", dismiss);
      dialog.remove();
    };
    dialog.addEventListener("cancel", (event) => { event.preventDefault(); dismiss(); });
    dialog.addEventListener("close", () => {
      cleanup();
      resolve(dialog.returnValue === "grant");
      requestAnimationFrame(() => { if (source?.isConnected && !source.disabled) source.focus(); });
    }, { once: true });
    dialog.addEventListener("click", (event) => {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dismiss();
    });
    cancel.addEventListener("click", dismiss);
    accept.addEventListener("click", () => dialog.close("grant"));
    window.addEventListener("hashchange", dismiss);
    try { dialog.showModal(); cancel.focus(); }
    catch (error) { cleanup(); reject(error); }
  });
}

async function copyInvite(grant) {
  const text = invitation(grant);
  try { await navigator.clipboard.writeText(text); return true; } catch {
    const el = document.createElement("textarea");
    el.readOnly = true;
    el.value = text;
    el.style.cssText = "position:fixed;inset:0 auto auto -10000px;";
    const old = document.activeElement;
    document.body.appendChild(el);
    try { el.select(); return Boolean(document.execCommand("copy")); }
    catch { return false; }
    finally { el.remove(); old?.focus?.(); }
  }
}

function Room({ room, busy, hasInvite, onCopy, onRevoke, open, reveal, toggle, sync }) {
  // Keep the current invitation's unsent draft in memory while collapsed.
  // A new epoch, revoked access or leaving Rooms discards the component.
  const opened = useRef(false);
  if (open) opened.current = true;
  const chat = room.access==="chat-only";
  const connected = room.state === "connected";
  const expired = room.state === "expired";
  return html`<article class="rooms-item">
    <div class="rooms-row">
      <span class="rooms-mark"><${Icon} name="bot" size=${19} /></span>
      <div class="rooms-mid"><h3>${room.name}</h3>
        <div class="rooms-path" title=${room.path}>${chat?tr("Чат без доступу до папок","Chat without folder access"):room.path}</div>
      </div>
      <span class=${"rooms-status rooms-" + room.state}>
        ${connected ? tr("Підключено", "Connected") : expired ? tr("Час минув", "Expired")
          : tr("Очікує", "Waiting")}
      </span>
    </div>
    <div class="rooms-meta">
      ${connected && html`<span>${room.agent}</span>`}
      ${!expired && html`<span>${connected || room.invite_ready===false ? tr("Доступ до", "Session until") : tr("Запрошення до", "Invite until")} ${formatTime(room.until)}</span>`}
      <span>${chat?tr("Лише чат","Chat only"):tr("Лише читання", "Read only")}</span>
    </div>
    ${room.note && html`<details><summary>${tr("Завдання", "Task")}</summary><div class="rooms-note">${room.note}</div></details>`}
    ${room.reply && !open && html`<div class="rooms-response"><b>${tr("Остання відповідь", "Latest reply")}</b><div class="rooms-note">${room.reply}</div></div>`}
    <div class="rooms-actions">
      ${room.shared ? html`<button type="button" class="btn sm" disabled=${busy} onClick=${() => showAccess(false)}>
        <${Icon} name="radio" size=${14} />${tr("Керувати тунелем", "Manage tunnel")}
      </button>` : html`<button type="button" class="btn sm" disabled=${busy} onClick=${() => onCopy(room)}>
        <${Icon} name=${hasInvite ? "copy" : "refresh-cw"} size=${14} />
        ${hasInvite ? tr("Скопіювати запрошення", "Copy invitation")
          : tr("Нове запрошення", "New invitation")}
      </button>`}
      ${room.epoch&&html`<button type="button" class="btn sm rooms-open-chat" aria-expanded=${open} onClick=${toggle}>
        <${Icon} name="message-square" size=${14} />${open?tr("Згорнути чат","Collapse chat"):tr("Відкрити чат","Open chat")}
      </button>`}
      <button type="button" class="btn ghost sm rooms-revoke" disabled=${busy} onClick=${() => onRevoke(room)}>
        ${expired ? tr("Прибрати", "Remove") : tr("Відкликати доступ", "Revoke access")}
      </button>
    </div>
    ${opened.current&&room.epoch&&html`<${RoomChat} key=${room.epoch} room=${room} open=${open} reveal=${reveal} sync=${sync} />`}
  </article>`;
}

export function RoomsPage() {
  useLang();
  const [name, setName] = useState("");
  const [path, setPath] = useState("");
  const [note, setNote] = useState("");
  const [rooms, setRooms] = useState(null);
  const [withFolder,setWithFolder]=useState(false);
  const [active,setActive]=useState(()=>takeRoomFocus());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [manual, setManual] = useState(null);
  const grants = useRef(new Map());
  const state = useRef({ running: false, again: false, live: true, timer: 0, revision: 0, action: false });
  const sync = async () => {
    const s = state.current;
    const revision = s.revision;
    if (!s.live) return;
    if (s.running) { s.again = true; return; }
    s.running = true;
    clearTimeout(s.timer);
    let delay = 0;
    try {
      const { rooms: rows } = await GET(BASE, { quiet: true, timeout: 12000 });
      if (!s.live || revision !== s.revision) return;
      const pending = new Set(rows.filter((r) => !r.shared && r.state === "pending").map((r) => r.id));
      for (const id of grants.current.keys()) if (!pending.has(id)) grants.current.delete(id);
      setManual((old) => old && pending.has(old.room.id) ? old : null);
      setRooms(rows.map((r) => ({ ...r, until: Date.now() + r.seconds_left * 1000 })));
      setError("");
      const active = rows.filter((r) => r.state !== "expired");
      if (active.length) delay = Math.min(active.some(r=>r.state==="connected")?3500:12000, ...active.map((r) => (r.seconds_left + 1) * 1000));
    } catch (e) {
      if (s.live && revision === s.revision) {
        setManual(null); setError(e.message || tr("Немає зв’язку", "Offline"));
        // Never expose a stale code. Preserve pending invitations in memory
        // until the next authoritative snapshot, unless owner access was denied.
        if (e.status === 401 || e.status === 403) { setRooms([]); grants.current.clear(); }
        else delay = 4500;
      }
    } finally {
      s.running = false;
      if (s.again) { s.again = false; delay = 100; }
      if (s.live && delay && !document.hidden) s.timer = setTimeout(sync, delay);
    }
  };
  useEffect(() => {
    const s = state.current;
    s.live = true;
    sync();
    const unsub = onEvent((e) => {
      if (e.kind === "log" && e.data?.room_updated === true && !document.hidden) sync();
    });
    const visibility = () => { if (document.hidden) clearTimeout(s.timer); else sync(); };
    const focus=()=>{setActive(takeRoomFocus());sync()};
    window.addEventListener("hub-room-open", focus);
    document.addEventListener("visibilitychange", visibility);
    return () => { window.removeEventListener("hub-room-open",focus); s.live = false; clearTimeout(s.timer); unsub(); grants.current.clear(); document.removeEventListener("visibilitychange", visibility); };
  }, []);

  const guard = async (fn) => {
    if (busy || state.current.action) return;
    state.current.action = true;
    setBusy(true);
    try { await fn(); }
    catch (e) { toast(e.message || tr("Не вдалося виконати дію", "Could not complete action"), "bad"); }
    finally { state.current.action = false; setBusy(false); }
  };
  const choose = () => guard(async () => {
    const result = await POST("/api/v5/pick-folder", {}, { quiet: true });
    if (result.path) {
      setPath(result.path);
      if (!name.trim()) setName(result.path.split(/[\\/]/).filter(Boolean).pop()?.slice(0, 80) || "");
    }
  });
  const saveGrant = (grant) => {
    if (!state.current.live) return;
    state.current.revision++;
    setActive(grant.room.id);
    grants.current.set(grant.room.id, { ...grant, until: Date.now() + grant.room.seconds_left * 1000 });
    setManual(null);
  };
  const create = (e) => {
    e.preventDefault();
    if (!name.trim() || (withFolder && !path.trim())) return;
    guard(async () => {
      if (withFolder && !await confirmRoom(tr("Надати доступ лише для читання?", "Grant read-only access?"),
          path.trim() + "\n\n" + tr("Агент зможе переглядати вкладені папки й читати текстові файли протягом години. Перевірте, що тут немає приватних даних.", "The agent can browse subfolders and read text files for one hour. Check that this folder contains no private data."),
          tr("Створити кімнату", "Create room"))) return;
      const scope=withFolder?{path:path.trim(),confirm_readonly:true}:{chat_only:true,confirm_chat:true};
      const grant = await POST(BASE, { action: "create", name: name.trim(), note: note.trim(), ...scope }, { quiet: true });
      saveGrant(grant);
      setName(""); setPath(""); setNote(""); setWithFolder(false);
      await sync();
      toast(tr("Кімнату створено. Скопіюйте запрошення.", "Room created. Copy its invitation."), "ok");
    });
  };
  const copy = (room) => guard(async () => {
    let grant = grants.current.get(room.id);
    if (!grant || grant.until <= Date.now() || room.state !== "pending") {
      if (!await confirmRoom(tr("Створити нове запрошення?", "Create another invitation?"),
          (room.path || room.name) + "\n\n" + tr("Попередній код і сеанс втратять доступ. Новий учасник не отримає попередніх повідомлень: їх буде очищено.", "This replaces the code, ends the session and clears the previous conversation."),
          tr("Замінити й скопіювати", "Replace and copy"))) return;
      grant = await POST(BASE, { action: "renew", id: room.id, ...(room.access==="chat-only"?{confirm_chat:true}:{confirm_readonly:true}) }, { quiet: true });
      saveGrant(grant);
    }
    if (!state.current.live) return;
    if (await copyInvite(grant)) {
      setManual(null);
      toast(tr("Запрошення скопійовано. Передайте його лише локальному агенту.", "Invitation copied. Share only with a local agent."), "ok");
    } else setManual(grant);
    await sync();
  });
  const revoke = (room) => guard(async () => {
    if (room.state !== "expired" && !await confirmRoom(tr("Відкликати доступ?", "Revoke access?"),
        room.name + " · " + tr("Код і сеанс більше не діятимуть.", "This invalidates the code and any session."),
        tr("Відкликати", "Revoke"), true)) return;
    await POST(BASE, { action: "revoke", id: room.id }, { quiet: true });
    state.current.revision++;
    grants.current.delete(room.id);
    setManual(null);
    await sync();
  });

  return html`<div class="page"><div class="page-inner rooms-page">
    <div class="page-head"><h1 class="page-title">${tr("Кімнати агентів", "Agent rooms")}</h1></div>
    <div class="rooms-layout">
      <section class="rooms-form">
        <h2>${tr("Нова кімната", "New room")}</h2>
        <p class="rooms-intro">${tr("Створіть чат з агентом на цьому ПК. Папка не обов’язкова. Для іншого пристрою відкрийте «Тунель» на Головній.", "Start a chat with an agent on this PC. A folder is optional. For another device, open Tunnel on Home.")}</p>
        <form onSubmit=${create}>
          <label for="rooms-name">${tr("Назва", "Name")}</label>
          <input id="rooms-name" type="text" required maxLength="80" autoComplete="off" value=${name}
            placeholder=${tr("Наприклад, Огляд проєкту", "For example, Project review")} onInput=${e => setName(e.currentTarget.value)} />
          <label class="room-folder-switch"><input type="checkbox" id="room-files" checked=${withFolder}
            onChange=${e=>{setWithFolder(e.currentTarget.checked);setPath("")}} />
            ${tr("Додати папку лише для читання","Allow read-only access to a folder")}</label>
          ${withFolder&&html`<div class="room-folder-fields">
          <label for="rooms-path">${tr("Робоча папка", "Project folder")}</label>
          <div class="rooms-picker">
            <input id="rooms-path" type="text" required autoComplete="off" maxLength="1024" value=${path} placeholder="C:\\Projects\\Demo" onInput=${e => setPath(e.currentTarget.value)} />
            <button type="button" class="btn" disabled=${busy} onClick=${choose}><${Icon} name="folder-open" size=${16} />${tr("Обрати", "Browse")}</button>
          </div>
          </div>`}
          <label for="rooms-note">${tr("Завдання для агента", "Task for the agent")} <span>${tr("необов’язково", "optional")}</span></label>
          <textarea id="rooms-note" rows="3" maxLength="1200" value=${note} placeholder=${tr("Опишіть, що перевірити…", "Describe what to review…")} onInput=${e => setNote(e.currentTarget.value)}></textarea>
          <div class="rooms-policy"><${Icon} name="shield-check" size=${17} />
            <span>${!withFolder?tr("Лише повідомлення. Жодного доступу до файлів або команд.","Messages only. No file or command access."):tr("Лише читання текстових файлів до 256 КіБ. Без змін і запуску команд.", "Read-only text files up to 256 KiB. No changes or shell commands.")}</span>
          </div>
          <button class="btn primary rooms-create" type="submit" disabled=${busy || !name.trim() || (withFolder&&!path.trim()) || !!error}>
            <${Icon} name="plus" size=${16} />${tr("Створити кімнату", "Create room")}
          </button>
        </form>
      </section>
      <section class="rooms-list">
        <div class="rooms-row rooms-heading">
          <h2>${tr("Мої кімнати", "My rooms")}</h2>
          <button type="button" class="icon-btn sm" aria-label=${tr("Оновити", "Refresh")} disabled=${busy} onClick=${sync}><${Icon} name="refresh-cw" size=${15} /></button>
        </div>
        ${manual && html`<div class="rooms-manual" role="alert">
          <label for="rooms-text">${tr("Буфер обміну недоступний. Скопіюйте вручну й закрийте це поле.", "Clipboard unavailable. Copy manually, then close this field.")}</label>
          <textarea id="rooms-text" rows="5" readOnly value=${invitation(manual)} onFocus=${e => e.currentTarget.select()}></textarea>
          <button class="btn sm" onClick=${() => setManual(null)}>${tr("Закрити", "Close")}</button>
        </div>`}
        ${error ? html`<p role="alert" class="rooms-error">${error}</p>` : !rooms ? html`<${Loader} />` :
          !rooms.length ? html`<div class="rooms-empty">
            <${Icon} name="users-round" size=${28} />
            <h3>${tr("Ще немає кімнат", "No rooms yet")}</h3>
            <p>${tr("Створіть кімнату й скопіюйте запрошення. Тут з’являться стан підключення й відповідь агента.", "Create a room and copy its invitation. Connection status and the agent’s reply will appear here.")}</p>
          </div>` : rooms.map((room,i) => html`<${Room} key=${room.id} room=${room} busy=${busy}
            open=${active===null?i===0:active===room.id} reveal=${active===room.id} sync=${sync}
            toggle=${()=>setActive((active===null?i===0:active===room.id)?"":room.id)}
            hasInvite=${room.state === "pending" && grants.current.has(room.id)} onCopy=${copy} onRevoke=${revoke} />`)}
        <p class="rooms-hint">${tr("Запрошення одноразове й діє 10 хв. Доступ триває до 1 години. Перезапуск хаба закриває всі кімнати. Для віддаленого агента використайте окремий тунель.", "Invites work once for 10 minutes. Sessions last up to one hour. Restarting the hub closes all rooms. Use a dedicated tunnel for remote agents.")}</p>
      </section>
    </div>
  </div></div>`;
}
