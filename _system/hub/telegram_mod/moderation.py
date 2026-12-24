"""Group-specific Gemini moderation. A message is kept whenever any gate fails."""
import secrets,time,threading
from collections import deque
from .policy import PROFILES,eligible
from .consent import TTL,notice
from .decisions import score
from .providers import Closed,MODELS
from .service import ident
def bind(s,cid,mid,profile,lang,confirmed):
    cid=ident(cid,-1)
    if mid not in MODELS or profile not in PROFILES or lang not in ("uk","en"):raise Closed("model")
    with s.lock:
        if confirmed and (not s.cfg.get("google") or str(cid) not in s.groups):raise Closed("setup")
        s._armed.discard(cid);s.epochs[cid]=s.epochs.get(cid,0)+1
        s.policies.pop(cid,None)
        s.choices={k:v for k,v in s.choices.items() if k[0]!=cid}
        s.tickets={k:v for k,v in s.tickets.items() if v[0]!=cid};s.claims={k:v for k,v in s.claims.items() if k[0]!=cid}
        if confirmed:s.policies[cid]=(mid,profile,lang)
        s.audit("opt-in-open" if confirmed else "decisions-off",cid)

def callback(s,row,api,sid):
    cq=row.get("callback_query") or {};msg=cq.get("message") or {};chat=msg.get("chat") or {};person=cq.get("from") or {};data=cq.get("data")
    if type(data) is not str or not data.startswith("hub1:") or person.get("is_bot") is not False or chat.get("type") not in ("group","supergroup"):return
    with s.lock:
        t=s.tickets.get(data)
        if not t:return
        cid,aid,msgid,pol,valid,provider=t
        if (cid!=chat.get("id") or aid!=person.get("id") or msgid!=msg.get("message_id") or
            msg.get("from",{}).get("id")!=s._botid or s.policies.get(cid)!=pol or s.now()>valid or not s._alive(sid)):return
        del s.tickets[data]
        claim=s.claims.setdefault((cid,aid,msgid),set());claim.add(provider)
        if claim=={"nv","gg"}:
            s.choices[(cid,aid)]=(pol,s.now()+TTL,msgid,s.now());s.claims.pop((cid,aid,msgid),None);s.audit("consented",cid)

