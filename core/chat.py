"""Native host boundary. The renderer can choose a fixture, never an arbitrary server."""
from contextlib import contextmanager
import copy
from collections import deque
import os
import threading
import time
from core.opencode import OpenCode, EngineError, check, fields, ident, VERSION, SignedOfflineRuntime
from core.engine import ADAPTER_API
from core.fixture import Fixture
from core.registry import guard


def short(value,limit):
    check(isinstance(value,str) and 0<len(value.strip())<=limit,"input")
    return value.strip()


class Bridge:
    def __init__(self,root,*,_picker=None,_runtime_factory=None):
        self.root=root
        self._picker=_picker or _pick_folder
        self._runtime_factory=_runtime_factory
        self._workspace_path=None
        self.workspace=None
        self.lock=threading.RLock()
        self.lifecycle=threading.Lock()
        self._shutdown_uncertain=False
        self._blank()

    def _blank(self):
        self.stop=threading.Event()
        self.backend=self.client=self.stream=self.worker=None
        self.connected=False
        self.engine="synthetic"
        self.reconnects=0
        self.status="disconnected"
        self.selected=None
        self.sessions={}
        self._local_draft_cache=None
        self.project={"state":"not-requested"}
        self.catalog={key:[] for key in OpenCode.SECTIONS}
        self.discovery_errors={}
        self.tool_caps={"mode":"text-only","default":"deny","externalFiles":False,"shell":False,"autoApprove":False}
        self.connection=dict(integrationID=None,methods=[],connectedCount=0,attempt=None)
        self._method_args={}
        self._pending_oauth=None
        self._ready_models=set()
        self.session_count=0
        self.recent=deque(maxlen=1000)
        self.trace=deque(maxlen=60)

    def _discover(self):
        self.catalog,self.discovery_errors=self.client.discover()
        connected={i["id"] for i in self.catalog["integrations"] if i.get("connectedCount",0)>0}
        enabled={p["id"] for p in self.catalog["providers"] if p.get("activation")!="disabled" and
                 (self.engine!="opencode-workspace" or (p.get("integrationID") or p["id"]) in connected)}
        self._ready_models={(m["providerID"],m["id"]) for m in self.catalog["models"]
                            if m.get("enabled") is True and m.get("providerID") in enabled and isinstance(m.get("id"),str)}
        if self.engine=="opencode-workspace":
            for m in self.catalog["models"]:
                m["readyForHub"]=(m.get("providerID"),m.get("id")) in self._ready_models
        try:
            rows=self.client.sessions().get("data")
            check(isinstance(rows,list),"session-shape")
            # First (newest 50) page, not a claim about all possible sessions.
            self.session_count=len(rows)
            if self.engine=="opencode-workspace":
                # Reconcile only Hub-created sessions for the confirmed active workspace.
                allowed=set()
                for data in rows:
                    if not isinstance(data,dict) or not isinstance(data.get("metadata"),dict) or data["metadata"].get("hub.session")!="interactive-v1": continue
                    loc=data.get("location")
                    if not isinstance(loc,dict) or not isinstance(loc.get("directory"),str):continue
                    from pathlib import Path
                    if Path(loc["directory"])!=self._workspace_path:continue
                    sid=ident(data.get("id"))
                    model=data.get("model") or {}
                    if not isinstance(model,dict) or not model.get("id") or not model.get("providerID"): continue
                    allowed.add(sid)
                    if sid not in self.sessions:
                        self.sessions[sid]=dict(id=sid,title=str(data.get("title",""))[:80],model=fields(model,"id","providerID","variant"),
                            agent=data.get("agent"),active=False,messages=[],queue=[],pending=[],status="idle",filesState="not-requested",files=[],toolPolicy="none",recovered=[],ack=None)
                for sid in list(self.sessions):
                    if sid not in allowed: del self.sessions[sid]
                if self.selected not in self.sessions: self.selected=None
        except EngineError as exc:
            self.session_count=0
            self.discovery_errors["sessions"]=str(exc)

    def connect(self,engine):
        check(self.backend is None and not self._shutdown_uncertain,"connected")
        check(engine in ("synthetic","opencode-offline","opencode-workspace"),"engine")
        self.engine=engine
        try:
            if engine!="synthetic":
                factory=self._runtime_factory or SignedOfflineRuntime
                chosen=_safe_folder(self._workspace_path) if engine=="opencode-workspace" else None
                self.backend=factory(self.root,chosen,managed=_store_readonly(self.root))
                self.client=self.backend.client
            else:
                work=guard(self.root/"runtime/engines/synthetic/work")
                work.mkdir(exist_ok=True,parents=True)
                self.backend=Fixture(str(work))
                self.client=OpenCode(self.backend.port,self.backend.password,os.getpid(),str(work),timeout=.65)
                self.client.handshake()
            self._discover()
            if engine!="opencode-offline":
                self.stream=self.client.subscribe()
                self.worker=threading.Thread(target=self.listen,daemon=True)
            self.connected=True
            self.status="ready"
            if self.worker:
                self.worker.start()
        except Exception:
            if self.backend:
                self.backend.close()
            self._blank()
            raise

    def _disconnect(self):
        with self.lock:
            self.stop.set()
            self.connected=False
            self.status="disconnected"
            backend=self.backend
            worker=self.worker
        # Never wait for the SSE reader while holding its state lock.
        try:
            if backend:
                backend.close()
            if worker:
                worker.join(8)
                check(not worker.is_alive(),"reader-busy")
        except BaseException:
            with self.lock:
                self._shutdown_uncertain=True
                self.status="stop-failed"
            raise
        else:
            with self.lock:
                self._blank()
                self._shutdown_uncertain=False

    @contextmanager
    def update_idle_guard(self):
        from core.engine_updates import Busy
        if not self.lifecycle.acquire(blocking=False): raise Busy("engine-store-busy")
        try:
            with self.lock:
                if self.backend is not None or self._shutdown_uncertain or self.worker is not None:
                    raise Busy("engine-store-busy")
            yield
        finally:
            self.lifecycle.release()

    def close(self):
        with self.lifecycle:
            self._disconnect()

    def listen(self):
        while not self.stop.is_set():
            try:
                for event in self.stream:
                    if self.stop.is_set():
                        return
                    with self.lock:
                        self.consume(event)
            except Exception:
                # A partial event is never replayed as a new prompt.
                pass
            finally:
                self.stream.close()
            with self.lock:
                self.connected=False
                self.status="reconnecting"
            while not self.stop.wait(.12):
                try:
                    with self.lock:
                        self.client.handshake()
                        self.stream=self.client.subscribe()
                        for sid in self.sessions:
                            self.refresh(sid)
                        self.connected=True
                        self.status="ready"
                        self.reconnects+=1
                        self.trace.append("reconciled")
                        break
                except Exception:
                    self.stream.close()
                    if self.stop.wait(.4):
                        return

    def consume(self,event):
        key=event.get("id")
        if not key or key in self.recent:
            return
        self.recent.append(key)
        data=event.get("data",{})
        sid=data.get("sessionID")
        if sid not in self.sessions:
            return
        row=self.sessions[sid]
        kind=event["type"]
        if kind=="session.text.delta":
            mid=data["assistantMessageID"]
            target=next((m for m in row["messages"] if m["id"]==mid),None)
            if target is None:
                target={"id":mid,"type":"assistant","text":""}
                row["messages"].append(target)
            # ordinal identifies a text part, not a unique event. Deduplicate by event ID.
            if mid not in row["recovered"]:
                target["text"]+=data["delta"]
            row["status"]="streaming"
            self.trace.append("delta")
        elif kind in ("permission.asked","permission.replied"):
            row["pending"]=self.client.pending(sid)
            row["status"]="permission" if row["pending"] else "running"
            self.trace.append(kind)
        elif kind=="session.execution.started":
            row["status"]="running"
            row["active"]=True
            self.trace.append("running")
        elif kind in ("session.execution.failed","session.execution.interrupted","session.execution.succeeded"):
            self.refresh(sid)
            self.trace.append(kind.split(".")[-1])

    def refresh(self,sid):
        snapshot=self.client.session_state(sid)
        row=self.sessions[sid]
        row.update(snapshot)
        row["recovered"]=[m["id"] for m in row["messages"] if m["type"]=="assistant"]
        row["status"]="permission" if row["pending"] else "running" if row["active"] else row.pop("outcome","idle")
        row.pop("outcome",None)

    def _usable(self,model):
        if isinstance(model,dict) and "variant" in model:
            if not any(m.get("providerID")==model.get("providerID") and m.get("id")==model.get("id") and
                       model["variant"] in m.get("variants",[]) for m in self.catalog["models"]):return False
        return (isinstance(model,dict) and {"id","providerID"}<=set(model)<={"id","providerID","variant"} and
                isinstance(model.get("id"),str) and isinstance(model.get("providerID"),str) and
                (model["providerID"],model["id"]) in self._ready_models)

    def _methods(self,iid):
        check(any(i["id"]==iid for i in self.catalog["integrations"]),"integration")
        data=self.client.integration("GET",iid).get("data",{})
        check(data.get("id")==iid and isinstance(data.get("methods"),list),"integration-shape")
        allowed=[]
        args={}
        for m in data["methods"]:
            if not isinstance(m,dict) or m.get("type") not in ("key","env","oauth","external","command"):continue
            mid=m.get("id") or m["type"]
            if not isinstance(mid,str) or len(mid)>180:continue
            supported,answer=_method_choice(iid,m)
            ok=supported and self.engine!="opencode-offline"
            if ok: args[mid]=answer
            allowed.append(dict(id=mid,type=m["type"],label=str(m.get("label") or m["type"])[:120],canBegin=ok))
        old=self.connection["attempt"] if self.connection["integrationID"]==iid else None
        self._method_args=args
        self.connection=dict(integrationID=iid,methods=allowed,attempt=old,connectedCount=sum(
            isinstance(x,dict) and x.get("type") in ("credential","env") and
            not (isinstance(x.get("status"),dict) and x["status"].get("status")=="needs_auth")
            for x in data.get("connections",[])))

    def _oauth(self,op,event):
        allowed={"connectionMethods":{"op","integrationID"},"beginOAuth":{"op","integrationID","methodID","confirm"},
                 "pollOAuth":{"op"},"openOAuth":{"op","confirm"},"cancelOAuth":{"op"}}
        check(set(event)==allowed.get(op),"oauth-input")
        if op=="connectionMethods":
            check(not self._pending_oauth or self.connection["integrationID"]==event.get("integrationID"),"oauth-busy")
            self._methods(event.get("integrationID"))
            return
        check(self.engine!="opencode-offline","inspection-only")
        if op=="beginOAuth":
            iid=event.get("integrationID")
            mid=event.get("methodID")
            check(event.get("confirm") is True and not self._pending_oauth,"oauth-confirm")
            self._methods(iid)
            check(mid in self._method_args,"oauth-method")
            payload={"methodID":mid}
            if self._method_args[mid] is not None:payload["answer"]=self._method_args[mid]
            raw=self.client.integration("POST",iid,"/connect/oauth",payload).get("data",{})
            aid=ident(raw.get("attemptID"))
            path="/connect/oauth/"+aid
            try:
                check(raw.get("mode")=="auto","oauth-code-form-unsupported")
                host=_auth_host(raw.get("url"),iid,mid)
            except EngineError:
                self.client.integration("DELETE",iid,path)
                raise
            self._pending_oauth=(iid,path,raw["url"])
            text=raw.get("instructions","")
            # Instructions are displayed as inert text, never parsed as commands.
            self.connection["attempt"]=dict(status="pending",host=host,canOpen=True,
                instructions=str(text)[:2000],simulation=self.engine=="synthetic")
        else:
            check(self._pending_oauth and self.connection["attempt"],"oauth-inactive")
            iid,path,url=self._pending_oauth
            attempt=self.connection["attempt"]
            if op=="openOAuth":
                check(event.get("confirm") is True and attempt["status"]=="pending","oauth-confirm")
                if self.engine=="synthetic":
                    # Fixture completes its local attempt with zero browser or provider traffic.
                    self.client.integration("POST",iid,path+"/complete",{})
                else:
                    os.startfile(url)
                attempt["canOpen"]=False
            elif op=="cancelOAuth":
                self.client.integration("DELETE",iid,path)
                attempt.update(status="cancelled",canOpen=False,instructions="")
                self._pending_oauth=None
            elif op=="pollOAuth":
                state=self.client.integration("GET",iid,path).get("data",{}).get("status")
                check(state in ("pending","complete","failed","expired"),"oauth-state")
                attempt["status"]=state
                if state!="pending":
                    self._pending_oauth=None
                    attempt.update(canOpen=False,instructions="")
                    if state=="complete":
                        self._discover()
                        self._methods(iid)
            else:
                raise EngineError("operation")

    def snapshot(self):
        selected=self.sessions.get(self.selected)
        offline=self.engine=="opencode-offline"
        ok=self.connected
        live=self.engine=="opencode-workspace"
        if ok and (offline or live) and self.backend.proc.poll() is not None:
            self.connected=False
            self.status="stopped"
            ok=False
        discovery=dict(state=("disconnected" if not ok else "partial" if self.discovery_errors else
                    "not-configured" if offline or live and not self._ready_models else "ready"),
                    workspace="selected" if live else "isolated" if offline else "synthetic",errors=self.discovery_errors,
                    sessionCount=self.session_count if offline else len(self.sessions),
                    modelCount=len(self.catalog["models"]),providerCount=len(self.catalog["providers"]),
                    agentCount=len(self.catalog["agents"]))
        ready_model=(not live or bool(self._ready_models))
        capabilities=dict(discover=ok, canChooseWorkspace=not ok, canOAuth=ok and not offline,
            canCreate=ok and not offline and ready_model, canPrompt=ok and not offline and ready_model,
            canManageSessions=ok and not offline, canAllowTools=ok and self.engine=="synthetic")
        return copy.deepcopy(dict(engine=self.engine,api=ADAPTER_API,contract=VERSION,
            serviceVersion=getattr(self.backend,"version",VERSION) if ok else None,
            toolCapabilities={**self.tool_caps,"canReviewFixture":ok and self.engine=="synthetic"},
            capabilities=capabilities,discovery=discovery,connection=self.connection,workspace=self.workspace,project=self.project,
            connected=self.connected,status=self.status,reconnects=self.reconnects,
            catalog=self.catalog,selected=self.selected,
            sessions=[fields(s,"id","title","status","model") for s in self.sessions.values()],
            current=self._current(selected) if selected else None))

    def _current(self,row):
        clean={k:v for k,v in row.items() if k!="recovered"}
        can_fixture=self.engine=="synthetic"
        out=[]
        for p in row.get("pending",[]):
            if not isinstance(p,dict):continue
            action=p.get("action")
            allowed=(can_fixture and action=="read" and p.get("resources")==["synthetic/example.txt"])
            out.append(dict(id=p.get("id"),sessionID=row["id"],action=action if action in ("read","edit","write") else "unknown",
                            resources=["synthetic/example.txt"] if allowed else [],canAllowOnce=allowed))
        clean["pending"]=out
        return clean

    def request(self,event):
        op=event["op"]
        if op=="chooseWorkspace":
            check(set(event)=={"op"},"workspace-input")
            with self.lifecycle:
                with self.lock: check(not self.connected,"disconnect-first")
                chosen=self._picker()
                if chosen is not None:
                    import secrets
                    path=_safe_folder(chosen)
                    self._workspace_path=path
                    self.workspace={"id":secrets.token_urlsafe(18),"label":path.name}
                with self.lock: return self.snapshot()
        if op in ("connect","disconnect"):
            with self.lifecycle:
                if op=="disconnect":
                    self._disconnect()
                else:
                    with self.lock:
                        if event.get("engine")=="opencode-workspace":
                            check(event.get("confirm") is True and self.workspace is not None and
                                  event.get("workspaceId")==self.workspace["id"],"workspace-confirm")
                        self.connect(event.get("engine"))
                with self.lock:
                    return self.snapshot()
        with self.lock:
            if op in ("readHomeDraft","saveHomeDraft"):
                from core.chat_drafts import handle_draft
                return handle_draft(self,event)
            if op=="overview":
                check(set(event)=={"op"},"overview-input")
                view=self.snapshot()
                return {**fields(view,"engine","connected","status","discovery"),
                        "catalog":fields(view["catalog"],"providers","models"),
                        "sessions":[fields(row,"id","title","status") for row in view["sessions"]]}
            if op=="state":
                return self.snapshot()
            check(self.connected,"offline")
            if self.engine!="synthetic":
                check(self.backend.proc.poll() is None,"engine-stopped")
            if op in ("readDraft","saveDraft","dropDraft","rememberSession"):
                from core.chat_drafts import handle_draft
                return handle_draft(self,event)
            if op in ("connectionMethods","beginOAuth","pollOAuth","cancelOAuth","openOAuth"):
                self._oauth(op,event)
                return self.snapshot()
            if op=="discover" or (op=="list" and self.engine!="synthetic"):
                self._discover()
                return self.snapshot()
            # Read-only by construction: never issue a prompt, tool/permission
            # response, session write or provider auth call to a real engine.
            check(self.engine!="opencode-offline","inspection-only")
            api=self.client
            if op=="projectInfo":
                try:self.project=api.project_info(self.selected)
                except EngineError:self.project={"state":"unavailable"}
            elif op=="create":
                model=event["model"]
                check(self._usable(model),"model")
                live=self.engine=="opencode-workspace"
                agent=event.get("agent")
                if agent is not None or live:
                    check(any(a.get("id")==agent and not a.get("hidden") and a.get("mode")!="subagent"
                              for a in self.catalog["agents"]),"agent")
                if live: check(event.get("workspaceId")==self.workspace["id"],"workspace-confirm")
                title=short(event["title"],80)
                record=api.create(title,model,agent,live)
                sid=record["id"]
                self.sessions[sid]=dict(id=sid,title=title,model=model,agent=agent,active=False,messages=[],queue=[],
                                        pending=[],status="idle",filesState="not-requested",files=[],toolPolicy="none",recovered=[],ack=None)
                self.selected=sid
                self.project={"state":"not-requested"}
            elif op=="list":
                rows=api.sessions()
                for item in rows["data"]:
                    if item["id"] in self.sessions:
                        self.sessions[item["id"]]["title"]=item["title"]
            else:
                sid=event["sid"]
                check(sid in self.sessions,"session")
                row=self.sessions[sid]
                if op=="sessionDiff":
                    check(self.selected==sid,"session")
                    try:row.update(files=api.diff(sid),filesState="ready")
                    except EngineError:row.update(files=[],filesState="unavailable")
                elif op=="switchModel":
                    check(self.selected==sid and not row["active"] and not row["queue"],"busy")
                    check(self._usable(event.get("model")),"model")
                    api.set_model(sid,event["model"])
                    row["model"]=dict(event["model"])
                elif op=="switchAgent":
                    check(self.selected==sid and not row["active"] and not row["queue"],"busy")
                    agent=event.get("agent")
                    check(any(a.get("id")==agent and not a.get("hidden") and a.get("mode")!="subagent"
                              for a in self.catalog["agents"]),"agent")
                    api.set_agent(sid,agent);row["agent"]=agent
                elif op=="select":
                    self.refresh(sid)
                    self.selected=sid
                    self.project={"state":"not-requested"}
                elif op=="rename":
                    title=short(event["title"],80)
                    api.rename(sid,title)
                    row["title"]=title
                elif op=="delete":
                    check(not row["active"] and not row["queue"],"busy")
                    api.delete(sid)
                    del self.sessions[sid]
                    if self.selected==sid:
                        self.selected=next(iter(self.sessions),None)
                elif op=="prompt":
                    if self.engine=="opencode-workspace":
                        check(event.get("confirm") is True and self._usable(row["model"]),"provider-confirm")
                    check(row["active"] or not row["queue"],"queue")
                    text=short(event["text"],1600)
                    check(sid==self.selected and len(row["queue"])<8,"busy")
                    try:
                        mid=api.prompt(sid,text)
                    except EngineError:
                        row["ack"]=None
                        self.refresh(sid)
                        self.trace.append("uncertain")
                        raise
                    self.trace.append("ack")
                    row["ack"]=mid
                    if row["active"]:
                        row["queue"].append({"id":mid,"text":text})
                    else:
                        row["messages"].append({"id":mid,"type":"user","text":text})
                        row.update(active=True,status="ack")
                elif op=="interrupt":
                    check(row["active"],"inactive")
                    api.interrupt(sid)
                    self.refresh(sid)
                elif op=="cancel":
                    check(any(x["id"]==event["mid"] for x in row["queue"]),"queue")
                    api.cancel_queue(sid,event["mid"])
                    self.refresh(sid)
                elif op=="reply":
                    if self.engine=="opencode-workspace": check(event.get("decision")=="reject","tools-disabled")
                    check(sid==self.selected and any(x["id"]==event["rid"] for x in row["pending"]),"stale-permission")
                    if event["decision"]=="once":
                        check(any(p["id"]==event["rid"] and p["canAllowOnce"] for p in self._current(row)["pending"]),"tools-disabled")
                    api.reply(sid,event["rid"],event["decision"])
                    row["pending"]=api.pending(sid)
                else:
                    raise EngineError("operation")
            return self.snapshot()


