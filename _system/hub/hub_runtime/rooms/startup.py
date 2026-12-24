"""Profile-scoped, explicit opt-in for a fresh text-only room on launch.
No conversation or folder survives. Opted-in directory writers are Windows user-sealed.
"""
from __future__ import annotations
from pathlib import Path
import json
import os
import re
import secrets
import tempfile
import threading
from fastapi import HTTPException
from hub_runtime.rooms.transport import PROVIDER, BIN, TransportError, seal, publish

SETUP_PATH = "/api/v5/rooms/tunnel/setup"
NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
KEY = re.compile(r"[0-9a-f]{32}")


def invalid():
    raise HTTPException(400, "Перевірте адресу HTTPS і порт окремого шлюзу.")


def managed_origin(value, port, hub_port):
    # Owner-supplied HTTPS authority only. Never fetch arbitrary URLs in the
    # Hub, handle provider credentials, accept query strings, or launch a proxy.
    if not isinstance(value, str) or type(port) is not int or not (1024 <= port <= 65535):
        invalid()
    if port in (hub_port, 50165):
        invalid()
    origin = value.strip().lower().removesuffix("/")
    if not origin.startswith("https://") or len(origin) > 261:
        invalid()
    host = origin[8:]
    labels = host.split(".")
    if (len(labels) < 2 or any(not NAME.fullmatch(part) for part in labels) or
            not re.fullmatch(r"[a-z]{2,63}", labels[-1]) or
            labels[-1] in {"localhost","local","internal","home","lan","onion"} or
            host == "trycloudflare.com" or host.endswith(".trycloudflare.com")):
        invalid()
    return origin


def normalize(payload, hub_port):
    if type(payload) is not dict or type(payload.get("version")) is not int:
        invalid()
    if "receipt" in payload:
        # Retain just a fingerprint of the last exact record that this installation
        # verified. It cannot decrypt a previous address or authorize a new write.
        clean=payload.copy()
        receipt=clean.pop("receipt")
        if not isinstance(receipt,str) or not re.fullmatch("[0-9a-f]{64}",receipt):
            invalid()
        return {**normalize(clean,hub_port),"receipt":receipt}
    if payload["version"] == 2:
        # Separate version and consent for the SSH provider, never inferred
        # from an old Cloudflare or Hub publishing setting.
        fields = {"version", "scope", "enabled", "mode", "origin", "port",
                  "directory_id", "directory", "protected"}
        if (set(payload) != fields or payload["scope"] != "chat-only" or
                payload["enabled"] is not True or payload["mode"] != PROVIDER or
                payload["origin"] != "" or type(payload["port"]) is not int or payload["port"] or
                not isinstance(payload["directory_id"], str) or not KEY.fullmatch(payload["directory_id"])):
            invalid()
        url, wrapped = payload["directory"], payload["protected"]
        if (not isinstance(url, str) or not isinstance(wrapped, str) or
                bool(url) != bool(wrapped) or
                (url and not (BIN.fullmatch(url) and re.fullmatch("[a-zA-Z0-9+/=]{32,1536}", wrapped)))):
            invalid()
        return payload.copy()

    if payload["version"] != 1 or payload.get("scope") != "chat-only":
        invalid()
    if set(payload) != {"version", "scope", "enabled", "mode", "origin", "port", "directory_id"}:
        invalid()
    if type(payload["enabled"]) is not bool or payload["mode"] not in ("quick", "managed"):
        invalid()
    if not isinstance(payload["directory_id"], str) or not KEY.fullmatch(payload["directory_id"]):
        invalid()
    if payload["mode"] == "managed":
        origin = managed_origin(payload["origin"], payload["port"], hub_port)
        if origin != payload["origin"]:
            invalid()
    elif payload["origin"] or payload["port"] != 0:
        invalid()
    return payload.copy()