def moderate(s,m,api,sid,cid,aid,mid):
    txt=m["text"];now=s.now()
    with s.lock:
        s.choices={k:v for k,v in s.choices.items() if v[1]>now}
        s.tickets={k:v for k,v in s.tickets.items() if v[4]>now}
        live_claims={v[:3] for v in s.tickets.values()};s.claims={k:v for k,v in s.claims.items() if k in live_claims}
        if txt=="/hub_leave":
            s.choices.pop((cid,aid),None);s.claims={k:v for k,v in s.claims.items() if k[:2]!=(cid,aid)}
            s.tickets={k:v for k,v in s.tickets.items() if v[:2]!=(cid,aid)}
            s.audit("withdrawn",cid);return
        pol=s.policies.get(cid)
        if not pol:return
        if txt=="/hub_join":
            if len(s.tickets)>=50 or len(s.choices)>=2000 or any(v[:2]==(cid,aid) for v in s.tickets.values()):return
            if now-s.notice_times.get(cid,0)<12:return
            s.notice_times[cid]=now
            t=["hub1:"+secrets.token_urlsafe(15) for x in range(2)]
        else:t=None
    if t:
        mid_,prof,lang=pol
        # A fixed informational reply explicitly requested by that participant.
        produced=api.call("sendMessage",chat_id=cid,text=notice(lang,mid_,prof),
            reply_markup={"inline_keyboard":[[{"text":("18+ · NVIDIA: погоджуюсь" if lang=="uk" else "18+ · NVIDIA: agree"),"callback_data":t[0]}],[{"text":("18+ · Google: погоджуюсь" if lang=="uk" else "18+ · Google: agree"),"callback_data":t[1]}]]},disable_notification=True)
        with s.lock:
            if not s._alive(sid) or s.policies.get(cid)!=pol or produced.get("chat",{}).get("id")!=cid:return
            for tok,provider in zip(t,("nv","gg")):s.tickets[tok]=(cid,aid,ident(produced.get("message_id")),pol,now+300,provider)
        return
    if aid in s.cfg.get("exempt",()) or aid==s.cfg["owner"]:return
    with s.lock:
        permission=s.choices.get((cid,aid))
        if not permission or permission[0]!=pol or permission[1]<=now or mid<=permission[2] or m["date"]<permission[3]:
            s.audit("no-consent",cid);return
    if m.get("entities") or m.get("has_protected_content") or not eligible(txt):s.audit("ineligible",cid);return
    # Verify operator, bot and participant; even read-only AI never sees admin text.
    try:
        s._auth(api,cid,s._botid)
        member=api.call("getChatMember",chat_id=cid,user_id=aid)
        if member.get("user",{}).get("id")!=aid or member.get("user",{}).get("is_bot") is not False or member.get("status") not in ("member","restricted"):return
        with s.lock:
            if not s._alive(sid) or s.policies.get(cid)!=pol or s.choices.get((cid,aid))!=permission:return
            # Conservative shared limits; never switch to a paid model or another ID on error.
            ticks=s.times
            while ticks and ticks[0]<=now-86400:ticks.popleft()
            if now<s.pause_until or len(ticks)>=100 or sum(t>now-60 for t in ticks)>=6:s.audit("rate-limit",cid);return
            if s.worker and s.worker.is_alive() or s.todo:s.audit("busy-keep",cid);return
            ticks.append(now);key=s.cfg.get("google","");nkey=s.cfg.get("nvidia","")
            # This immutable ticket contains no message body. Mark whether deletion
            # was already enabled when the original message reached moderation.
            ticket=(sid,cid,aid,mid,m["date"],pol,permission,cid in s._armed,s.epochs.get(cid,0))
            def work(sample,secret,nsecret):
                def remains():
                    with s.lock:return (s._alive(sid) and s.groups.get(str(cid))==s._botid and s.policies.get(cid)==pol and s.choices.get((cid,aid))==permission and permission[1]>s.now() and aid not in s.cfg.get("exempt",()) and s.epochs.get(cid,0)==ticket[-1])
                try:
                    if not remains():raise Closed("stale")
                    tri=s.screen(sample,pol[1],nsecret)
                    if tri not in ("allow","review","suspect"):raise Closed("invalid-triage")
                    if tri=="suspect":
                        if not remains():raise Closed("stale")
                        s._auth(api,cid,s._botid)
                        if not remains():raise Closed("stale")
                        result=s.classify(pol[0],pol[1],sample,secret)
                    else:result=tri
                    if result not in ("allow","review","violation"):raise Closed("invalid-decision")
                    err=None;wait=0
                except Exception as e:
                    result="review";err=e.kind if isinstance(e,Closed) else "error"
                    wait=e.wait if isinstance(e,Closed) else 0
                finally:sample=None;secret=None;nsecret=None
                with s.lock:
                    if not s._alive(sid):return
                    s.todo.append((time.monotonic(),ticket,result,err,wait))
            s.worker=threading.Thread(target=work,args=(txt,key,nkey),daemon=True,name="HubTelegramDecision")
            s.worker.start()
    except Exception:
        with s.lock:s._armed.discard(cid);s.audit("kept-error",cid)

def drain(s,api,sid,poll_began):
    # Called on the Telegram event thread *after* consuming the newest batch,
    # and only when there is no known update backlog. A decision must predate the
    # beginning of that poll. It cannot overtake queued /hub_leave messages.
    with s.lock:
        if not s.todo:return
        finished,ticket,result,err,wait=s.todo[0]
        if finished>poll_began:return
        s.todo.popleft()
        oldsid,cid,aid,mid,date,pol,consent,started_armed,epoch=ticket
        def valid():
            return s._alive(sid) and oldsid==sid and s._proof.get(cid)==sid and s.groups.get(str(cid))==s._botid and s.policies.get(cid)==pol and s.choices.get((cid,aid))==consent and consent[1]>s.now() and aid not in s.cfg.get("exempt",()) and s.now()-date<=120
        if not valid():s.audit("stale-kept",cid);return
        if err:
            s._armed.discard(cid);s.audit("kept-error",cid)
            if err=="http-429":s.pause_until=max(s.pause_until,s.now()+max(60,wait))
            return
        if result!="violation":s.audit(result,cid);return
        if not started_armed or cid not in s._armed or epoch!=s.epochs.get(cid,0):s.audit("would-delete",cid);return
    try:
        s._auth(api,cid,s._botid)
        member=api.call("getChatMember",chat_id=cid,user_id=aid)
        if member.get("user",{}).get("id")!=aid or member.get("user",{}).get("is_bot") is not False or member.get("status") not in ("member","restricted"):return
        with s.lock:
            if not valid() or cid not in s._armed or epoch!=s.epochs.get(cid,0):return
        ok=api.call("deleteMessage",chat_id=cid,message_id=mid)
        s.audit("deleted" if ok is True else "not-deleted",cid)
    except Exception:
        with s.lock:s._armed.discard(cid);s.audit("not-deleted",cid)
