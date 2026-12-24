"""Explicit, temporary read-only sharing of ONE agent room.

The public listener is a separate allowlisted web app on an ephemeral loopback
port. It does not proxy requests to the local Hub. Directory metadata is
generated in memory; no secret, note, path or room name is placed in the URL.
"""
from __future__ import annotations
from pathlib import Path
import asyncio
import hashlib
import hmac
import secrets
import os
import queue
import re
import socket
import subprocess
import tempfile
import threading
import time

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from hub_runtime.rooms.sessions import _body, _digest, INVITE_TTL, NO_STORE, ROOM_HEADERS, OTHER_CREDENTIALS
from hub_runtime.rooms.startup import Startup, SETUP_PATH
from hub_runtime.rooms.transport import PROVIDER, ADDRESS, ssh_command, issued_address, startup_env, TransportError, probe_https

# https://github.com/cloudflare/cloudflared/releases/tag/2026.10.3
PUBLISHER_SHA256 = "76b2805253d0d6ffacb092a7acfbee99e7af6917835c0c5410e23f3ef5052da2"
HOST = re.compile(r"(?<!\S)https://(?=[a-z0-9-]{1,63}\.)[a-z0-9]+(?:-[a-z0-9]+)*\.trycloudflare\.com(?=\s|$)")
TUNNEL_PATH = "/api/v5/rooms/tunnel"
MAX_DURATION = 3600


def verified_client(root):
    candidates = (root / "_system" / "tools" / "cloudflared.exe",
                  root / "_system" / "data" / "cloudflared" / "cloudflared.exe",
                  root.parent / "workspace" / "_system" / "data" / "cloudflared" / "cloudflared.exe")
    for exe in candidates:
        if exe.is_file() and not exe.is_symlink() and exe.stat().st_size == 55329336:
            with exe.open("rb") as io:
                if hashlib.file_digest(io,"sha256").hexdigest() == PUBLISHER_SHA256:
                    return exe.resolve()
    raise HTTPException(409, "Не знайдено перевірений Cloudflare 2026.10.3. Див. docs/CONNECTIONS.md.")


def public_app(channel):
    # No local API, docs, CORS, middleware or generic forwarding on this port.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    def denied(status=403):
        return JSONResponse({"error":"unavailable"}, status_code=status, headers=NO_STORE)

    @app.middleware("http")
    async def boundary(request, next_handler):
        path = request.scope.get("raw_path",b"")
        if (request.method, path) not in {("GET",b"/"),("GET",b"/directory"),("POST",b"/agent")}:
            return denied(404)
        h = request.headers
        if (request.scope.get("query_string") or
            any(k in h for k in ("origin","x-hub-key", *OTHER_CREDENTIALS)) or
            h.get("sec-fetch-site","none") not in ("none","same-origin")):
            return denied()
        if request.method == "GET" and any(k in h for k in ROOM_HEADERS):
            return denied()
        # During SSH warmup the only response is a public, random health marker.
        # It is not a credential and reveals neither user nor room.
        if channel.link_check_pending and channel.link_proof and request.method == "GET":
            if path == b"/directory" and channel.eligible() and channel.rate("check"):
                return JSONResponse({"protocol":"ai-sync-room/1",
                                     "transport_probe":channel.link_proof},headers=NO_STORE)
            return denied()
        if not channel.active():
            return denied()
        if not channel.rate("agent" if request.method=="POST" else "check"):
            return denied(429)
        try:
            response = await next_handler(request)
            if response.status_code >= 400:
                return denied(response.status_code)
            return response
        except Exception:
            return denied(400)

    @app.get("/")
    @app.get("/directory")
    def directory():
        return JSONResponse(channel.directory(),headers=NO_STORE)

    @app.post("/agent")
    async def agent(request: Request):
        if channel.proof or not channel.rooms._credential(request, channel):
            return denied()
        try:
            body = await asyncio.wait_for(_body(request), 8)
        except TimeoutError:
            return denied(408)
        data = await run_in_threadpool(channel.rooms.agent_action,request,body,channel)
        if not channel.active():
            return denied()
        return JSONResponse(data,headers=NO_STORE)
    return app


