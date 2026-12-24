// Plain-text room transcript. Do not render remote HTML, links, markdown or actions.
import {html, Icon, useEffect, useLayoutEffect, useState, useRef, POST} from "./lib.js";
import {getLang, dateLocale} from "./i18n.js";

const base="/api/v5/rooms";
const tr=(uk,en)=>getLang()==="en"?en:uk;
const nonce=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)), v=>v.toString(16).padStart(2,"0")).join("");

export function RoomChat({room, sync, open=true, reveal=false}) {
  const [rows,setRows]=useState([]);
  const [draft,setDraft]=useState("");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [trimmed,setTrimmed]=useState(false);
  const [version,setVersion]=useState(0);
  const state=useRef({live:true,sending:false,marker:null,follow:true});
  const feed=useRef(null), input=useRef(null);
  const canSend=room.state==="connected" || (room.state==="pending" && room.invite_ready);
  const identity={id:room.id,epoch:room.epoch};
  useEffect(()=>{const s=state.current; s.live=true;return ()=>{s.live=false}},[]);
  useEffect(()=>{
    if(!open){setRows([]);return}
    let cancelled=false;
    const fetchMessages=async()=>{
      try {
        const data=await POST(base,{...identity,action:"messages",after:0},{quiet:true,timeout:7000});
        if(cancelled || data.epoch!==room.epoch)return;
        setRows(data.messages || []);setTrimmed(!!data.truncated);
      } catch (e) {
        if(cancelled)return;
        if(e.status===401||e.status===403)setRows([]);
        setError(e.message||tr("Не вдалося оновити чат.","Could not refresh the chat."));
      }
    };
    fetchMessages();
    return ()=>{cancelled=true};
  },[open,room.id,room.epoch,room.last_id,version]);
  useLayoutEffect(()=>{
    // A room opened by the owner should accept typing on its first painted frame.
    // Passive polling and message updates must not steal focus or scroll the page.
    if(!open||!reveal)return;
    const target=input.current||feed.current;
    const page=target?.closest(".page"), item=target?.closest(".rooms-item");
    if(!page||!item||!target.isConnected)return;
    const active=document.activeElement;
    if(active&&active!==document.body&&active!==target&&
       !active.matches(".rooms-create,.rooms-open-chat,#rooms-name"))return;
    if(input.current)target.focus({preventScroll:true});
    const area=page.getBoundingClientRect();
    const region=target.closest(".room-composer")||target;
    const card=item.getBoundingClientRect(), entry=region.getBoundingClientRect();
    const available=area.height-24;
    const box=card.height<=available?card:entry.height<=available?entry:target.getBoundingClientRect();
    const top=area.top+12, bottom=area.bottom-12;
    if(box.bottom>bottom)page.scrollTop+=Math.ceil(box.bottom-bottom);
    else if(box.top<top)page.scrollTop-=Math.ceil(top-box.top);
  },[open,reveal,room.epoch]);
  useEffect(()=>{
    const box=feed.current;
    if(box&&state.current.follow)box.scrollTop=box.scrollHeight;
  },[rows]);
  const send=async event=>{
    event.preventDefault();
    const s=state.current, text=draft.trim();
    if(!canSend||!text||s.sending||!s.live||text.length>1200)return;
    s.sending=true;setBusy(true);setError("");
    try {
      if(!s.marker||s.marker.text!==text)s.marker={text,id:nonce()};
      await POST(base,{...identity,action:"send",text,client_id:s.marker.id},{quiet:true,timeout:10000});
      if(!s.live)return;
      s.marker=null;s.follow=true;
      setDraft(value=>value===draft?"":value);
      setVersion(v=>v+1);
      sync();
    } catch(e) {
      if(s.live)setError(e.message||tr("Повідомлення не надіслано.","Message not sent."));
    } finally {
      s.sending=false;
      if(s.live){setBusy(false);input.current?.focus({preventScroll:true})}
    }
  };
  if(!open)return null;
  return html`<section class="room-chat" aria-label=${tr("Чат кімнати","Room chat")}>
    <div class="room-chat-feed" role="log" ref=${feed} aria-live="polite" tabIndex="0" onScroll=${e=>{
      const box=e.currentTarget;
      state.current.follow=box.scrollHeight-box.clientHeight-box.scrollTop<40;
    }}>
      ${trimmed&&html`<small>${tr("Останні 64 повідомлення","Last 64 messages")}</small>`}
      ${!rows.length&&!error&&html`<p class="room-chat-empty">${room.state==="connected"
        ?tr("Агент підключився. Напишіть перше повідомлення.","The agent connected. Type the first message.")
        :room.state==="expired"?tr("Цей сеанс завершено.","This session has ended.")
        :canSend?tr("Повідомлення чекатиме на запрошеного агента.","Messages will wait for the invited agent.")
        :tr("Спершу видайте запрошення у вкладці тунелю.","First issue an invitation from the tunnel panel.")}</p>`}
      ${rows.map(row=>html`<article key=${row.id} class=${"room-msg "+(row.sender==="owner"?"mine":"theirs")}>
        <div class="room-msg-meta"><b>${row.sender==="owner"?tr("Ви","You"):(room.agent||tr("Агент","Agent"))}</b>
          <time>${new Date(row.at).toLocaleTimeString(dateLocale(),{hour:"2-digit",minute:"2-digit"})}</time></div>
        <div class="room-msg-text">${row.text}</div>
      </article>`)}
    </div>
    ${error&&html`<div class="rooms-error room-chat-error" role="alert">${error}<button type="button" class="btn sm" onClick=${()=>{setError("");setVersion(v=>v+1);sync()}}>${tr("Оновити","Refresh")}</button></div>`}
    ${canSend&&html`<form class="room-composer" onSubmit=${send}>
      <textarea ref=${input} class="room-draft" rows="2" maxLength="1200" aria-label=${tr("Повідомлення агенту","Message the agent")}
        placeholder=${tr("Напишіть повідомлення…","Type a message…")} value=${draft}
        onInput=${e=>setDraft(e.currentTarget.value)}
        onKeyDown=${e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing)send(e)}}></textarea>
      <div class="room-compose-row"><small>${draft.length} / 1200 · Shift+Enter</small>
        <button type="submit" class="btn primary sm room-send" disabled=${busy||!draft.trim()}><${Icon} name=${busy?"loader-circle":"arrow-up"} size=${15} />${tr("Надіслати","Send")}</button>
      </div>
    </form>`}
    <small class="room-chat-privacy">${tr("Лише в цій кімнаті. Заміна запрошення або закриття шлюзу очищує переписку.","Visible only in this room. Replacing the invitation or closing its gateway clears the chat.")}</small>
  </section>`;
}
