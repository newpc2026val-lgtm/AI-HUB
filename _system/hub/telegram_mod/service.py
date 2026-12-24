"""Native-only group moderation. Nothing starts on import, navigation or restart."""
import re,time,secrets,threading
from collections import deque
from .decisions import score
from .providers import Closed,MODELS,EXAMPLES,google_lab,ember_lab,ember_catalog
from .telegram import Bot,TOKEN_RE

def ident(value,sign=1):
    if type(value) not in (str,int) or not re.fullmatch(r"-?[1-9]\d{0,15}",str(value)):raise Closed("id")
    n=int(value)
    if not 0<n*sign<2**52:raise Closed("id")
    return n

class Service:
    def __init__(self,vault,bot=Bot,now=time.time):
        self.vault=vault; self.bot=bot;self.now=now;self.lock=threading.RLock()
        self.cfg=vault.load()
        self.groups=self.cfg.get("groups") or {}
        self.channels=self.cfg.get("channels") or {};self.cfg["channels"]=self.channels
        self._armed=set();self._pair={};self._proof={};self.log=deque(maxlen=100)
        self.thread=None;self.cancel=threading.Event();self.cancel.set()
        self.status="off";self.next_lab=0;self.sid=0;self.offset=0;self._botid=0
        from .triage import suspect
        self.screen=suspect;self.claims={};self.classify=score;self.policies={};self.choices={};self.tickets={};self.epochs={};self.notice_times={};self.times=deque();self.pause_until=0;self.todo=deque(maxlen=1);self.worker=None;self.seen=deque(maxlen=512);self.audit("off")
    def audit(self,code,cid=None):
        with self.lock:self.log.appendleft((int(self.now()),code,str(cid or "")))
    def save(self):
        self.cfg["channels"]=self.channels;self.cfg["groups"]=self.groups;self.vault.save(self.cfg)
    def info(self):
        with self.lock:return {"owner":str(self.cfg.get("owner") or ""),"token":bool(self.cfg.get("token")),"google":bool(self.cfg.get("google")),
            "nvidia":bool(self.cfg.get("nvidia")),"channels":dict(self.channels),"bot":str(self._botid or ""),"groups":dict(self.groups),"armed":set(self._armed),"pair":dict(self._pair),"status":self.status,"events":tuple(self.log),"model":self.cfg.get("model",MODELS[0]),
            "policies":dict(self.policies),"exempt":tuple(self.cfg.get("exempt",()))}
    def credentials(self,owner,token="",google="",forget=False,nvidia=""):
        n=ident(owner)
        if token and not re.fullmatch(TOKEN_RE,token):raise Closed("token")
        if nvidia and not re.fullmatch(r"[a-zA-Z0-9_-]{20,200}",nvidia):raise Closed("key")
        if google and not re.fullmatch(r"[a-zA-Z0-9_\-]{20,180}",google):raise Closed("key")
        with self.lock:
            if self.thread and self.thread.is_alive():raise Closed("stop-first")
            self.policies.clear();self.tickets.clear();self.choices.clear()
            if forget:self.cfg={};self.groups={};self.channels={};self.claims.clear();self._pair.clear();self._armed.clear();self._proof.clear()
            else:
                if n!=self.cfg.get("owner") or (token and token!=self.cfg.get("token")):
                    self.groups={};self.channels={};self.claims.clear();self._pair.clear();self._armed.clear();self._proof.clear()
                self.cfg["owner"]=n
                if token:self.cfg["token"]=token
                if google:self.cfg["google"]=google
                if nvidia:self.cfg["nvidia"]=nvidia
            self.save()
    def policy(self,cid,model,profile,lang,confirmed,entitlement=""):
        if confirmed and (not self.cfg.get("nvidia") or not re.fullmatch(r"[A-Za-z0-9_-]{6,80}",entitlement or "") or self.status!="running"):raise Closed("entitlement")
        from .moderation import bind
        bind(self,cid,model,profile,lang,confirmed)
    def exempt(self,ids):
        values=list(dict.fromkeys(ident(x) for x in ids))
        if len(values)>40:raise Closed("too-many")
        with self.lock:self._armed.clear();self.epochs={k:v+1 for k,v in self.epochs.items()};self.cfg["exempt"]=values;self.save()
    def pair(self,cid,channel):
        cid=ident(cid,-1);channel=ident(channel,-1)
        if cid==channel:raise Closed("not-linked")
        with self.lock:
            if self.groups or self._pair:raise Closed("one-pair")
            if not self.cfg.get("owner") or not self.cfg.get("token"):raise Closed("setup")
            if str(cid) in self.groups:raise Closed("already-paired")
            if len(self._pair)>=32 and cid not in self._pair:raise Closed("too-many")
            command="/hub_pair "+secrets.token_urlsafe(15)
            self._pair[cid]=(command,self.now()+300,channel)
            return command
    def forget_group(self,cid):
        cid=ident(cid,-1)
        with self.lock:
            self.policy(cid,MODELS[0],"profanity","uk",False);self._armed.discard(cid);self.groups.pop(str(cid),None);self.channels.pop(str(cid),None);self._pair.pop(cid,None);self._proof.pop(cid,None);self.save()
    def arm(self,cid,enable):
        cid=ident(cid,-1)
        with self.lock:
            self._armed.discard(cid)
            if enable:
                if cid not in self.policies or self.status!="running" or str(cid) not in self.groups or self._proof.get(cid)!=self.sid:raise Closed("verify-first")
                self._armed.add(cid)
            self.epochs[cid]=self.epochs.get(cid,0)+1
            self.audit("armed" if enable else "review-mode",cid)
    def stop(self):
        self.cancel.set()
        with self.lock:
            self.sid+=1;self.policies.clear();self.tickets.clear();self.choices.clear();self._armed.clear();self._proof.clear();self._pair.clear();self.status="off"
    def start(self):
        with self.lock:
            if self.thread and self.thread.is_alive():raise Closed("busy")
            if not self.groups and not self._pair:raise Closed("pair-first")
            api=self.bot(self.cfg.get("token",""))
            self.cancel=threading.Event();self.sid+=1;sid=self.sid;self.status="starting"
            self.offset=0;self.seen.clear();self._armed.clear();self._proof.clear();self.policies.clear();self.choices.clear();self.tickets.clear();self.started=self.now()
            self.thread=threading.Thread(target=self._run,args=(api,sid,self.cancel),daemon=True,name="HubTelegramLocal")
            self.thread.start()
    def _alive(self,sid):
        return sid==self.sid and not self.cancel.is_set()
    def _auth(self,api,cid,botid):
        from .linked import verify
        channel=self.channels.get(str(cid)) or (self._pair.get(cid) or (None,None,None))[2]
        if not channel:raise Closed("not-linked")
        verify(api,cid,channel,botid,self.cfg["owner"])
    def _boot(self,api,sid):
        if api.call("getWebhookInfo").get("url"):raise Closed("webhook-in-use")
        me=api.call("getMe");bid=ident(me.get("id"))
        if me.get("is_bot") is not True:raise Closed("identity")
        with self.lock:
            if not self._alive(sid):raise Closed("stopped")
            self._botid=bid
        for key,paired in dict(self.groups).items():
            cid=ident(key,-1)
            if paired!=bid:continue
            try:self._auth(api,cid,bid)
            except Closed:self.audit("permission",cid);continue
            with self.lock:
                if self._alive(sid):self._proof[cid]=sid
        with self.lock:
            if self._alive(sid):self.status="running";self.audit("running")
    def _run(self,api,sid,cancel):
        try:
            self._boot(api,sid)
            nfail=0
            while self._alive(sid):
                try:
                    round_start=time.monotonic()
                    rows=api.call("getUpdates",offset=self.offset,limit=24,timeout=3,allowed_updates=["message","callback_query"])
                    if type(rows) is not list or len(rows)>24:raise Closed("invalid-update")
                    for row in rows:
                        if not self._alive(sid):break
                        idx=row.get("update_id")
                        if type(idx) is not int or idx<self.offset:continue
                        self.offset=idx+1
                        self.process(row,api,sid)
                    if len(rows)<24:
                        from .moderation import drain
                        drain(self,api,sid,round_start)
                    nfail=0
                except Closed as e:
                    nfail+=1
                    if nfail>=3 or e.kind in ("http-401","http-403","http-409") or e.wait>120:raise
                    self.audit(e.kind);cancel.wait(max(e.wait,2**nfail))
        except Exception as e:
            with self.lock:
                if self._alive(sid):
                    self.status=e.kind if isinstance(e,Closed) else "error";self.audit(self.status)
        finally:
            with self.lock:
                if sid==self.sid:self._armed.clear();self._proof.clear();cancel.set()
    def process(self,row,api,sid):
        if not self._alive(sid):return
        if "callback_query" in row:
            from .moderation import callback
            callback(self,row,api,sid);return
        m=row.get("message") or {};chat=m.get("chat") or {};author=m.get("from") or {}
        if chat.get("type") not in ("group","supergroup") or type(m.get("text")) is not str or len(m["text"])>4096:return
        if author.get("is_bot") is not False or any(k in m for k in ("sender_chat","forward_origin","via_bot","external_reply","quote","is_automatic_forward","business_connection_id","guest_bot_caller_user","guest_bot_caller_chat")):return
        try:cid=ident(chat.get("id"),-1);aid=ident(author.get("id"));mid=ident(m.get("message_id"))
        except Closed:return
        age=m.get("date")
        if type(age) is not int or age<self.started or not -5<=self.now()-age<=120:return
        with self.lock:
            known=self.groups.get(str(cid))==self._botid and self._proof.get(cid)==sid
            challenge=self._pair.get(cid)
            if (cid,mid) in self.seen:return
            if known or challenge:self.seen.append((cid,mid))
        if challenge and self.now()<=challenge[1] and aid==self.cfg.get("owner") and secrets.compare_digest(m["text"].encode(),challenge[0].encode()):
            self._auth(api,cid,self._botid)
            with self.lock:
                if not self._alive(sid) or self._pair.get(cid)!=challenge:return
                self.channels[str(cid)]=challenge[2];self.groups[str(cid)]=self._botid;self._pair.pop(cid,None);self._proof[cid]=sid;self.save();self.audit("paired",cid)
            return
        if not known:return
        from .linked import comment
        if m.get("text") not in ("/hub_join","/hub_leave") and not comment(m,cid,self.channels.get(str(cid))):return
        from .moderation import moderate
        moderate(self,m,api,sid,cid,aid,mid)
    def catalog(self):
        try:return ember_catalog()
        except Exception:return {}
    def model(self,mid):
        if mid not in MODELS and mid not in self.catalog():raise Closed("model")
        with self.lock:self.cfg["model"]=mid;self.save()
    def lab(self,mid,example,effort,consent):
        if example not in EXAMPLES or consent is not True:raise Closed("setup")
        with self.lock:
            if self.now()<self.next_lab:raise Closed("slow-down")
            self.next_lab=self.now()+4
        if mid in MODELS:return google_lab(mid,example,self.cfg.get("google"),True)
        return ember_lab(mid,example,effort,True)
