"""Native host boundary. The renderer can choose a fixture, never an arbitrary server."""
import copy
from collections import deque
import os
import threading
import time
from core.opencode import OpenCode, EngineError, check, fields, VERSION, SignedOfflineRuntime
from core.engine import ADAPTER_API
from core.fixture import Fixture
from core.registry import guard


def short(value,limit):
    check(isinstance(value,str) and 0<len(value.strip())<=limit,"input")
    return value.strip()


class Bridge:
    def __init__(self,root):
        self.root=root
        self.lock=threading.RLock()
        self.lifecycle=threading.Lock()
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
        self.catalog={key:[] for key in OpenCode.SECTIONS}
        self.discovery_errors={}
        self.session_count=0
        self.recent=deque(maxlen=1000)
        self.trace=deque(maxlen=60)

    def _discover(self):
        self.catalog,self.discovery_errors=self.client.discover()
        try:
            rows=self.client.sessions().get("data")
            check(isinstance(rows,list),"session-shape")
            # First (newest 50) page, not a claim about all possible sessions.
            self.session_count=len(rows)
        except EngineError as exc:
            self.session_count=0
            self.discovery_errors["sessions"]=str(exc)

    def connect(self,engine):
        check(self.backend is None,"connected")
        check(engine in ("synthetic","opencode-offline"),"engine")
        self.engine=engine
        try:
            if engine=="opencode-offline":
                self.backend=SignedOfflineRuntime(self.root)
                self.client=self.backend.client
            else:
                work=guard(self.root/"runtime/engines/synthetic/work")
                work.mkdir(exist_ok=True,parents=True)
                self.backend=Fixture(str(work))
                self.client=OpenCode(self.backend.port,self.backend.password,os.getpid(),str(work),timeout=.65)
                self.client.handshake()
            self._discover()
            if engine=="synthetic":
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
        finally:
            with self.lock:
                self._blank()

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

    def snapshot(self):
        selected=self.sessions.get(self.selected)
        offline=self.engine=="opencode-offline"
        ok=self.connected
        if ok and offline and self.backend.proc.poll() is not None:
            self.connected=False
            self.status="stopped"
            ok=False
        discovery=dict(state=("disconnected" if not ok else "partial" if self.discovery_errors else
                    "not-configured" if offline else "ready"),
                    workspace="isolated" if offline else "synthetic",errors=self.discovery_errors,
                    sessionCount=self.session_count if offline else len(self.sessions),
                    modelCount=len(self.catalog["models"]),providerCount=len(self.catalog["providers"]),
                    agentCount=len(self.catalog["agents"]))
        capabilities=dict(discover=ok, canCreate=ok and not offline, canPrompt=ok and not offline,
                          canManageSessions=ok and not offline)
        return copy.deepcopy(dict(engine=self.engine,api=ADAPTER_API,contract=VERSION,
            capabilities=capabilities,discovery=discovery,
            connected=self.connected,status=self.status,reconnects=self.reconnects,
            catalog=self.catalog,selected=self.selected,
            sessions=[fields(s,"id","title","status","model") for s in self.sessions.values()],
            current={k:v for k,v in selected.items() if k!="recovered"} if selected else None))

    def request(self,event):
        op=event["op"]
        if op in ("connect","disconnect"):
            with self.lifecycle:
                if op=="disconnect":
                    self._disconnect()
                else:
                    with self.lock:
                        self.connect(event.get("engine"))
                with self.lock:
                    return self.snapshot()
        with self.lock:
            if op=="state":
                return self.snapshot()
            check(self.connected,"offline")
            if self.engine=="opencode-offline":
                check(self.backend.proc.poll() is None,"engine-stopped")
            if op=="discover" or (op=="list" and self.engine=="opencode-offline"):
                self._discover()
                return self.snapshot()
            # Read-only by construction: never issue a prompt, tool/permission
            # response, session write or provider auth call to a real engine.
            check(self.engine=="synthetic","inspection-only")
            api=self.client
            if op=="create":
                model=event["model"]
                check(any(p["activation"]!="disabled" and p["id"]==model["providerID"] for p in self.catalog["providers"]),"provider")
                check(any(m["enabled"] and fields(m,"id","providerID")==model for m in self.catalog["models"]),"model")
                title=short(event["title"],80)
                record=api.create(title,model)
                sid=record["id"]
                self.sessions[sid]=dict(id=sid,title=title,model=model,active=False,messages=[],queue=[],
                                        pending=[],status="idle",recovered=[],ack=None)
                self.selected=sid
            elif op=="list":
                rows=api.sessions()
                for item in rows["data"]:
                    if item["id"] in self.sessions:
                        self.sessions[item["id"]]["title"]=item["title"]
            else:
                sid=event["sid"]
                check(sid in self.sessions,"session")
                row=self.sessions[sid]
                if op=="select":
                    self.refresh(sid)
                    self.selected=sid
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
                    api.reply(sid,event["rid"],event["decision"])
                    row["pending"]=api.pending(sid)
                else:
                    raise EngineError("operation")
            return self.snapshot()

