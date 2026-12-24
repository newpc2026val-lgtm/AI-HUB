"""Synthetic, in-memory HTTP/SSE peer. Never reads files, runs tools or calls a provider."""
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import itertools
import json
import os
from queue import Empty, Queue
import secrets
import threading
import time
from urllib.parse import urlsplit, parse_qs
from core.opencode import VERSION

PROVIDER="synthetic"
MODELS=("echo-test","length-test")


class Fault(Exception):
    def __init__(self,status):
        self.status=status


class Fixture:
    def __init__(self,directory,delay=.25):
        self.directory=directory
        self.delay=delay
        self.lock=threading.RLock()
        self.password=secrets.token_urlsafe(36)
        self.auth="Basic "+base64.b64encode(("opencode:"+self.password).encode()).decode()
        self.data={}
        self.listeners=set()
        self.serial=itertools.count(1)
        self.submissions=0
        self.decisions=[]
        self.closed=threading.Event()
        self.http=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.http.peer=self
        self.port=self.http.server_port
        self.thread=threading.Thread(target=self.http.serve_forever,args=(.05,),daemon=True)
        self.thread.start()

    def close(self):
        self.closed.set()
        self.drop()
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(2)

    def drop(self):
        with self.lock:
            for q in self.listeners:
                q.put(None)
            self.listeners.clear()

    def emit(self,kind,sid,**details):
        event={"id":"evt_"+str(next(self.serial)),"created":int(time.time()*1000),
               "type":kind,"data":dict(details,sessionID=sid)}
        for q in self.listeners:
            q.put(event)

    def finish(self,sid,outcome):
        entry=self.data[sid]
        entry["active"]=None
        entry["pending"]=[]
        entry["info"]["outcome"]=outcome
        extra={"reason":"user"} if outcome=="interrupted" else {}
        if outcome=="failed":
            extra["error"]={"message":"Synthetic failure"}
        self.emit("session.execution."+outcome,sid,**extra)
        if outcome!="interrupted" and entry["queue"]:
            self.start(sid)

    def start(self,sid):
        entry=self.data[sid]
        item=entry["queue"].pop(0)
        entry["active"]=item["id"]
        entry["info"].pop("outcome",None)
        text=item["payload"]["text"]
        entry["history"].append(dict(id=item["id"],type="user",text=text))
        self.emit("session.execution.started",sid)
        if text=="/permission":
            request=dict(id="per_"+str(next(self.serial)),action="read",resources=["synthetic/example.txt"])
            entry["pending"]=[dict(request,sessionID=sid)]
            self.emit("permission.asked",sid,**request)
        elif text!="/slow":
            self.generate(sid,text)

    def generate(self,sid,text):
        entry=self.data[sid]
        active=entry["active"]
        mid="msg_"+str(next(self.serial))
        content={"type":"text","text":""}
        if text!="/fail":
            entry["history"].append(dict(type="assistant",id=mid,content=[content]))
        answer=str(len(text)) if entry["info"]["model"]["id"]==MODELS[1] else text
        def run():
            for n,chunk in enumerate(("Synthetic"," · ",answer)):
                if self.closed.wait(self.delay):
                    return
                with self.lock:
                    if entry["active"]!=active:
                        return
                    if text=="/fail":
                        self.finish(sid,"failed")
                        return
                    content["text"]+=chunk
                    self.emit("session.text.delta",sid,assistantMessageID=mid,ordinal=n,delta=chunk)
                    if n==0 and text=="/reconnect":
                        self.drop()
            with self.lock:
                if entry["active"]==active:
                    self.finish(sid,"succeeded")
        threading.Thread(target=run,daemon=True).start()

    def route(self,method,path,query,body):
        def only(verb):
            if method!=verb:
                raise Fault(405)
        if path=="/api/info":
            return dict(pid=os.getpid(),version=VERSION,urls=[],paths={})
        local_assets = {
            "/api/agent": [dict(id="fixture-build",name="Test builder",mode="primary",hidden=False,
                                instructions="INTERNAL-FIXTURE-CONTENT",permissions=[])],
            "/api/command": [dict(name="fixture-help",description="Test command; never executed")],
            "/api/skill": [dict(id="fixture-check",name="Test skill",description="Fixture",
                                content="INTERNAL-FIXTURE-CONTENT",path="INTERNAL-FIXTURE-PATH")],
            "/api/mcp": [],
            "/api/integration": [dict(id="synthetic",name="Local simulator",methods=[],
                                     connections=["INTERNAL-FIXTURE-CONTENT"])]
        }
        if path in local_assets:
            only("GET")
            if query.get("location[directory]") != [self.directory]:
                raise Fault(400)
            return dict(location={"directory":self.directory},data=local_assets[path])
        if path in ("/api/provider","/api/model"):
            only("GET")
            if query.get("location[directory]")!=[self.directory]:
                raise Fault(400)
            rows=[dict(id=PROVIDER,name="Synthetic",activation="enabled",package="fixture")]
            if path.endswith("/model"):
                rows=[dict(id=k,modelID=k,providerID=PROVIDER,name=k,enabled=True,status="active") for k in MODELS]
            return dict(location={"directory":self.directory},data=rows)
        if path=="/api/session/active":
            return {"data":{sid:{"type":"running"} for sid,e in self.data.items() if e["active"]}}
        if path=="/api/session":
            if method=="GET":
                return dict(data=[e["info"] for e in self.data.values()],cursor={})
            only("POST")
            if body["model"] not in ({"id":k,"providerID":PROVIDER} for k in MODELS) or body["location"]!={"directory":self.directory}:
                raise Fault(400)
            sid="ses_"+str(next(self.serial))
            info=dict(id=sid,title=body["title"],model=body["model"],location=body["location"])
            self.data[sid]=dict(info=info,history=[],pending=[],queue=[],active=None)
            return {"data":info}
        if not path.startswith("/api/session/"):
            raise Fault(404)
        sid,_,suffix=path[13:].partition("/")
        if sid not in self.data:
            raise Fault(404)
        entry=self.data[sid]
        if not suffix:
            if method=="GET":
                return {"data":entry["info"]}
            if method=="PATCH":
                entry["info"]["title"]=body["title"]
            elif method=="DELETE" and not entry["active"] and not entry["queue"]:
                del self.data[sid]
            else:
                raise Fault(409)
            return None
        if suffix=="message":
            return {"data":entry["history"],"cursor":{}}
        if suffix=="inbox":
            return {"data":entry["queue"]}
        if suffix.startswith("inbox/"):
            only("DELETE")
            for item in entry["queue"]:
                if item["id"]==suffix[6:]:
                    entry["queue"].remove(item)
                    return None
            raise Fault(409)
        if suffix=="prompt":
            only("POST")
            if body["delivery"]!="queue" or not self.listeners:
                raise Fault(409)
            self.submissions+=1
            item=dict(id="msg_"+str(next(self.serial)),type="user",sessionID=sid,
                      payload={"text":body["text"]},delivery="queue",time={"created":int(time.time()*1000)})
            entry["queue"].append(item)
            if not entry["active"]:
                self.start(sid)
            return {"data":item}
        if suffix=="interrupt":
            only("POST")
            interrupted=bool(entry["active"])
            if interrupted:
                self.finish(sid,"interrupted")
            return {"interrupted":interrupted}
        if suffix=="permission":
            only("GET")
            return {"data":entry["pending"]}
        if suffix.startswith("permission/") and suffix.endswith("/reply"):
            only("POST")
            decision=body["decision"]
            if decision not in ("once","reject") or not entry["pending"]:
                raise Fault(409)
            r=entry["pending"][0]
            if suffix!="permission/"+r["id"]+"/reply":
                raise Fault(409)
            entry["pending"].clear()
            self.decisions.append(decision)
            self.emit("permission.replied",sid,requestID=r["id"],reply=decision)
            self.generate(sid,"Decision: "+decision)
            return None
        raise Fault(404)


