"""Local agent rooms: in-memory capabilities, not legacy chat or hub credentials."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import threading
import time
from dataclasses import dataclass, field

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

import hub_runtime.services.guard as hub_guard
from hub_runtime.rooms.files import Folder


BASE = "/api/v5/rooms"
PEER = BASE + "/agent"
INVITE_TTL = 10 * 60
SESSION_TTL = 60 * 60
MAX_ROOMS = 16
MAX_MESSAGES = 64
MAX_TEXT = 1200
MAX_BODY = 8192
ROOM_HEADERS = ("x-room-invite", "x-room-session")
OTHER_CREDENTIALS = ("x-chat-token", "x-agent-secret", "x-chat-id", "x-agent-id", "authorization")
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache", "Referrer-Policy": "no-referrer"}


def _deny():
    raise HTTPException(403, "Немає доступу до кімнати або час доступу минув.")


def _field(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
        raise HTTPException(400, "Перевірте заповнені поля.")
    return value.strip()


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).digest()


def _local(request, hub):
    # The owner application and local tools use the same, fixed loopback authority.
    headers = request.headers
    host = "127.0.0.1:" + str(hub.port)
    origin = headers.get("origin")
    return (hub_guard.is_local_request(request)
            and headers.getlist("host") == [host]
            and (origin is None or headers.getlist("origin") == ["http://" + host])
            and headers.get("sec-fetch-site", "same-origin") in ("same-origin", "none")
            and not any(k.startswith(("x-forwarded-", "cf-")) or k in ("forwarded", "via", "x-real-ip", "x-client-ip")
                        for k in headers)
            and not request.scope.get("query_string")
            and not any(k in headers for k in OTHER_CREDENTIALS))


async def _body(request):
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Потрібен формат JSON.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BODY:
            raise HTTPException(413, "Запит завеликий.")
        data.extend(chunk)
    try:
        obj = json.loads(data.decode("utf-8"))
        if isinstance(obj, dict):
            json.dumps(obj, ensure_ascii=False).encode("utf-8")
            return obj
    except (ValueError, UnicodeError, RecursionError):
        pass
    raise HTTPException(400, "Невірний запит JSON.")


@dataclass
class Room:
    id: str
    name: str
    folder: Folder | None
    owner: bytes
    deadline: float
    invite: bytes = b""
    session: bytes = b""
    agent: str = ""
    note: str = ""
    reply: str = ""
    messages: list = field(default_factory=list, repr=False)
    epoch: str = field(default_factory=lambda: secrets.token_hex(12))
    sequence: int = 0

    @property
    def scope(self):
        return "read-only" if self.folder is not None else "chat-only"

    def reset(self):
        # A new invite must never expose the previous participant's messages.
        self.invite = self.session = b""
        self.agent = self.reply = ""
        self.messages.clear()
        self.sequence = 0
        self.epoch = secrets.token_hex(12)

    def verify(self, hub):
        if self.folder is not None:
            self.folder.verify(hub)

    def append(self, sender, body):
        text = _field(body.get("text"), MAX_TEXT)
        if any(ord(ch) < 32 and ch not in "\n\r\t" for ch in text):
            raise HTTPException(400, "Перевірте заповнені поля.")
        marker = body.get("client_id")
        if marker is not None:
            if not isinstance(marker, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{12,64}", marker):
                raise HTTPException(400, "Перевірте заповнені поля.")
            previous = next((m for m in self.messages if m["sender"] == sender and
                             m.get("client_id") == marker), None)
            if previous:
                if previous["text"] != text:
                    raise HTTPException(409, "Перевірте заповнені поля.")
                return {"ok": True, "id": previous["id"], "duplicate": True}
        self.sequence += 1
        self.messages.append({"id": self.sequence, "sender": sender, "text": text,
                              "at": int(time.time() * 1000), "client_id": marker})
        del self.messages[:-MAX_MESSAGES]
        if sender == "agent":
            self.reply = text
        return {"ok": True, "id": self.sequence}

    def history(self, after):
        if type(after) is not int or not 0 <= after <= 2**53 - 1:
            raise HTTPException(400, "Перевірте заповнені поля.")
        return {"messages": [{k:m[k] for k in ("id", "sender", "text", "at")}
                             for m in self.messages if m["id"] > after],
                "last_id": self.sequence,
                "truncated": bool(self.messages and after < self.messages[0]["id"] - 1)}

    def summary(self, now):
        state = "expired" if now >= self.deadline else "connected" if self.session else "pending"
        return {"id": self.id, "name": self.name, "path": str(self.folder.root) if self.folder else "",
                "state": state, "seconds_left": max(0, int(self.deadline - now)),
                "agent": self.agent, "note": self.note, "reply": self.reply,
                "access": self.scope, "epoch": self.epoch, "last_id": self.sequence,
                "invite_ready": bool(self.invite and now < self.deadline)}


class Rooms:
    """One invitation → one limited, one-hour agent connection. No persistence."""

    def __init__(self, hub):
        self.hub = hub
        self.rooms = {}
        self.channel = None
        self.lock = threading.RLock()
        self.now = time.monotonic

    def _owner_hash(self):
        key = self.hub.config.get("access_key") or ""
        return _digest(key) if key else b""

    def _active(self):
        store = getattr(self.hub, "security_store", None)
        return (self.hub.accepting and self.hub.config.get("accepting_connections", True)
                and store is not None and not (store.get("lock") or {}).get("locked")
                and getattr(self.hub, "_tunnel", None) is None)

    def _owner(self, request, allow_stop=False):
        h = request.headers
        if (not _local(request, self.hub) or any(k in h for k in ROOM_HEADERS)
                or len(h.getlist("x-hub-key")) != 1
                or not hmac.compare_digest(_digest(h.get("x-hub-key", "")), self._owner_hash())):
            _deny()
        if not allow_stop and not self._active():
            raise HTTPException(423, "Кімнати доступні лише в розблокованому локальному режимі без тунелю.")

    def _credential(self, request, channel=None):
        if request.method != "POST" or not self._active() or "x-hub-key" in request.headers:
            return None
        if channel is not None:
            if channel is not self.channel or not channel.active() or request.url.path != "/agent":
                return None
        elif request.url.path != PEER or not _local(request, self.hub):
            return None
        h = request.headers
        values = h.getlist("x-room-invite") + h.getlist("x-room-session")
        if len(values) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]{43}", values[0]):
            return None
        is_join = "x-room-invite" in h
        provided = _digest(values[0])
        with self.lock:
            for room in self.rooms.values():
                if channel is not None and room is not channel.room:
                    continue
                if channel is None and self.channel is not None and self.channel.room is room:
                    continue
                expected = room.invite if is_join else room.session
                if (expected and self.now() < room.deadline and room.owner == self._owner_hash()
                        and hmac.compare_digest(expected, provided)):
                    return room, is_join
        return None

    def authorized(self, request):
        # A narrowly scoped decision for the two existing HTTP guards, never a hub key.
        return self._credential(request) is not None

    def _event(self, text):
        # A non-sensitive SSE signal for the owner; never log folder paths, codes, or notes.
        self.hub.log.add("system", text, room_updated=True)

    def owner_list(self, request):
        self._owner(request)
        with self.lock:
            now = self.now()
            summaries = [{**r.summary(now), "shared": bool(self.channel and self.channel.room is r)}
                         for r in self.rooms.values() if r.owner == self._owner_hash()]
            return {"rooms": summaries[::-1]}

    def allocate(self, name, folder=None, note=""):
        with self.lock:
            owner = self._owner_hash()
            if not owner:
                _deny()
            if len(self.rooms) >= MAX_ROOMS:
                self.rooms = {k:r for k,r in self.rooms.items()
                              if r.owner == owner and r.deadline > self.now()}
            if len(self.rooms) >= MAX_ROOMS:
                raise HTTPException(409, "Спершу закрийте одну з кімнат.")
            room = Room(secrets.token_hex(12), name, folder, owner, 0, note=note)
            self.rooms[room.id] = room
            return room

    def owner_action(self, request, body):
        self._owner(request)
        action = body.get("action")
        with self.lock:
            owner = self._owner_hash()
            if action == "create":
                name = _field(body.get("name"), 80)
                note = _field(body["note"], MAX_TEXT) if body.get("note") else ""
                if body.get("chat_only") is True:
                    if body.get("confirm_chat") is not True or "path" in body:
                        raise HTTPException(400, "Перевірте заповнені поля.")
                    folder = None
                else:
                    if body.get("confirm_readonly") is not True:
                        raise HTTPException(400, "Підтвердьте доступ лише для читання.")
                    folder = Folder.grant(_field(body.get("path"), 1024), self.hub)
                room = self.allocate(name, folder, note)
            else:
                room = self.rooms.get(_field(body.get("id"), 64))
                if not room or room.owner != owner:
                    _deny()
                if action in ("messages", "send"):
                    # Bind the draft to one invitation even across navigation or a retry.
                    if body.get("epoch") != room.epoch:
                        _deny()
                    if action == "messages" and not set(body) - {"action", "id", "epoch", "after"}:
                        return {**room.history(body.get("after", 0)), "epoch": room.epoch}
                    if action != "send" or set(body) - {"action", "id", "epoch", "text", "client_id"}:
                        raise HTTPException(400, "Перевірте заповнені поля.")
                    if self.now() >= room.deadline or not (room.session or room.invite):
                        _deny()
                    result = room.append("owner", body)
                    if not result.get("duplicate"):
                        self._event("Нове повідомлення в кімнаті.")
                    return result
                if action == "revoke":
                    del self.rooms[room.id]
                    self._event("Доступ до кімнати відкликано.")
                    return {"ok": True}
                confirm = "confirm_readonly" if room.folder else "confirm_chat"
                if action != "renew" or body.get(confirm) is not True:
                    raise HTTPException(400, "Невідома дія або не підтверджено доступ.")
                if self.channel is not None and self.channel.room is room:
                    raise HTTPException(409, "Спершу вимкніть публічний тунель на головній.")
                room.verify(self.hub)
            room.reset()
            token = secrets.token_urlsafe(32)
            room.invite, room.session, room.agent, room.reply = _digest(token), b"", "", ""
            room.deadline = self.now() + INVITE_TTL
            self._event("Одноразове запрошення до кімнати готове.")
            return {"room": room.summary(self.now()), "invite": token, "endpoint": "http://127.0.0.1:" + str(self.hub.port) + PEER}

    def agent_action(self, request, body, channel=None):
        with self.lock:
            # Recheck after request parsing: competing claims, revocation and expiry are atomic.
            identity = self._credential(request, channel)
            if not identity:
                _deny()
            room, joining = identity
            room.verify(self.hub)
            action = body.get("action")
            if joining:
                if action != "join" or set(body) - {"action", "agent"}:
                    raise HTTPException(400, "Очікується дія join.")
                agent = _field(body.get("agent", "Локальний агент"), 64)
                token = secrets.token_urlsafe(32)
                room.invite, room.session, room.agent = b"", _digest(token), agent
                room.deadline = self.now() + SESSION_TTL
                if channel is not None:
                    room.deadline = min(room.deadline, channel.deadline)
                self._event("До кімнати приєднався агент через тунель." if channel else "До кімнати приєднався локальний агент.")
                return {"session": token, "expires_in": (max(0,int(room.deadline - self.now())) if channel else SESSION_TTL), "room": room.name, "note": room.note,
                        "access": room.scope, "actions": (["list", "read"] if room.folder else []) + ["messages", "reply"]}
            if action == "messages" and not set(body) - {"action", "after"}:
                return room.history(body.get("after", 0))
            if action == "reply" and not set(body) - {"action", "text", "client_id"}:
                result = room.append("agent", body)
                if not result.get("duplicate"):
                    self._event("Агент залишив відповідь у кімнаті.")
                return result
            if room.folder is None:
                raise HTTPException(400, "Лише текстовий чат.")
            if action not in ("list", "read") or set(body) - {"action", "path"}:
                raise HTTPException(400, "Підтримуються list, read, messages і reply.")
            path = body.get("path", "")
        # Slow disk operations do not block the event loop, the UI or revocation.
        result = room.folder.access(action, path, self.hub)
        with self.lock:
            if not self._credential(request, channel):
                _deny()
            return result


def register(app, hub):
    rooms = hub.rooms = Rooms(hub)
    import hub_runtime.rooms.gateway as room_gateway
    room_gateway.register(app, rooms)

    @app.get(BASE)
    def room_list(request: Request):
        return JSONResponse(rooms.owner_list(request), headers=NO_STORE)

    @app.post(BASE)
    async def room_update(request: Request):
        rooms._owner(request)
        result = await run_in_threadpool(rooms.owner_action, request, await _body(request))
        return JSONResponse(result, headers=NO_STORE)

    @app.post(PEER)
    async def room_agent(request: Request):
        if not rooms.authorized(request):
            _deny()
        result = await run_in_threadpool(rooms.agent_action, request, await _body(request))
        return JSONResponse(result, headers=NO_STORE)