class Channel:
    def __init__(self, rooms, room):
        self.rooms, self.room = rooms, room
        self.url = ""
        self.startup_room = False
        self.provider = "quick"
        self.registry_url = self.reader = ""
        self.registry_state = "off"
        self.stopping = self.refreshing = False
        self.next_check = 0
        self.origin = self.proof = self.directory_id = ""
        self.port = 0
        self.closed = threading.Event()
        self.found = threading.Event()
        self.process = self.worker = self.sock = self.scratch = None
        self.deadline = rooms.now() + MAX_DURATION
        self.lifecycle = threading.Lock()
        self.link_check_pending = False
        self.link_proof = ""
        self.link_generation = 0
        self.link_queue = None
        self.next_health = 0.0
        self.health_failures = 0
        self.budgets = {}

    def eligible(self):
        r=self.rooms
        with r.lock:
            return bool(not self.closed.is_set() and not self.stopping and r._active()
                        and (self.worker is None or not self.worker.done.is_set())
                        and r.now()<min(self.deadline,self.room.deadline)
                        and r.channel is self and r.rooms.get(self.room.id) is self.room
                        and not (self.startup_room and self.room.folder)
                        and self.room.owner==r._owner_hash())

    def rate(self, lane):
        """Tiny shared buckets. Do not trust X-Forwarded-For to key or evade them."""
        r=self.rooms
        with r.lock:
            now=r.now()
            limit,per_sec=(24,8) if lane=="agent" else (36,12)
            old,last=self.budgets.get(lane,(limit,now))
            budget=min(limit,old+max(0,now-last)*per_sec)
            self.budgets[lane]=(budget-1 if budget>=1 else budget,now)
            return budget>=1

    def active(self):
        with self.rooms.lock:
            valid = (self.url == self.origin if self.origin else
                     ADDRESS.fullmatch(self.url) if self.provider == PROVIDER else HOST.fullmatch(self.url))
            return bool(valid and not self.link_check_pending and self.eligible()
                        and (self.process is None or self.process.poll() is None))

    def directory(self):
        # Verification code proves the owner's named HTTPS route currently
        # reaches this exact isolated listener. It never authorizes an agent.
        if self.proof:
            return {"protocol":"ai-sync-room/1", "state":"verify-origin",
                    "directory_id": self.directory_id, "setup_check":self.proof}
        return {**({"transport_probe":self.link_proof,"generation":self.link_generation} if self.link_proof else {}),
                "url":self.url, "urls":[self.url], "endpoint":self.url+"/agent",
                "protocol":"ai-sync-room/1", "stable":bool(self.origin),
                "directory_id":self.directory_id, "method":"POST", "scope":self.room.scope,
                "actions":["join"] + (["list", "read"] if self.room.folder else []) + ["messages","reply"],
                "expires_in":max(0,int(min(self.deadline,self.room.deadline)-self.rooms.now()))}

    def _capture(self, proc, events=None):
        try:
            for line in iter(lambda: proc.stdout.readline(32769), ""):
                if self.closed.is_set() or self.process is not proc:
                    break
                if not line.endswith("\\n") and len(line)>32768:
                    continue
                if events is not None:
                    candidate=issued_address(line)
                    if candidate:
                        try:
                            events.put_nowait(candidate)
                        except queue.Full:
                            pass
                else:
                    match=HOST.search(line)
                    if match and not self.url:
                        self.url=match.group(0)
                        self.found.set()
                    elif match and match.group(0)!=self.url:
                        self.close("address-changed")
                        return
        finally:
            if events is None:
                self.found.set()
            if proc.stdout is not None:
                proc.stdout.close()

    def _dispose_process(self):
        proc=self.process
        self.process=None
        try:
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(3)
        finally:
            if proc is not None and proc.stdin is not None:
                proc.stdin.close()
            if self.scratch is not None:
                self.scratch.cleanup()
                self.scratch=None

    def _ssh_link(self):
        """One worker, one pinned SSH process, one unchanged loopback listener."""
        with self.lifecycle:
            self._dispose_process()
            if self.closed.is_set() or self.sock is None or not self.eligible():
                return False
            self.link_check_pending=True
            if not self.link_proof:
                self.link_proof=secrets.token_hex(20)
            self.link_queue=events=queue.Queue(maxsize=8)
            self.scratch=tempfile.TemporaryDirectory(prefix="hub-room-",ignore_cleanup_errors=True)
            base=self.scratch.name
            command=ssh_command(self.sock.getsockname()[1],base,self.closed)
            if self.closed.is_set():
                return False
            self.process=proc=subprocess.Popen(command,cwd=base,env=startup_env(base),
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                text=True,encoding="utf-8",errors="replace",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            threading.Thread(target=self._capture,args=(proc,events),name="room-address",daemon=True).start()
        until=time.monotonic()+21
        while not self.closed.is_set() and proc.poll() is None and time.monotonic()<until:
            try:
                candidate=events.get(timeout=.25)
            except queue.Empty:
                continue
            for wait in (0,.5,1.5):
                if self.closed.wait(wait) or not self.eligible():
                    return False
                if probe_https(candidate,self.link_proof):
                    return self._verified_address(candidate,proc)
        return False

    def _verified_address(self,address,proc):
        r=self.rooms
        with r.lock:
            if proc is None or not self.eligible() or self.process is not proc or proc.poll() is not None:
                return False
            if self.url!=address or self.link_check_pending:
                previous=self.link_generation
                self.url=address
                self.link_generation+=1
                if previous and self.startup_room and getattr(r.startup,"plan",{}).get("directory"):
                    self.registry_state="pending"
                    self.registry_url=self.reader=""
                    self.next_check=r.now()
            self.link_check_pending=False
            self.next_health=r.now()+75
            self.health_failures=0
            self.found.set()
            return True

    def _resume_link(self):
        # Do not replace or reopen the room, reset invitations, extend leases,
        # run a second tunnel, or reconnect after stop/lock/revoke/expiry.
        r=self.rooms
        with r.lock:
            if not self.eligible() or not self.startup_room or not self.link_proof or not self.url:
                return False
            self.link_check_pending=True
            self.registry_state="pending" if getattr(r.startup,"plan",{}).get("directory") else "off"
            self.registry_url=self.reader=""
            r._event("Відновлюється підключення до чинної кімнати.")
        for delay in (2,7,18):
            if self.closed.wait(delay) or not self.eligible() or r.now()+25>=min(self.deadline,self.room.deadline):
                return False
            try:
                if self._ssh_link():
                    r._event("З’єднання з чинною кімнатою відновлено.")
                    return True
            except TransportError as exc:
                if str(exc) in ("ssh-identity","missing-ssh","ssh-client","cancelled"):
                    return False
            except (OSError, RuntimeError):
                pass
        return False

    def start(self, exe):
        from hub_lifecycle import ApiRunner
        import uvicorn
        with self.lifecycle:
            if self.closed.is_set():
                raise RuntimeError("sharing cancelled")
            self.sock = sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            if os.name=="nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", self.port if self.origin else 0))
            sock.listen(16)
            sock.setblocking(False)
            port = sock.getsockname()[1]
            config=uvicorn.Config(public_app(self), host="127.0.0.1", port=port,
                loop="asyncio", http="h11", ws="none", lifespan="off",
                log_config=None,access_log=False,log_level="critical",proxy_headers=False,
                server_header=False,limit_concurrency=12, timeout_keep_alive=3)
            self.worker=ApiRunner(uvicorn.Server(config),sock)
            self.worker.start()
            if self.origin:
                if self.closed.is_set():
                    raise RuntimeError("sharing cancelled")
                self.url = self.origin
                self.found.set()
                threading.Thread(target=self._watch, name="managed-expiry", daemon=True).start()
                return
            if self.closed.is_set():
                raise RuntimeError("sharing cancelled")
            if self.provider != PROVIDER:
                self.scratch=tempfile.TemporaryDirectory(prefix="hub-room-",ignore_cleanup_errors=True)
                base=self.scratch.name
                command=[str(exe),"tunnel","--no-autoupdate","--protocol","http2","--url",f"http://127.0.0.1:{port}"]
                self.process=subprocess.Popen(command,cwd=base,env=startup_env(base),
                    stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                    text=True,encoding="utf-8",errors="replace",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                threading.Thread(target=self._capture,args=(self.process,),name="room-address",daemon=True).start()
        if self.provider==PROVIDER:
            if not self._ssh_link():
                raise TransportError("ssh-health")
        elif not self.found.wait(22) or not self.active():
            raise RuntimeError("No verified room address")
        threading.Thread(target=self._watch,name="room-expiry",daemon=True).start()

    def _retire_invite(self):
        r = self.rooms
        with r.lock:
            now = r.now()
            if (self.startup_room and self.provider == PROVIDER and self.room.invite
                    and not self.room.session and self.room.deadline <= now < self.deadline
                    and r.channel is self and not self.closed.is_set() and not self.stopping
                    and r.rooms.get(self.room.id) is self.room and self.room.owner == r._owner_hash()):
                self.room.reset()
                self.room.deadline = self.deadline
                r._event("Строк дії запрошення минув. Тунель залишається активним.")
                return True
            return False

    def _watch(self):
        while not self.closed.wait(0.5):
            self._retire_invite()
            if not self.active():
                if self.provider==PROVIDER and self._resume_link():
                    continue
                expired = self.rooms.now() >= min(self.deadline,self.room.deadline)
                reason = "room-expired" if expired else "transport-closed" if self.rooms._active() else "locked"
                self.close(reason)
                return
            if self.link_queue is not None:
                try:
                    candidate=self.link_queue.get_nowait()
                except queue.Empty:
                    candidate=""
                if candidate and candidate!=self.url and probe_https(candidate,self.link_proof):
                    if self._verified_address(candidate,self.process):
                        self.rooms._event("Тунель отримав нову адресу; кімната не змінилася.")
                if self.next_health and self.rooms.now()>=self.next_health:
                    healthy=probe_https(self.url,self.link_proof)
                    self.health_failures=0 if healthy else self.health_failures+1
                    self.next_health=self.rooms.now()+(75 if healthy else 12)
                    if self.health_failures>=2 and not self._resume_link():
                        self.close("transport-closed")
                        return
            if self.next_check and self.rooms.now() >= self.next_check:
                self.rooms.startup.maintain(self)

    def close(self, reason=""):
        self.closed.set()
        self.found.set()
        r = self.rooms
        with r.lock:
            self.reader = self.registry_url = ""
            if r.channel is self:
                r.channel = None
                # A stopped gateway invalidates its invitation AND session.
                was_live = r.now() < min(self.deadline, self.room.deadline)
                self.room.reset()
                self.room.deadline = 0
                service = getattr(r, "startup", None)
                if reason and service and self.startup_room and not service.closing:
                    service.failure = reason
                    if was_live and not self.stopping and not self.link_proof:
                        service.recover(self, reason)
                if self.url and service and not service.closing:
                    r._event("Стан підключення кімнати оновлено.")
        with self.lifecycle:
            try:
                self._dispose_process()
            finally:
                if self.worker is not None:
                    self.worker.stop()
                    self.worker=None
                if self.sock is not None:
                    self.sock.close()
                    self.sock=None



def status(rooms):
    ch = rooms.channel
    if not ch or ch.closed.is_set():
        service = getattr(rooms, "startup", None)
        return {"state":"pending" if service and service.pending else "off"}
    ch._retire_invite()
    if not ch.active():
        return {"state":"pending" if not ch.url or ch.link_check_pending else "off"}
    return {"state":"online","verification":"origin-pending" if ch.proof else "joined" if ch.room.session else "address-only",
            "provider":"managed" if ch.origin else ch.provider, "startup_room":ch.startup_room,
            "refreshing":ch.refreshing, "tunnel_seconds":max(0,int(ch.deadline-rooms.now())),
            "registry_state":ch.registry_state, "registry_url":ch.registry_url,
            "scope":ch.room.scope, "invite_ready":bool(ch.room.invite), "epoch":ch.room.epoch,
            "id":ch.room.id,"url":ch.url,"directory":ch.url+"/directory",
            "seconds_left":max(0,int(min(ch.deadline,ch.room.deadline)-rooms.now()))}


def update(rooms, request, body):
    rooms._owner(request, allow_stop=body.get("action")=="stop")
    if body.get("action")=="stop":
        rooms.startup.stop()
        return {"state":"off"}
    if rooms.startup.blocked or rooms.startup.closing:
        raise HTTPException(423, "Запуск без тунелю забороняє віддалений доступ.")
    if body.get("action") in ("verify", "issue"):
        with rooms.lock:
            ch = rooms.channel
            if not ch or not ch.startup_room or not ch.active() or ch.room.id != body.get("id"):
                raise HTTPException(403, "Кімната недоступна.")
            if body["action"] == "verify":
                code=body.get("setup_check")
                if (not ch.proof or not isinstance(code, str) or not re.fullmatch("[0-9a-f]{16}", code)
                        or not hmac.compare_digest(code, ch.proof)):
                    raise HTTPException(403, "Код перевірки адреси не збігається.")
                ch.proof = ""
                return status(rooms)
            room=ch.room
            if (ch.proof or room.session or room.epoch != body.get("epoch")
                    or (room.invite and body.get("replace") is not True)):
                raise HTTPException(403, "Кімната недоступна.")
            token=secrets.token_urlsafe(32)
            room.reset()
            room.invite = _digest(token)
            room.deadline = min(ch.deadline, rooms.now() + INVITE_TTL)
            rooms._event("Одноразове запрошення до кімнати готове.")
            grant = {**status(rooms), "endpoint":ch.url+"/agent", "invite":token}
            if ch.registry_state == "verified" and ch.reader:
                grant.update(directory_reader=ch.reader, directory_id=ch.directory_id)
                if ch.link_proof:
                    grant.update(relay_id=ch.link_proof,generation=ch.link_generation)
            return grant
    if body.get("action")!="start" or body.get("confirm_public_readonly") is not True:
        raise HTTPException(400,"Підтвердьте одноразовий публічний доступ лише для читання.")
    exe=verified_client(Path(rooms.hub.paths.workspace))
    with rooms.lock:
        if rooms.channel is not None or rooms.startup.pending or rooms.startup.closing:
            raise HTTPException(409,"Спершу зупиніть активний тунель.")
        room=rooms.rooms.get(body.get("id")) if isinstance(body.get("id"),str) else None
        if not room or room.owner!=rooms._owner_hash():
            raise HTTPException(403,"Кімната недоступна.")
        room.verify(rooms.hub)
        room.reset()
        token=secrets.token_urlsafe(32)
        room.invite,room.session,room.agent,room.reply=_digest(token),b"","",""
        room.deadline=rooms.now()+INVITE_TTL
        rooms.channel=ch=Channel(rooms,room)
    try:
        ch.start(exe)
        if not ch.active():
            raise RuntimeError("closed")
        rooms._event("Тимчасове підключення до однієї кімнати підготовлено.")
        return {**status(rooms),"endpoint":ch.url+"/agent","invite":token}
    except Exception as exc:
        ch.close()
        raise HTTPException(503,"Cloudflare не надав адресу. Тунель закрито. Локальне запрошення можна поновити в Кімнатах.") from exc


def register(app, rooms):
    rooms.startup = Startup(rooms)

    @app.get(SETUP_PATH)
    def setup_state(request: Request):
        rooms._owner(request, allow_stop=True)
        plan = rooms.startup.state()
        # The requested bin is only an editable suggestion in the local owner
        # dialog, never a default target, auto-publication flag or agent grant.
        if not rooms.hub.profile and not plan["blocked"] and not plan.get("directory"):
            plan["suggested_directory"] = "https://extendsclass.com/api/json-storage/bin/efbbbcb"
        return JSONResponse(plan,headers=NO_STORE)

    @app.post(SETUP_PATH)
    async def setup_write(request: Request):
        rooms._owner(request,allow_stop=True)
        result=await run_in_threadpool(rooms.startup.configure,request,await _body(request))
        return JSONResponse(result,headers=NO_STORE)

    @app.get(TUNNEL_PATH)
    def state(request: Request):
        rooms._owner(request,allow_stop=True)
        return JSONResponse(status(rooms),headers=NO_STORE)
    @app.post(TUNNEL_PATH)
    async def control(request: Request):
        rooms._owner(request,allow_stop=True)
        result=await run_in_threadpool(update,rooms,request,await _body(request))
        return JSONResponse(result,headers=NO_STORE)