class Startup:
    def __init__(self, rooms):
        self.rooms = rooms
        self.blocked = bool(getattr(rooms.hub, "room_public_disabled", False))
        self.closing = False
        self.pending = None
        self.reconnect = None
        self.reconnect_attempts = 0
        self.receipt = ""
        self.failure = ""
        self.thread = None
        self.io = threading.RLock()
        hub = rooms.hub
        suffix = "." + hub.profile if hub.profile else ""
        self.path = Path(hub.paths.data) / ("room-startup" + suffix + ".json")
        self.plan = {"version":1, "scope":"chat-only", "enabled":False, "mode":"quick",
                     "origin":"", "port":0, "directory_id":secrets.token_hex(16)}
        try:
            if self.path.is_file():
                if self.path.is_symlink() or self.path.stat().st_size > 2048:
                    raise ValueError()
                saved = normalize(json.loads(self.path.read_text("utf-8")), hub.port)
                # Only this version records explicit localhost.run consent.
                # Legacy plans remain untouched on disk but cannot authorize
                # a provider, a listener or a retry in a new process.
                self.receipt = saved.get("receipt","")
                if saved["version"] == 2:
                    self.plan = saved
                elif saved["enabled"]:
                    self.failure = "legacy-inactive"
        except (OSError, UnicodeError, ValueError, HTTPException):
            self.failure = "invalid-settings"

    def state(self):
        with self.rooms.lock:
            return {**{k:v for k,v in self.plan.items() if k not in ("protected","receipt")}, "blocked":self.blocked, "starting":bool(self.pending),
                    "reconnecting":self.reconnect is not None,
                    "failure":self.failure}

    def _save(self, plan):
        # An isolated file distinguishes this explicit decision from global Hub
        # defaults and prevents a legacy profile from authorizing an exposure.
        settings = normalize({**plan,**({"receipt":self.receipt} if self.receipt else {})}, self.rooms.hub.port)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.path.parent,
                                             prefix=".room-setup-", delete=False) as f:
                tmp = Path(f.name)
                json.dump(settings, f, ensure_ascii=False, separators=(",", ":"))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except OSError:
            if tmp:
                tmp.unlink(missing_ok=True)
            raise HTTPException(500, "Не вдалося зберегти налаштування тунелю.") from None
        self.plan, self.failure = settings, ""

    def configure(self, request, payload):
        action = payload.get("action")
        r = self.rooms
        r._owner(request, allow_stop=action == "disable")
        with self.io:
            if action == "disable":
                # Stop immediately, even if the following settings write fails.
                self.stop()
                with r.lock:
                    self._save({"version":1, "scope":"chat-only", "enabled":False, "mode":"quick",
                                "origin":"", "port":0, "directory_id":secrets.token_hex(16)})
            elif action == "enable" and payload.get("mode") == PROVIDER:
                if self.blocked or self.closing:
                    raise HTTPException(423, "Запуск без тунелю забороняє віддалений доступ.")
                if (payload.get("confirm_localhost") is not True or payload.get("confirm_startup_chat") is not True
                    or set(payload) - {"action", "mode", "confirm_localhost", "confirm_startup_chat",
                                       "confirm_directory", "directory", "security_key"}):
                    raise HTTPException(400, "Підтвердьте автозапуск кімнати лише для чату.")
                directory = payload.get("directory", "")
                writer = payload.get("security_key", "")
                identity = secrets.token_hex(16)
                protected = ""
                if not isinstance(directory,str) or not isinstance(writer,str):
                    invalid()
                if directory or writer:
                    if payload.get("confirm_directory") is not True or not BIN.fullmatch(directory):
                        raise HTTPException(400, "Перевірте адресу й ключ довідника.")
                    try:
                        protected = seal(directory, identity, writer)
                    except TransportError as exc:
                        if str(exc) == "directory-storage":
                            raise HTTPException(409, "Захищене збереження ключа недоступне.") from None
                        raise HTTPException(400, "Перевірте адресу й ключ довідника.") from None
                with r.lock:
                    if self.pending or r.channel is not None:
                        raise HTTPException(409, "Спершу зупиніть активний тунель.")
                    self._save({"version":2, "scope":"chat-only", "enabled":True, "mode":PROVIDER,
                                "origin":"", "port":0, "directory_id":identity,
                                "directory":directory, "protected":protected})
                self.begin()
            elif action == "enable":
                if self.blocked or self.closing:
                    raise HTTPException(423, "Запуск без тунелю забороняє віддалений доступ.")
                if payload.get("confirm_startup_chat") is not True or payload.get("mode") not in ("quick", "managed"):
                    raise HTTPException(400, "Підтвердьте автозапуск кімнати лише для чату.")
                if set(payload) - {"action","mode","confirm_startup_chat","confirm_managed","origin","port"}:
                    invalid()
                mode = payload["mode"]
                if mode == "managed":
                    if payload.get("confirm_managed") is not True:
                        invalid()
                    port = payload.get("port")
                    origin = managed_origin(payload.get("origin"), port, r.hub.port)
                else:
                    if "origin" in payload or "port" in payload:
                        invalid()
                    origin, port = "", 0
                with r.lock:
                    if self.pending or r.channel is not None:
                        raise HTTPException(409, "Спершу зупиніть активний тунель.")
                    self._save({"version":1,"scope":"chat-only","directory_id":self.plan["directory_id"],
                                "enabled":True,"mode":mode,"origin":origin,"port":port})
                self.begin()
            elif action in ("directory", "retry-directory", "unlink-directory"):
                self._directory(action, payload)
            elif action == "retry":
                if not self.plan["enabled"] or self.blocked or self.closing:
                    invalid()
                self.begin()
            else:
                invalid()
        return self.state()

    def _directory(self, action, payload):
        """Update discovery independently; changing a write key never replaces a chat."""
        r = self.rooms
        if self.blocked or self.closing:
            raise HTTPException(423, "Запуск без тунелю забороняє віддалений доступ.")
        plan = self.plan.copy()
        allowed = {"action", "directory_id"}
        if action == "directory":
            allowed |= {"confirm_directory", "directory", "security_key"}
        if (set(payload) != allowed or not plan["enabled"] or plan["mode"] != PROVIDER
                or payload.get("directory_id") != plan["directory_id"]):
            raise HTTPException(400, "Перевірте адресу й ключ довідника.")
        if action == "directory":
            url = payload.get("directory")
            if (payload["confirm_directory"] is not True or not isinstance(url, str)
                    or not BIN.fullmatch(url) or plan["directory"] and url != plan["directory"]):
                raise HTTPException(400, "Перевірте адресу й ключ довідника.")
            try:
                protected = seal(url, plan["directory_id"], payload["security_key"],
                                 previous=plan if plan["directory"] else None)
            except TransportError as exc:
                if str(exc) == "directory-storage":
                    raise HTTPException(409, "Захищене збереження ключа недоступне.") from None
                raise HTTPException(400, "Перевірте адресу й ключ довідника.") from None
            plan.update(directory=url, protected=protected)
        elif not plan.get("directory"):
            raise HTTPException(400, "Перевірте адресу й ключ довідника.")
        elif action == "unlink-directory":
            plan.update(directory="", protected="")
        with r.lock:
            ch = r.channel
            if (self.pending or self.closing or (ch and
                    (ch.registry_state == "pending" or ch.refreshing or ch.provider != PROVIDER or
                     not ch.startup_room or ch.directory_id != plan["directory_id"] or not ch.active()))):
                raise HTTPException(409, "Кімната недоступна.")
            if action == "retry-directory" and not ch:
                raise HTTPException(409, "Кімната недоступна.")
            if action != "retry-directory":
                self._save(plan)
            if ch:
                ch.registry_url = ch.reader = ""
                ch.next_check = 0
                ch.registry_state = "pending" if plan["directory"] else "off"
                if plan["directory"]:
                    threading.Thread(target=publish, args=(ch, plan), daemon=True,
                                     name="room-directory").start()
            r._event("Стан довідника кімнати оновлено.")

    def _cancel_reconnect(self):
        timer, self.reconnect = self.reconnect, None
        if timer is not None:
            timer.cancel()

    def recover(self, channel, reason):
        """Reconnect only the opted-in address. Never revive a room or extend its lease."""
        r, plan = self.rooms, self.plan
        with r.lock:
            if (reason not in ("transport-closed", "address-changed") or self.closing or self.blocked
                    or self.pending or self.reconnect or r.channel or not r._active()
                    or self is not r.startup or not plan.get("enabled") or plan.get("version") != 2
                    or plan.get("mode") != PROVIDER or not channel.startup_room
                    or channel.provider != PROVIDER or not channel.url or channel.room.folder
                    or channel.room.owner != r._owner_hash() or not channel.room.owner
                    or r.rooms.get(channel.room.id) is not channel.room
                    or channel.directory_id != plan["directory_id"] or self.reconnect_attempts >= 3):
                return False
            delay = (3, 9, 24)[self.reconnect_attempts]
            if channel.deadline <= r.now() + delay + 15:
                return False
            def resume():
                with r.lock:
                    if self.reconnect is not timer:
                        return
                    self.reconnect = None
                    if (self is not r.startup or r.rooms.get(channel.room.id) is not channel.room
                            or channel.room.owner != r._owner_hash() or not r._active()
                            or self.plan["directory_id"] != channel.directory_id
                            or channel.deadline <= r.now()+15 or channel.room.deadline):
                        return
                    self.begin(deadline=channel.deadline)
            timer = self.reconnect = threading.Timer(delay, resume)
            self.reconnect_attempts += 1
            timer.name, timer.daemon = "room-reconnect", True
            timer.start()
            return True

    def maintain(self, channel):
        """Background refresh for our single encrypted directory entry; no second listener."""
        r = self.rooms
        with r.lock:
            now = r.now()
            if (self.closing or self.blocked or self.pending or self is not r.startup
                    or channel.provider != PROVIDER or not channel.startup_room
                    or not self.plan.get("enabled") or not self.plan.get("directory")
                    or self.plan["directory_id"] != channel.directory_id
                    or channel.registry_state not in ("verified", "pending", "directory-failed", "directory-readback")
                    or channel.refreshing or not channel.next_check or now < channel.next_check or channel.deadline <= now + 30
                    or not channel.active()):
                return False
            channel.next_check = 0
            # A slow refresh must not drop the last verified URL or the invitation.
            # Configuration changes are serialized with this background worker.
            channel.refreshing = True
            def refresh(plan):
                try:
                    publish(channel, plan)
                finally:
                    with r.lock:
                        channel.refreshing = False
            threading.Thread(target=refresh, args=(self.plan.copy(),), daemon=True,
                             name="room-directory-refresh").start()
            return True

    def begin(self, *, deadline=None):
        r = self.rooms
        with r.lock:
            if not self.plan["enabled"] or self.blocked or self.closing:
                return False
            if not r._active() or not r._owner_hash():
                self.failure = "locked"
                return False
            if self.pending or r.channel is not None:
                return False
            self._cancel_reconnect()
            if deadline is None:
                self.reconnect_attempts = 0
            self.failure = ""
            self.pending = cancel = threading.Event()
            self.thread = threading.Thread(target=self._run, args=(cancel,self.plan.copy(),deadline),
                                           name="room-start", daemon=True)
            self.thread.start()
            return True

    def _run(self, cancel, plan, deadline=None):
        from hub_runtime.rooms.gateway import Channel, verified_client
        r = self.rooms
        last = ""
        try:
            client = None
            if plan["mode"] == "quick":
                try:
                    client = verified_client(Path(r.hub.paths.workspace))
                except (OSError, HTTPException):
                    last = "missing-client"
                    return
            # No fallback to a different provider. Retry only before any
            # address has been advertised; never revive an issued session.
            for delay in ((0, 3, 6) if plan["mode"] in ("quick", PROVIDER) else (0,)):
                if cancel.wait(delay):
                    return
                with r.lock:
                    if cancel.is_set() or self.closing or self.pending is not cancel or r.channel:
                        return
                    if not r._active() or not r._owner_hash():
                        last = "locked"
                        return
                    name = "Agent chat" if r.hub.config.get("language") == "en" else "Чат з агентом"
                    if deadline is not None and deadline <= r.now()+10:
                        last = "room-expired"
                        return
                    room = r.allocate(name)
                    ch = Channel(r,room)
                    if deadline is not None:
                        ch.deadline = min(ch.deadline, deadline)
                    room.deadline = ch.deadline
                    ch.startup_room = True
                    ch.provider = plan["mode"]
                    if plan.get("directory"):
                        ch.registry_state = "pending"
                    ch.directory_id = plan["directory_id"]
                    ch.origin, ch.port = plan["origin"], plan["port"]
                    ch.proof = secrets.token_hex(8) if ch.origin else ""
                    r.channel = ch
                try:
                    ch.start(client)
                    if not ch.active() or cancel.is_set():
                        raise RuntimeError("closed")
                    last = ""
                    if plan.get("directory"):
                        # Publication is optional: room availability and shutdown
                        # never wait for a remote HTTPS service.
                        threading.Thread(target=publish, args=(ch,plan), daemon=True,
                                         name="room-directory").start()
                    return
                except Exception as exc:
                    ch.close()
                    with r.lock:
                        if r.rooms.get(room.id) is room:
                            del r.rooms[room.id]
                    if isinstance(exc, TransportError):
                        last = str(exc)
                        # DNS and port readiness often lag the desktop at login.
                        # Never retry identity, key exchange or client failures.
                        if last not in ("ssh-offline", "ssh-failed", "ssh-dns", "ssh-refused", "ssh-health"):
                            return
                    else:
                        last = "listener" if ch.origin else "ssh-failed" if ch.provider == PROVIDER else "quick-failed"
        except Exception:
            last = "start-failed"
        finally:
            with r.lock:
                if self.pending is cancel:
                    self.pending = None
                    if not cancel.is_set():
                        self.failure = last
                        r._event("Стан підключення кімнати оновлено.")

    def stop(self, closing=False):
        r = self.rooms
        with r.lock:
            if closing:
                self.closing = True
            if self.pending:
                self.pending.set()
                self.pending = None
            self._cancel_reconnect()
            current = r.channel
            self.failure = ""
            if current:
                current.stopping = True
        if current:
            current.close()
        if closing and self.thread and self.thread is not threading.current_thread():
            self.thread.join(2)