# Offline inspection / user-chosen workspace helpers.
def _store_readonly(root):
    from core.engine_updates import UpdateStore
    return UpdateStore(guard(root/"runtime/engines/managed"),SignedOfflineRuntime.probe_candidate)


def _pick_folder():
    """Only invoked by an explicit renderer action. No path or command from Javascript."""
    import base64, subprocess
    from pathlib import Path
    system=Path(os.environ["SystemRoot"])/"System32"
    exe=system/"WindowsPowerShell/v1.0/powershell.exe"
    script=("$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Windows.Forms;"
            "$d=New-Object System.Windows.Forms.FolderBrowserDialog;"
            "$d.Description='Select a project folder for AI Sync Hub';$d.ShowNewFolderButton=$false;"
            "try{if($d.ShowDialog() -eq 'OK'){"
            "[Console]::Write([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($d.SelectedPath)))}}"
            "finally{$d.Dispose()}")
    # GUI is deliberate here: only its native confirmation chooses a folder.
    proc=subprocess.run([exe,"-STA","-NoProfile","-NonInteractive","-Command",script],
        stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,timeout=180)
    check(proc.returncode==0 and len(proc.stdout)<8192,"workspace-picker")
    if not proc.stdout:
        return None
    try: return Path(base64.b64decode(proc.stdout,validate=True).decode("utf-8"))
    except (ValueError,UnicodeError): raise EngineError("workspace-picker") from None