class Handler(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"

    def log_message(self,*args):
        pass

    def events(self,peer):
        q=Queue()
        with peer.lock:
            peer.listeners.add(q)
        try:
            self.send_response(200)
            self.send_header("Content-Type","text/event-stream")
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            self.close_connection=True
            while not peer.closed.is_set():
                try:
                    msg=q.get(timeout=.4)
                    if msg is None:
                        break
                    chunk=b"event: message\ndata: "+json.dumps(msg).encode()+b"\n\n"
                except Empty:
                    chunk=b": ping\n\n"
                self.wfile.write(chunk)
                self.wfile.flush()
        finally:
            with peer.lock:
                peer.listeners.discard(q)

    def handle_api(self):
        peer=self.server.peer
        self.connection.settimeout(5)
        self.close_connection=True
        try:
            if not secrets.compare_digest(self.headers.get("Authorization",""),peer.auth):
                raise Fault(401)
            url=urlsplit(self.path)
            if url.path=="/api/event" and self.command=="GET":
                return self.events(peer)
            size=int(self.headers.get("Content-Length",0))
            if not 0<=size<=65536:
                raise Fault(413)
            body=json.loads(self.rfile.read(size)) if size else {}
            with peer.lock:
                value=peer.route(self.command,url.path,parse_qs(url.query),body)
                data=json.dumps(value).encode() if value is not None else b""
            # Simulate an ACK lost after acceptance. Never replay it.
            if body.get("text")=="/timeout":
                peer.closed.wait(.95)
            self.send_response(200 if data else 204)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Connection","close")
            self.end_headers()
            if data:
                self.wfile.write(data)
        except Fault as error:
            self.send_error(error.status)
        except (KeyError,ValueError,TypeError):
            self.send_error(400)
        except OSError:
            pass

    do_GET=do_POST=do_PATCH=do_DELETE=handle_api

