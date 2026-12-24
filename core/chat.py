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
    def __init__(self,root,*,_picker=None,_runtime_factory=None,_file_picker=None):
        self.root=root
        self._picker=_picker or _pick_folder
        self._file_picker=_file_picker or _pick_document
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
        self.read_grant=None
        self._grant_path=None
        self._session_files={}
        self._grant_signature=None
        self._session_file_signatures={}
        self._read_pins={}
        self.catalog={key:[] for key in OpenCode.SECTIONS}
        self.discovery_errors={}
        self.tool_caps={"mode":"text-only-default","default":"deny","externalFiles":False,"shell":False,"autoApprove":False}
        self.connection=dict(integrationID=None,methods=[],connectedCount=0,attempt=None)
        self._method_args={}
        self._pending_oauth=None
        self._ready_models=set()
        self.session_count=0
        self._page_count=0;self._next_page=None;self._page_seen=set()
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
            if self.engine=="opencode-workspace":
                target=max(1,self._page_count)
                seen=set();self._page_count=0;self._page_seen=set();self._next_page=None
                for _ in range(target):
                    seen.update(self._session_page(self._next_page))
                    if self._next_page is None:break
                if self._next_page is None:
                    for sid in list(self.sessions):
                        if sid not in seen:
                            self.sessions.pop(sid);self._session_files.pop(sid,None)
                            self._release_read_pin(sid)
                if self.selected not in self.sessions:self.selected=None
                self.session_count=len(self.sessions)
            else:
                rows=self.client.sessions().get("data")
                check(isinstance(rows,list),"session-shape")
                self.session_count=len(rows)
        except EngineError as exc:
            self.discovery_errors["sessions"]=str(exc)

    def _session_page(self,cursor):
        from pathlib import Path
        check(self.engine=="opencode-workspace" and self._page_count<100,"session-page-limit")
        page=self.client.sessions(cursor)
        rows=page.get("data");cursor_obj=page.get("cursor")
        check(isinstance(rows,list) and len(rows)<=500 and isinstance(cursor_obj,dict),"session-shape")
        nxt=cursor_obj.get("next")
        check(nxt is None or isinstance(nxt,str) and 0<len(nxt)<=4096 and nxt not in self._page_seen,"session-cursor")
        clean={}
        for data in rows:
            if not isinstance(data,dict) or not isinstance(data.get("metadata"),dict) or data["metadata"].get("hub.session")!="interactive-v1":continue
            loc=data.get("location")
            if not isinstance(loc,dict) or not isinstance(loc.get("directory"),str) or Path(loc["directory"])!=self._workspace_path:continue
            sid=ident(data.get("id"));model=data.get("model") or {}
            if not isinstance(model,dict) or not model.get("id") or not model.get("providerID"):continue
            clean[sid]=dict(id=sid,title=str(data.get("title",""))[:80],model=fields(model,"id","providerID","variant"),
                agent=data.get("agent"),active=False,messages=[],queue=[],pending=[],status="idle",filesState="not-requested",
                files=[],toolPolicy="none",recovered=[],ack=None)
        for k,row in clean.items():
            if k not in self.sessions:self.sessions[k]=row
            else:self.sessions[k].update({f:row[f] for f in ("title","model","agent")})
        self._page_count+=1;self._next_page=nxt
        if nxt is not None:self._page_seen.add(nxt)
        return set(clean)

    def _remote_scope(self,sid):
        # Re-check native state before any account/permission-affecting operation.
        # Never rely only on the renderer or a saved list after a restart.
        from pathlib import Path
        row=self.client.session(sid).get("data")
        check(isinstance(row,dict) and row.get("id")==sid and
              isinstance(row.get("metadata"),dict) and row["metadata"].get("hub.session")=="interactive-v1" and
              isinstance(row.get("location"),dict) and isinstance(row["location"].get("directory"),str) and
              Path(row["location"]["directory"])==self._workspace_path,"session-scope")
        rules=row.get("permissions")
        check(isinstance(rules,list) and len(rules) in (1,2) and
              rules[0]==dict(action="*",resource="*",effect="deny"),"session-policy-changed")
        if len(rules)==2:
            ask=rules[1]
            check(isinstance(ask,dict) and set(ask)=={"action","resource","effect"} and ask["action"]=="read" and
                  ask["effect"]=="ask" and isinstance(ask["resource"],str) and len(ask["resource"])<=1024 and
                  not any(x in ask["resource"] for x in "*?[]{}") and
                  Path(ask["resource"]).is_relative_to(self._workspace_path),"session-policy-changed")
            grant=self._session_files.get(sid)
            if grant:check(grant.as_posix()==ask["resource"],"session-policy-changed")
        return row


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
            try:
                if self.backend:self.backend.close()
            except BaseException:
                self._shutdown_uncertain=True
                self.connected=False;self.status="stop-failed"
                raise
            self._blank()
            raise

    def _release_read_pin(self,sid):
        ctx=self._read_pins.pop(sid,None)
        if ctx:ctx.__exit__(None,None,None)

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
                for sid in list(self._read_pins):self._release_read_pin(sid)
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
        if not row["active"]:self._release_read_pin(sid)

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
        capabilities=dict(discover=ok, canChooseWorkspace=self.backend is None and self.worker is None and not self._shutdown_uncertain, canOAuth=ok and not offline,
            canCreate=ok and not offline and ready_model, canPrompt=ok and not offline and ready_model,
            canManageSessions=ok and not offline,canChooseReadFile=ok and live,
            canAllowTools=ok and (self.engine=="synthetic" or live and self.selected in self._session_files))
        return copy.deepcopy(dict(engine=self.engine,api=ADAPTER_API,contract=VERSION,
            serviceVersion=getattr(self.backend,"version",VERSION) if ok else None,
            sessionPage={"hasMore":ok and live and self._next_page is not None and self._page_count<100,
                         "loaded":len(self.sessions),"limitReached":self._page_count>=100 and self._next_page is not None},
            toolCapabilities={**self.tool_caps,"canReviewFixture":ok and self.engine=="synthetic"},readGrant=self.read_grant,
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
            fixture_allowed=can_fixture and action=="read" and p.get("resources")==["synthetic/example.txt"]
            grant=self._session_files.get(row["id"])
            chosen=not can_fixture and grant is not None and self._exact_read(p,grant)
            allowed=fixture_allowed or chosen
            out.append(dict(id=p.get("id"),sessionID=row["id"],action=action if action in ("read","edit","write") else "unknown",
                            resources=(["synthetic/example.txt"] if fixture_allowed else [grant.name] if chosen else []),canAllowOnce=allowed))
        clean["pending"]=out
        return clean

    @staticmethod
    def _exact_read(request,grant):
        # The official policy uses one forward-slash, absolute resource. No glob,
        # file:// URI, other action, sibling or second resource is interchangeable.
        return request.get("action")=="read" and request.get("resources")==[grant.as_posix()]

    def request(self,event):
        op=event["op"]
        if op=="chooseReadFile":
            check(set(event)=={"op","workspaceId","confirm"} and event["confirm"] is True,"read-file-confirm")
            with self.lifecycle:
                with self.lock:
                    check(self.connected and self.engine=="opencode-workspace" and self.workspace and
                          event["workspaceId"]==self.workspace["id"],"read-file-scope")
                    workspace=self._workspace_path
                chosen=self._file_picker(workspace)
                with self.lock:
                    if chosen is None:self.read_grant=self._grant_path=self._grant_signature=None
                    else:
                        import secrets
                        path=_safe_document(chosen,workspace)
                        self._grant_path=path
                        self._grant_signature=_signature(path)
                        self.read_grant={"id":secrets.token_urlsafe(18),"label":path.name}
                    return self.snapshot()
        if op=="chooseWorkspace":
            check(set(event)=={"op"},"workspace-input")
            with self.lifecycle:
                with self.lock: check(self.backend is None and self.worker is None and not self._shutdown_uncertain,"disconnect-first")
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
            if op=="loadMoreSessions":
                check(set(event)=={"op","workspaceId"} and self.engine=="opencode-workspace" and self.workspace and
                      event["workspaceId"]==self.workspace["id"] and self._next_page is not None,"session-page")
                self._session_page(self._next_page);self.session_count=len(self.sessions)
                return self.snapshot()
            if op=="discover" or (op=="list" and self.engine!="synthetic"):
                self._discover()
                return self.snapshot()
            # Read-only by construction: never issue a prompt, tool/permission
            # response, session write or provider auth call to a real engine.
            check(self.engine!="opencode-offline","inspection-only")
            api=self.client
            if op=="projectInfo":
                if self.selected and self.engine=="opencode-workspace":self._remote_scope(self.selected)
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
                path=None
                if "readGrantId" in event or "confirmTools" in event:
                    check(live and self.read_grant and event.get("readGrantId")==self.read_grant["id"] and
                          event.get("confirmTools") is True,"read-file-confirm")
                    path=_safe_document(self._grant_path,self._workspace_path)
                    check(_signature(path)==self._grant_signature,"read-file-changed")
                record=api.create(title,model,agent,live,path)
                sid=record["id"]
                self.sessions[sid]=dict(id=sid,title=title,model=model,agent=agent,active=False,messages=[],queue=[],
                                        pending=[],status="idle",filesState="not-requested",files=[],toolPolicy="none",recovered=[],ack=None)
                if path is not None:
                    self._session_files[sid]=path
                    self._session_file_signatures[sid]=self._grant_signature
                    self.sessions[sid].update(toolPolicy="chosen-file",readFileLabel=path.name)
                    self.read_grant=self._grant_path=self._grant_signature=None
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
                if self.engine=="opencode-workspace" and op in ("prompt","reply","delete","rename","sessionDiff","select","switchModel","switchAgent"):
                    self._remote_scope(sid)
                if op=="revokeReadFile":
                    check(self.engine=="opencode-workspace" and sid==self.selected and self.workspace and
                          event.get("workspaceId")==self.workspace["id"] and event.get("confirm") is True,"read-file-confirm")
                    self._session_files.pop(sid,None)
                    self._session_file_signatures.pop(sid,None)
                    row.update(toolPolicy="none",readFileLabel=None)
                    # Any already-granted read may finish; its protected handle is released on completion.
                elif op=="sessionDiff":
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
                    self._session_files.pop(sid,None)
                    self._session_file_signatures.pop(sid,None)
                    self._release_read_pin(sid)
                    if self.engine=="opencode-workspace":
                        try:
                            from core.chat_drafts import handle_draft
                            handle_draft(self,dict(op="dropDraft",workspaceId=self.workspace["id"],sid=sid))
                        except (EngineError,OSError,ValueError):
                            # Upstream deletion succeeded. Never repeat it for a local cache error.
                            self.trace.append("draft-cleanup-unavailable")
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
                    check(sid==self.selected and any(x["id"]==event["rid"] for x in row["pending"]),"stale-permission")
                    decision=event.get("decision")
                    if decision=="once":
                        check(any(p["id"]==event["rid"] and p["canAllowOnce"] for p in self._current(row)["pending"]),"tools-disabled")
                        if self.engine=="opencode-workspace":
                            check(event.get("confirm") is True and self.workspace and event.get("workspaceId")==self.workspace["id"],"read-file-confirm")
                            grant=self._session_files.get(sid)
                            fresh=next((p for p in api.pending(sid) if p["id"]==event["rid"]),None)
                            check(grant and fresh and self._exact_read(fresh,grant),"tools-disabled")
                            check(_signature(grant)==self._session_file_signatures.get(sid),"read-file-changed")
                            if sid not in self._read_pins:
                                try:
                                    ctx=_pin_document(grant,self._workspace_path);ctx.__enter__()
                                    if _signature(grant)!=self._session_file_signatures.get(sid):
                                        ctx.__exit__(None,None,None)
                                        raise EngineError("read-file-changed")
                                except (OSError,EngineError):
                                    raise EngineError("read-file-unavailable") from None
                                self._read_pins[sid]=ctx
                    api.reply(sid,event["rid"],decision)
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
    clean={k:os.environ[k] for k in ("SystemRoot","WINDIR","TEMP","TMP","LOCALAPPDATA","APPDATA","ProgramData") if k in os.environ}
    proc=subprocess.run([exe,"-STA","-NoProfile","-NonInteractive","-Command",script],
        env=clean,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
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

# An exact document and an exact temporary read handle. No directory grants/globs.
def _signature(path):
    # Private memory only: identity, length and last edit of the chosen regular file.
    try:st=path.stat()
    except OSError:raise EngineError("read-file-unavailable") from None
    return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)

def _safe_document(raw,workspace):
    from pathlib import Path
    import stat
    root=_safe_folder(workspace)
    path=Path(raw)
    check(path.is_absolute() and path.is_relative_to(root) and path!=root and root==root.resolve(),"read-file-scope")
    check(path.suffix.lower() in (".txt",".md") and not any(x.startswith(".") for x in path.relative_to(root).parts)
          and not any(c in str(path.relative_to(root)) for c in '*?:"<>|[]{}') and
          not any(t in str(path.relative_to(root)).lower() for t in ("password","credential","secret","token","private-key")),"read-file-type")
    for p in [path,*path.parents]:
        st=p.lstat()
        check(not (getattr(st,"st_file_attributes",0)&1024),"read-file-link")
        if p==path:
            check(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and 0<=st.st_size<=1024*1024 and
                  not (getattr(st,"st_file_attributes",0)&(2|4)),"read-file-type")
        else:check(stat.S_ISDIR(st.st_mode),"read-file-scope")
        if p==root:break
    check(path.resolve()==path,"read-file-scope")
    return path

@contextmanager
def _pin_document(path,workspace):
    """Block pathname replacement/modification only during the approved read."""
    import _winapi as w
    path=_safe_document(path,workspace)
    handles=[]
    try:
        # The drive root is intrinsic. Each non-root directory is held without delete sharing.
        for p in list(reversed(path.parents)):
            if p==p.parent:continue
            handles.append(w.CreateFile(str(p),0x80,3,0,3,0x02000000,0))
        handles.append(w.CreateFile(str(path),0x80000000,1,0,3,0x80,0))
        check(_safe_document(path,workspace)==path,"read-file-scope")
        yield
    finally:
        for handle in reversed(handles):w.CloseHandle(handle)

def _pick_document(initial):
    import base64,subprocess
    from pathlib import Path
    exe=Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    script=("$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Windows.Forms;"
            "$d=New-Object System.Windows.Forms.OpenFileDialog;$d.Multiselect=$false;$d.CheckFileExists=$true;"
            "$d.Filter='Text documents (*.txt;*.md)|*.txt;*.md';$d.InitialDirectory=$env:HUB_SELECTED_FOLDER;"
            "$d.Title='Choose one text file for explicit read requests';"
            "try{if($d.ShowDialog() -eq 'OK'){"
            "[Console]::Write([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($d.FileName)))}}finally{$d.Dispose()}")
    env={k:os.environ[k] for k in ("SystemRoot","WINDIR","TEMP","TMP","LOCALAPPDATA","APPDATA","ProgramData") if k in os.environ}
    env["HUB_SELECTED_FOLDER"]=str(initial)
    proc=subprocess.run([exe,"-STA","-NoProfile","-NonInteractive","-Command",script],
        env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,timeout=180)
    check(proc.returncode==0 and len(proc.stdout)<8192,"read-file-picker")
    if not proc.stdout:return None
    try:return Path(base64.b64decode(proc.stdout,validate=True).decode("utf-8"))
    except (ValueError,UnicodeError):raise EngineError("read-file-picker") from None