def _safe_folder(raw):
    """Verify only the selected directory and its ancestors, never scan its contents."""
    from pathlib import Path
    import stat
    p=Path(raw)
    check(p.is_absolute() and not str(p).startswith(("\\\\","//")) and p.parent!=p
          and not any(x in (".","..") for x in p.parts),"workspace")
    home=Path.home().resolve()
    check(p.resolve()!=home,"workspace-too-broad")
    protected=[Path(os.environ[k]).resolve() for k in ("WINDIR","ProgramData","ProgramFiles","ProgramFiles(x86)")
               if os.environ.get(k)]
    check(not any(p.resolve().is_relative_to(x) for x in protected),"workspace-system")
    check(not {x.lower() for x in p.parts}.intersection({".ssh",".gnupg",".codex",".aws",".azure","credentials"}),"workspace-private")
    for here in (p,*p.parents):
        st=here.lstat()
        check(stat.S_ISDIR(st.st_mode) and not (getattr(st,"st_file_attributes",0)&1024),"workspace-link")
    return p.resolve()


# OAuth browser navigation: only provider URLs from the trusted engine and supported
# public deployments. URL, query and attempt identifier stay in native memory.
_OAUTH = {
    ("github-copilot","device"): {"github.com"},
    ("opencode","device"): {"opencode.ai","app.opencode.ai"},
    ("openai","chatgpt-headless"): {"auth.openai.com"},
    ("openai","chatgpt-browser"): {"auth.openai.com"},
    ("synthetic","device"): {"hub-fixture.invalid"},
}
def _method_choice(iid,method):
    mid=method.get("id")
    if method.get("type")!="oauth" or (iid,mid) not in _OAUTH:
        return False,None
    form=method.get("form",[])
    if not form:
        return True,None
    if not isinstance(form,list):
        return False,None
    if (iid,mid)==("github-copilot","device"):
        by={x.get("key"):x for x in form if isinstance(x,dict)}
        if (set(by)=={"deploymentType","enterpriseUrl"} and
                any(o.get("value")=="github.com" for o in by["deploymentType"].get("options",[]) if isinstance(o,dict))):
            return True,{"deploymentType":"github.com"}
    if (iid,mid)==("opencode","device") and len(form)==1:
        f=form[0]
        if f.get("key")=="server" and f.get("hidden") is True and f.get("default")=="https://opencode.ai/console":
            return True,{"server":"https://opencode.ai/console"}
    return False,None


def _auth_host(url,iid,method):
    from urllib.parse import urlsplit
    check(isinstance(url,str) and 0<len(url)<=8192 and
          all(ord(x)>=33 and ord(x)!=127 for x in url) and "\\" not in url,"oauth-origin")
    try:
        u=urlsplit(url)
        check(u.scheme=="https" and u.hostname in _OAUTH.get((iid,method),set()) and
              u.username is None and u.password is None and u.port in (None,443),"oauth-origin")
    except ValueError:
        raise EngineError("oauth-origin") from None
    return u.hostname
