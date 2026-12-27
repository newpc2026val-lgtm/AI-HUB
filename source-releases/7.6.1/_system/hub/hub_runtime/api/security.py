"""Local Hub permissions, signed invitations and security settings."""

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from datetime import datetime

from fastapi import Request
from fastapi.responses import JSONResponse


# Authentication and permissions
# ──────────────────────────────────────────────────────────────────────
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient", "::ffff:127.0.0.1"}
CTRL = {"POST", "PUT", "PATCH", "DELETE"}
PUBLIC_PATHS = ("/api/ping", "/api/bootstrap", "/", "/favicon.ico")
OPEN_CONTROL = ("/api/v5/security/unlock", "/api/v5/security/state", "/api/v5/security/password", "/api/window/show")
CODE_RE = re.compile(r"^HUBC-[0-9A-Z]{4,24}$|^CREW-[0-9A-Z]{4,24}$")
ATTEMPT_WINDOW = 600          # секунд
ATTEMPT_LIMIT = 30            # невдач з однієї адреси за вікно
INVITE_TTL = 7 * 24 * 3600    # підписане запрошення живе тиждень


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _mask(secret):
    s = str(secret or "")
    return (s[:4] + "…" + s[-4:]) if len(s) > 10 else ("—" if not s else "…")


class Store:
    """Маленький потокобезпечний JSON-сховище для стану безпеки."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.data = self._load()

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def save(self):
        with self.lock:
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                tmp = self.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self.data, f, ensure_ascii=False, indent=1)
                os.replace(tmp, self.path)
            except Exception:
                pass

    def get(self, key, default=None):
        with self.lock:
            return self.data.get(key, default)

    def set(self, key, value):
        with self.lock:
            self.data[key] = value
        self.save()


def _hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    dk = hashlib.scrypt(str(password).encode("utf-8"), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1, dklen=32)
    return {"salt": salt, "hash": dk.hex()}


def _verify_password(password, rec):
    try:
        return hmac.compare_digest(_hash_password(password, rec.get("salt"))["hash"], rec.get("hash") or "")
    except Exception:
        return False


def _device_id(ip, ua):
    return hashlib.sha256((ip + "|" + ua).encode("utf-8", "replace")).hexdigest()[:12]


def register_security(app, hub, err=None, port=50165, ctx=None):
    """Підключити захист 6.3 до застосунку."""
    cfg = hub.config
    log = hub.log
    chats = getattr(hub, "chats", None)
    crew = getattr(hub, "crew", None)
    store = Store(os.path.join(hub.paths.data, "security.json"))

    def fail(status, detail):
        if err is not None:
            err(status, detail)
        raise RuntimeError(detail)

    # ── підписи запрошень ────────────────────────────────────────────────────
    def salt():
        s = cfg.get("security_salt") or ""
        if not s:
            s = secrets.token_hex(16)
            cfg.set("security_salt", s)
        return s

    def sign(code, exp=None):
        exp = int(exp if exp is not None else time.time() + INVITE_TTL)
        msg = f"invite:{str(code or '').upper()}:{exp}"
        return hmac.new(salt().encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()[:20] + ":%d" % exp

    def check_sig(code, sig):
        try:
            body, _, exp = str(sig or "").rpartition(":")
            if not body or not exp.isdigit() or int(exp) < time.time():
                return False
            return hmac.compare_digest(sign(code, int(exp)).split(":")[0], body)
        except Exception:
            return False

    def public_base():
        b = getattr(hub, "bridge", None)
        try:
            return (b.public_base() if b else "") or f"http://127.0.0.1:{hub.port}"
        except Exception:
            return f"http://127.0.0.1:{hub.port}"

    def invite_link(code):
        code = str(code or "").upper()
        return f"{public_base()}/cli?code={code}&s={sign(code)}"

    hub.security_sign = sign
    hub.security_invite_link = invite_link

    def find_invite(code):
        code = str(code or "").strip().upper()
        if not CODE_RE.match(code):
            return None
        if chats is not None:
            c = chats.by_code(code)
            if c:
                return c
        if crew is not None:
            try:
                return crew.by_code(code)
            except Exception:
                return None
        return None

    # ── пристрої / спроби ────────────────────────────────────────────────────
    def touch_device(ip, ua, local, trusted=False, ok=True, path=""):
        with store.lock:
            devs = store.data.setdefault("devices", {})
            did = _device_id(ip, ua)
            d = devs.get(did) or {"id": did, "ip": ip, "ua": ua[:180], "first_seen": _now(), "count": 0}
            last = d.get("last_ts") or 0
            d["count"] = int(d.get("count") or 0) + 1
            d["last_seen"] = _now()
            d["last_path"] = path[:120]
            d["local"] = bool(local)
            if trusted:
                d["trusted"] = True
            if time.time() - last > 5:
                d["last_ts"] = time.time()
                devs[did] = d
                if len(devs) > 60:
                    for k in sorted(devs, key=lambda x: devs[x].get("last_ts") or 0)[:len(devs) - 60]:
                        devs.pop(k, None)
            else:
                devs[did] = d
        return did

    def record_attempt(ip, kind, detail=""):
        with store.lock:
            att = store.data.setdefault("attempts", [])
            att.append({"ts": _now(), "ts_num": time.time(), "ip": ip, "kind": kind, "detail": str(detail)[:160]})
            if len(att) > 400:
                del att[:-300]
            store.data["attempts"] = att
        try:
            log.add("security", f"Відмова доступу: {kind} · {ip} · {str(detail)[:120]}", "denied", client=ip)
        except Exception:
            pass

    def recently_flooded(ip):
        with store.lock:
            att = [a for a in (store.data.get("attempts") or []) if a.get("ip") == ip and time.time() - (a.get("ts_num") or 0) < ATTEMPT_WINDOW]
        return len(att) >= ATTEMPT_LIMIT

    def is_trusted(ip, ua):
        with store.lock:
            d = (store.data.get("devices") or {}).get(_device_id(ip, ua)) or {}
        return bool(d.get("trusted"))

    def lock_state():
        return dict(store.get("lock") or {})

    def set_locked(on, reason=""):
        st = {"locked": bool(on), "since": _now() if on else "", "reason": reason}
        store.set("lock", st)
        try:
            log.add("security", ("Програму заблоковано" if on else "Програму розблоковано") + (f" ({reason})" if reason else ""),
                    "warn" if on else "ok")
        except Exception:
            pass
        return st

    def propagate():
        """Оновити локальне розширення."""
        out = {}
        try:
            out["extension"] = hub.write_ext_config()
        except Exception as e:
            out["extension"] = f"error: {e}"
        # Only the extension receives local Hub updates. Public room
        # discovery is isolated, and has its own explicit credentials.
        return out

    # ── middleware ──────────────────────────────────────────────────────────
    def inject_key(request):
        """Дозволити запит із токеном чату/агента, не вимагаючи глобального ключа."""
        try:
            raw = [(k, v) for (k, v) in request.scope["headers"] if k.lower() != b"x-hub-key"]
            raw.append((b"x-hub-key", (cfg.get("access_key") or "").encode()))
            request.scope["headers"] = raw
            return True
        except Exception:
            return False

    @app.middleware("http")
    async def security63(request, call_next):
        try:
            return await _guard(request, call_next)
        except Exception as exc:
            log.add("security", f"Помилка перевірки доступу: {type(exc).__name__}", "error")
            return JSONResponse({"detail": "Не вдалося перевірити доступ."}, status_code=500)

    async def _guard(request, call_next):
        path = request.url.path
        method = request.method.upper()
        if method == "OPTIONS":
            return await call_next(request)
        # 6.6: за тунелем УСІ запити приходять із 127.0.0.1 — тому «локальність»
        # визначаємо не за адресою сокета, а за наявністю заголовків тунелю.
        # Інакше зовнішній агент вважався локальним, і ліміт спроб та замок
        # віддаленого керування мовчки не діяли.
        try:
            import hub_runtime.services.guard as hub_guard
            client = hub_guard.ip_of(request)
            local = hub_guard.is_local_request(request)
        except Exception:
            client = (request.client.host if request.client else "") or "?"
            local = client in LOCAL_HOSTS or client.startswith("127.")
        client = client.split("%")[0]
        hdrs = {}
        try:
            for k, v in request.scope.get("headers") or []:
                hdrs[k.decode("latin-1").lower()] = v.decode("latin-1")
        except Exception:
            pass
        ua = hdrs.get("user-agent", "")
        key = hdrs.get("x-hub-key") or ""     # 6.6: лише заголовок (query осідає в журналах тунелю)
        agent = hdrs.get("x-agent-secret") or ""
        ctok = hdrs.get("x-chat-token") or ""
        key_ok = False
        try:
            key_ok = bool(key) and hub.check_key(key)
        except Exception:
            key_ok = False
        chat_obj = None
        agent_obj = None
        if chats is not None:
            if agent:
                try:
                    agent_obj = chats.by_token(agent)
                except Exception:
                    agent_obj = None
            if ctok or (agent and not agent_obj):
                try:
                    chat_obj = chats.by_token(ctok or agent)
                except Exception:
                    chat_obj = None
        scoped = bool(agent_obj or chat_obj)
        lobby = cfg.get("agent_lobby_token") or ""
        if not scoped and agent and lobby and path == "/api/v5/agent/cmd" and hmac.compare_digest(agent, lobby):
            scoped = True          # 6.5: загальний AI_SYNC_HUB_AGENT.md — агент створює собі чат
        if not scoped and agent and crew is not None:
            scoped = bool(crew.by_secret(agent))

        q = request.query_params
        code = (q.get("code") or "").strip().upper()
        sig_ok = bool(code) and check_sig(code, q.get("s"))
        tok_ok = bool(q.get("t")) and chats is not None and bool(chats.by_token(q.get("t")))

        if recently_flooded(client) and not local and not key_ok:
            return JSONResponse({"detail": "Забагато невдалих спроб. Зачекайте кілька хвилин."}, status_code=429)

        # 1) /cli — лише локально, за ключем або за підписаним посиланням
        if path.startswith("/cli"):
            if lock_state().get("locked"):
                return JSONResponse({"detail": "Програму заблоковано.", "locked": True}, status_code=423)
            target = find_invite(code) if code else None
            token_chat = chats.by_token(q.get("t")) if tok_ok else None
            token_matches = bool(token_chat and (not code or token_chat.get("code") == code))
            allowed = token_matches or (bool(target) and (local or key_ok or sig_ok))
            if allowed:
                if not target:
                    return await call_next(request)
                if sig_ok and not key_ok and not local:
                    touch_device(client, ua, local, ok=True, path=path)
                    try:
                        log.add("security", f"Запрошення видано за підписом ({code}) для {client}", "ok", client=client)
                    except Exception:
                        pass
                return await call_next(request)
            if target:
                record_attempt(client, "cli-без-підпису", code)
                return JSONResponse({"detail": "Запрошення потребує підпису. Візьміть посилання в програмі AI Sync Hub (Налаштування → Безпека)."},
                                    status_code=403)
            record_attempt(client, "cli-код", code or "—")
            return await call_next(request)      # хаб відповість своїм 404-скриптом

        # Токен агента не дає доступу до ключів та налаштувань власника.
        if scoped and path.startswith("/api/") and not path.startswith("/api/v5/agent/"):
            return JSONResponse({"detail": "Токен дозволяє лише API агента."}, status_code=403)

        # Одноразове універсальне запрошення може створити чат без глобального X-Hub-Key.
        enroll_ok = False
        if method == "POST" and path == "/api/v5/agent/enroll":
            try:
                enroll_body = await request.json()
                supplied = str(enroll_body.get("invite_token") or "")
                current = str(getattr(hub, "shared_invite_token", "") or "")
                enroll_ok = bool(supplied and current and hmac.compare_digest(supplied, current))
            except Exception:
                enroll_ok = False
            if not enroll_ok:
                record_attempt(client, "універсальне-запрошення", "невірний одноразовий токен")
                return JSONResponse({"detail": "Запрошення недійсне або вже використане."}, status_code=403)

        # Перший запуск за підписом працює без глобального ключа.
        signed_start = False
        if method == "POST" and path in ("/api/v5/agent/start", "/api/v5/agent/cmd"):
            try:
                body = await request.json()
            except ValueError:
                return JSONResponse({"detail": "Невірний JSON."}, status_code=400)
            start_code = str(body.get("code") or "").strip().upper()
            signed_start = bool(find_invite(start_code)) and check_sig(start_code, body.get("s") or body.get("signature"))
            if path.endswith("/cmd"):
                argv = body.get("argv") or ["help"]
                signed_start = signed_start and argv[0] in ("start", "help", "--help", "-h")

        if (scoped or signed_start or enroll_ok) and not key_ok:
            if not inject_key(request):
                return JSONResponse({"detail": "Не вдалося авторизувати токен."}, status_code=401)

        # 3) публічні GET-маршрути картки хаба
        if path in PUBLIC_PATHS:
            return await call_next(request)

        authed = key_ok or scoped or signed_start or enroll_ok

        # 4) замок власника
        st = lock_state()
        if st.get("locked") and path not in OPEN_CONTROL:
            if method in CTRL or path.startswith("/cli"):
                return JSONResponse({"detail": "Програму заблоковано. Розблокуйте в Налаштуваннях → Безпека.", "locked": True}, status_code=423)

        # 5) віддалене керування лише з довіреного пристрою
        if not local and authed and method in CTRL and cfg.get("remote_lock", True):
            if not scoped and not signed_start and not enroll_ok and not is_trusted(client, ua):
                did = touch_device(client, ua, local, ok=False, path=path)
                record_attempt(client, "віддалене-керування", f"{method} {path}")
                return JSONResponse({"detail": "Керування з іншого пристрою вимкнено. Додайте пристрій у Налаштуваннях → Безпека "
                                              f"(ID {did}).", "device_id": did, "remote_lock": True}, status_code=403)

        # 6) невдалий ключ фіксуємо (сама перевірка — у hub_api)
        # The local room has a separate credential; never promote it to a global key.
        room_ok = (path == "/api/v5/rooms/agent" and method == "POST" and local
                   and getattr(hub, "rooms", None) is not None and hub.rooms.authorized(request))
        if not authed and method in CTRL and not key and not room_ok:
            record_attempt(client, "без ключа", f"{method} {path}")

        response = await call_next(request)
        try:
            touch_device(client, ua, local, ok=response.status_code < 400, path=path)
        except Exception:
            pass
        return response

    # ── API безпеки ─────────────────────────────────────────────────────────
    def state():
        st = lock_state()
        with store.lock:
            devs = sorted((store.data.get("devices") or {}).values(), key=lambda d: d.get("last_seen") or "", reverse=True)[:40]
            att = list(reversed((store.data.get("attempts") or [])[-40:]))
        hist = cfg.get("key_history") or []
        return {
            "ok": True, "version": __name__,
            "lock": {"locked": bool(st.get("locked")), "since": st.get("since", ""), "reason": st.get("reason", ""),
                     "password": bool(store.get("password"))},
            "remote_lock": bool(cfg.get("remote_lock", True)),
            "hide_directory_card": bool(cfg.get("hide_directory_card", False)),
            "invite_show_key": bool(cfg.get("invite_show_key", True)),
            "key": {"fingerprint": _mask(cfg.get("access_key")), "rotated_at": cfg.get("key_rotated_at") or "",
                    "history": [{"index": i, "fingerprint": _mask(h.get("key")), "retired": h.get("retired", "")} for i, h in enumerate(hist)]},
            "invite": {"ttl_days": round(INVITE_TTL / 86400, 1), "signed": True},
            "devices": devs, "attempts": att,
            "client_local_hint": "Пристрої з 127.0.0.1 — це цей ПК (програма, розширення).",
        }

    @app.get("/api/v5/security/state")
    def security_state():
        return state()

    @app.post("/api/v5/security/remote-lock")
    async def security_remote_lock(request: Request):
        b = await request.json()
        if "on" in b:
            cfg.set("remote_lock", bool(b["on"]))
        if "hide_directory_card" in b:
            cfg.set("hide_directory_card", bool(b["hide_directory_card"]))
        if "invite_show_key" in b:
            cfg.set("invite_show_key", bool(b["invite_show_key"]))
        log.add("security", f"Віддалене керування: {'дозволено' if cfg.get('remote_lock', True) else 'лише довірені пристрої'}", "ok")
        return {"ok": True, "remote_lock": bool(cfg.get("remote_lock", True))}

    @app.post("/api/v5/security/trust")
    async def security_trust(request: Request):
        b = await request.json()
        did = str(b.get("device_id") or "").strip()
        with store.lock:
            devs = store.data.get("devices") or {}
            if did not in devs:
                return JSONResponse({"detail": "Невідомий пристрій."}, status_code=404)
            devs[did]["trusted"] = bool(b.get("trusted", True))
            store.data["devices"] = devs
        store.save()
        log.add("security", f"Пристрій {did}: {'довірений' if b.get('trusted', True) else 'недовірений'}", "ok")
        return {"ok": True}

    @app.post("/api/v5/security/password")
    async def security_password(request: Request):
        b = await request.json()
        new = str(b.get("new") or "")
        old = str(b.get("old") or "")
        rec = store.get("password")
        if rec and not _verify_password(old, rec):
            record_attempt((request.client.host if request.client else "?"), "пароль", "невірний старий пароль")
            return JSONResponse({"detail": "Невірний поточний пароль."}, status_code=403)
        if len(new) < 6:
            return JSONResponse({"detail": "Пароль — мінімум 6 символів."}, status_code=400)
        store.set("password", _hash_password(new))
        log.add("security", "Пароль керування встановлено", "ok")
        return {"ok": True}

    @app.post("/api/v5/security/lock")
    async def security_lock(request: Request):
        b = await request.json()
        rec = store.get("password")
        if rec and not _verify_password(str(b.get("password") or ""), rec):
            return JSONResponse({"detail": "Невірний пароль."}, status_code=403)
        return set_locked(True, str(b.get("reason") or "вручну"))

    @app.post("/api/v5/security/unlock")
    async def security_unlock(request: Request):
        b = await request.json()
        rec = store.get("password")
        if rec and not _verify_password(str(b.get("password") or ""), rec):
            record_attempt((request.client.host if request.client else "?"), "розблокування", "невірний пароль")
            return JSONResponse({"detail": "Невірний пароль."}, status_code=403)
        return set_locked(False, "вручну")

    @app.post("/api/v5/security/revoke")
    async def security_revoke(request: Request):
        """Аварійний стоп: зупинити агентів, призупинити доступ, очистити токени чатів."""
        b = await request.json()
        rec = store.get("password")
        if rec and not _verify_password(str(b.get("password") or ""), rec):
            return JSONResponse({"detail": "Невірний пароль."}, status_code=403)
        out = {}
        try:
            hub.accepting = False
            out["accepting"] = False
        except Exception:
            pass
        try:
            killed = hub.exec_gate.kill_all() if hasattr(hub.exec_gate, "kill_all") else 0
            out["killed"] = killed
        except Exception as e:
            out["killed"] = f"error: {e}"
        try:
            if chats is not None:
                with chats.lock:
                    for c in chats.items.values():
                        c["token"] = ""
                chats._save()
                out["tokens_cleared"] = True
        except Exception as e:
            out["tokens_cleared"] = f"error: {e}"
        log.add("security", "Аварійний стоп: доступ призупинено, токени чатів очищено", "warn")
        return {"ok": True, **out}

    @app.get("/api/v5/security/key")
    def security_key_show():
        return {"key": cfg.get("access_key") or "", "fingerprint": _mask(cfg.get("access_key")),
                "rotated_at": cfg.get("key_rotated_at") or ""}

    @app.post("/api/v5/security/key/rotate")
    async def security_key_rotate():
        old = cfg.get("access_key") or ""
        new = secrets.token_hex(16)
        hist = [h for h in (cfg.get("key_history") or []) if h.get("key") != new]
        if old:
            hist.insert(0, {"key": old, "retired": _now()})
        cfg.set("key_history", hist[:5])
        cfg.set("access_key", new)
        cfg.set("key_rotated_at", _now())
        res = propagate()
        log.add("security", f"Ключ доступу згенеровано заново (старий збережено для відкату) → {_mask(new)}", "ok")
        return {"ok": True, "key": new, "fingerprint": _mask(new), "propagated": res}

    @app.post("/api/v5/security/key/restore")
    async def security_key_restore(request: Request):
        b = await request.json()
        hist = list(cfg.get("key_history") or [])
        cur = cfg.get("access_key") or ""
        pick = None
        if b.get("key"):
            pick = next((h for h in hist if h.get("key") == str(b["key"]).strip()), None)
        elif b.get("index") is not None:
            try:
                pick = hist[int(b["index"])]
            except Exception:
                pick = None
        elif hist:
            pick = hist[0]
        if not pick:
            return JSONResponse({"detail": "У історії немає такого ключа."}, status_code=404)
        rest = [h for h in hist if h.get("key") != pick.get("key")]
        if cur:
            rest.insert(0, {"key": cur, "retired": _now()})
        cfg.set("access_key", pick.get("key"))
        cfg.set("key_history", rest[:5])
        cfg.set("key_rotated_at", _now())
        res = propagate()
        log.add("security", f"Повернуто попередній ключ {_mask(pick.get('key'))}", "warn")
        return {"ok": True, "key": cfg.get("access_key"), "fingerprint": _mask(cfg.get("access_key")), "propagated": res}

    @app.post("/api/v5/security/key/propagate")
    async def security_key_propagate():
        res = propagate()
        return {"ok": True, "propagated": res}

    @app.get("/api/v5/security/invite")
    def security_invite_link(code: str = ""):
        code = (code or "").strip().upper()
        if not find_invite(code):
            return JSONResponse({"detail": "Невідомий код."}, status_code=404)
        return {"ok": True, "code": code, "link": invite_link(code), "ttl_days": round(INVITE_TTL / 86400, 1)}

    @app.post("/api/v5/security/agent-file")
    async def security_agent_file(request: Request):
        """Explicit owner action; never revive a deleted chat or an old token."""
        body = await request.json()
        cid = str(body.get("chat_id") or cfg.get("agent_file_chat_id") or "")
        chat = chats.get(cid) if chats is not None else None
        if not chat or not chat.get("token"):
            return JSONResponse({"detail": "Виберіть чинний чат доступу."}, status_code=404)
        import hub_runtime.agents.invitation as hub_agentfile
        previous = cfg.get("agent_file_chat_id")
        cfg.set("agent_file_chat_id", cid)
        try:
            if not hub_agentfile.write_agent_file(hub):
                raise RuntimeError("Файл не записано")
        except Exception:
            cfg.set("agent_file_chat_id", previous)
            raise
        log.add("security", "Файл AI_SYNC_HUB_AGENT.md оновлено для вибраного чату", "ok")
        return {"ok": True, "chat_id": cid, "filename": hub_agentfile.FILENAME}

    try:
        log.add("security", "Модуль безпеки 6.3 підключено (підписані запрошення, контроль підключень, керування ключем)", "ok")
    except Exception:
        pass
    return {"store": store, "sign": sign, "check_sig": check_sig, "invite_link": invite_link, "propagate": propagate}
