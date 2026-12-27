# -*- coding: utf-8 -*-
"""AI Sync Hub 4.0 — HTTP API (FastAPI). Every call is authenticated with X-Hub-Key and logged."""
import base64
import fnmatch
import hashlib
import asyncio
import os
import shutil
import time
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import hub_core as core
import hub_runtime.services.guard as hub_guard

API_VERSION = 4

# 6.6: підказки в помилках автентифікації — агенти читають саме ці тексти
# і саме через їх відсутність раніше витрачали спроби навмання.
GUARD_HINT_KEY = ("Передай ключ у заголовку X-Hub-Key. Свіжий файл AI_SYNC_HUB_AGENT.md "
                  "у папці чату вже містить правильний ключ; якщо не працює — виконай "
                  "`python3 hub.py status`, а ключ візьми у вікні AI Sync Hub: "
                  "Налаштування → Безпека.")
GUARD_HINT_HEADER = ("Ключ передається лише заголовком X-Hub-Key, не в адресі запиту — "
                     "адреса потрапляє в журнали тунелю.")
GUARD_HINT_TOKEN = ("Токен чату діє тільки для агентських маршрутів (/api/v5/agent/*). "
                    "Для решти потрібен X-Hub-Key або X-Chat-Token.")


ip_of = hub_guard.ip_of          # 6.6: спільна логіка «хто насправді прийшов»


# ─────────────────────────────────────────────────────────────────────────────
#  Request models
# ─────────────────────────────────────────────────────────────────────────────
class MessageCreate(BaseModel):
    text: str
    sender: Optional[str] = "ai"
    reply_to: Optional[int] = None
    status: Optional[str] = None
    chat: Optional[str] = ""              # 4.9: у який чат писати (без нього — активний чат вікна)
    attachments: Optional[List[Dict[str, Any]]] = None


class StatusUpdate(BaseModel):
    status: str
    reply: Optional[str] = None


class MessageEdit(BaseModel):
    text: str


class ReplyCreate(BaseModel):
    reply_to: Optional[int] = None
    text: str
    status: Optional[str] = "completed"
    chat: Optional[str] = ""


class ChatCreate(BaseModel):
    name: str
    folders: Optional[List[str]] = None
    goal: Optional[str] = ""
    agent_name: Optional[str] = ""


class ChatPatch(BaseModel):
    name: Optional[str] = None
    folders: Optional[List[str]] = None
    goal: Optional[str] = None
    agent_name: Optional[str] = None
    archived: Optional[bool] = None


class ChatMessageCreate(BaseModel):
    text: str
    sender: Optional[str] = "ai"
    reply_to: Optional[int] = None
    status: Optional[str] = None
    agent_name: Optional[str] = ""
    attachments: Optional[List[Dict[str, Any]]] = None


class ChatStatus(BaseModel):
    mid: int
    status: str
    reply: Optional[str] = None


class ChatCleanup(BaseModel):
    days: Optional[int] = None
    force: Optional[bool] = False


class ChatBind(BaseModel):
    """4.9.4: агент сам привʼязує чат за кодом HUBC-XXXX (без розширення)."""
    code: str
    agent_name: Optional[str] = ""


class ChatProgress(BaseModel):
    text: str = ""
    percent: Optional[int] = None
    active: bool = True


class ShellCommand(BaseModel):
    command: Any
    shell: Optional[Any] = True          # True/"cmd" | "powershell" | "python" | False
    timeout: Optional[int] = 60
    cwd: Optional[str] = None
    env: Optional[Dict[str, str]] = None
    detached: Optional[bool] = False
    name: Optional[str] = ""


class WriteFile(BaseModel):
    category: str
    filepath: str
    content: str
    encoding: Optional[str] = "utf-8"     # utf-8 | base64
    append: Optional[bool] = False
    mkdirs: Optional[bool] = True


class PathOp(BaseModel):
    category: str
    filepath: str
    to_category: Optional[str] = None
    to_filepath: Optional[str] = None
    overwrite: Optional[bool] = False


class SimplePath(BaseModel):
    category: str
    filepath: str = ""


class KillRequest(BaseModel):
    pid: Optional[int] = None
    name: Optional[str] = None
    tree: Optional[bool] = True


class Notify(BaseModel):
    title: Optional[str] = "AI Sync Hub"
    text: str


class Clip(BaseModel):
    text: str


class FolderAdd(BaseModel):
    name: Optional[str] = ""
    path: str


class QuestionAnswer(BaseModel):
    text: str
    by: Optional[str] = "user"
    agent: Optional[str] = ""


class QuestionAuto(BaseModel):
    agent: Optional[str] = ""
    note: Optional[str] = ""


class QuestionExtend(BaseModel):
    seconds: Optional[int] = 120


class QuestionIngest(BaseModel):
    chat_id: str
    text: str
    title: Optional[str] = ""
    agent_name: Optional[str] = ""
    url: Optional[str] = ""
    options: Optional[List[Any]] = None
    fingerprint: Optional[str] = ""
    timeout_sec: Optional[int] = 180
    wait_mode: Optional[str] = "waiting"
    parallel_note: Optional[str] = ""


# ─────────────────────────────────────────────────────────────────────────────
#  App factory
# ─────────────────────────────────────────────────────────────────────────────
_NATIVE_MODULES = frozenset(("hub.temperatures","hub.telegram","hub.mistralember","hub.skyline"))
_MODULE_IDS = _NATIVE_MODULES | {"hub.model-similarity"}


def _initialize_modules(hub):
    """Separate owner-selected registry profile; declarations are data, never imports."""
    from pathlib import Path
    from hub_modules import ModuleRegistry
    from module_catalog_remote import ModuleCatalog
    import threading
    public=getattr(hub.paths,"public_install",False) is True

    hub.module_registry = hub.module_catalog = None
    hub.module_pet_remote = None
    hub.hub_notifications = None
    hub.module_credential = None
    if not public:
        from hub_module_auth import ModuleCredential
        hub.module_credential = ModuleCredential()
    hub.module_auth_lock = threading.Lock()
    hub.module_operation_lock = threading.RLock()
    hub.module_auth_queued = False
    hub.module_auth_generation = 0
    hub.module_requested = {}
    hub.module_at_start = {}
    profile = str(hub.profile or "")
    state_dir = Path(hub.paths.data) / "modules" / ("profile-" + profile if profile else "main")
    module_root = hub.paths.workspace
    separate = {}
    pet_root = None
    if getattr(hub.paths, "public_install", False):
        loc = hub.paths.locations
        module_root = loc.public
        state_dir = loc.module_state / ("profile-" + profile if profile else "main")
        separate = {"private_root": loc.private, "catalog_root": loc.modules_catalog}
        pet_root = loc.modules_installed / ("profile-" + profile if profile else "main")
    try:
        credentials = {} if public else {
            "credential_provider":hub.module_credential.credential,
            "connection_ready":hub.module_credential.connected,
            "credential_epoch":hub.module_credential.epoch,
            "credential_rejected":hub.module_credential.reject_credential}
        catalog = ModuleCatalog(module_root, profile=profile, state_dir=state_dir,
                                private=not public, **separate, **credentials)
        registry = ModuleRegistry(module_root, state_dir=state_dir, catalog_provider=catalog.rows,
                                  install_root=getattr(hub.paths, "install_root", None),
                                  pet_installed_root=pet_root,
                                  **separate)
        requested = {mid: registry.enabled(mid) for mid in _MODULE_IDS}
        hub.module_registry, hub.module_catalog = registry, catalog
        hub.module_requested = requested
        hub.module_at_start = dict(requested)
        if public:
            try:
                from hub_notifications import HubNotifications
                hub.hub_notifications=HubNotifications(state_dir/"notifications",
                    private_root=loc.private,current_version=core.VERSION)
            except (OSError,ValueError,RuntimeError):
                hub.log.add("warning","Hub notifications unavailable","warn")
        if public and pet_root is not None:
            try:
                from pet_remote_catalog import PetRemoteCatalog
                hub.module_pet_remote=PetRemoteCatalog(
                    loc.modules_catalog/"first-party"/("profile-"+profile if profile else "main"),
                    private_root=loc.private)
            except (OSError,ValueError,RuntimeError):
                hub.log.add("warning","First-party module catalog unavailable","warn")
    except (OSError, ValueError, RuntimeError):
        # The core and legacy providers must still start even if a module
        # manifest/registry has an invalid profile. Optional modules fail closed.
        hub.log.add("warning", "Modules: local declarations unavailable", "warn")


def module_enabled(hub, mid):
    """Do not call a not-initialized native module; disabled routes close immediately."""
    current = getattr(hub, "module_requested", {})
    start = getattr(hub, "module_at_start", {})
    return bool(current.get(mid) and (mid not in _NATIVE_MODULES or start.get(mid)))


def _decorate_modules(hub, snapshot):
    requested = {row["id"]: row["enabled"] is True for row in snapshot["modules"]
                 if row["id"] in _MODULE_IDS}
    hub.module_requested = requested
    pending = []
    for row in snapshot["modules"]:
        mid = row["id"]
        desired = row["enabled"] is True
        started = bool(hub.module_at_start.get(mid)) if mid in _NATIVE_MODULES else desired
        row["effectiveEnabled"] = desired and started
        row["runtimeState"] = ("enable-pending-restart" if desired and not started else
                               "disable-pending-restart" if started and not desired else
                               "available" if desired else "disabled")
        if mid in _NATIVE_MODULES and started != desired:
            pending.append(mid)
    snapshot.update(restartRequired=bool(pending),restartRequiredIds=sorted(pending))
    return snapshot


def _module_error(detail, status=409):
    return JSONResponse({"detail":detail},status_code=status,headers={"Cache-Control":"no-store"})


def _register_modules(app, hub, ui_bridge):
    import json
    from hub_modules import ModuleError, MAX_MANIFEST
    from hub_notifications import register_notifications
    register_notifications(app,hub)

    async def body(request):
        # Authentication runs before these routes. No oversized JSON, duplicates,
        # query credentials, arbitrary URL, renderer token or event data.
        if request.headers.get("content-type","").split(";")[0].strip().lower() != "application/json":
            raise ModuleError("application/json required",415)
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw)>MAX_MANIFEST:raise ModuleError("Module request too large",413)
        def pairs(items):
            result={}
            for k,v in items:
                if k in result:raise ModuleError("Duplicate JSON member")
                result[k]=v
            return result
        try:
            data=json.loads(raw,object_pairs_hook=pairs)
        except (ValueError,UnicodeDecodeError,RecursionError):
            raise ModuleError("Invalid module request") from None
        if not isinstance(data,dict):raise ModuleError("Invalid module request")
        return data

    def notify():
        signal=getattr(ui_bridge,"modules_changed_sig",None)
        if signal is not None:
            signal.emit()

    def available():
        return hub.module_registry is not None and hub.module_catalog is not None

    @app.get("/api/modules")
    def module_state():
        if not available():return _module_error("Modules unavailable",503)
        with hub.module_operation_lock:
            try:
                before=dict(hub.module_requested)
                snapshot=_decorate_modules(hub,hub.module_registry.snapshot())
                if before!=hub.module_requested:notify()
                return JSONResponse(snapshot,headers={"Cache-Control":"no-store"})
            except (ModuleError,OSError,ValueError):
                hub.module_requested={};notify()
                return _module_error("Module state invalid",409)

    def apply_module(data):
        # Keep state mutation and publication in order across worker threads:
        # a stale GET/POST completion must never reverse a newer disable.
        with hub.module_operation_lock:
            snapshot=_decorate_modules(hub,hub.module_registry.act(data))
            notify()
            return snapshot

    @app.post("/api/modules")
    async def module_action(request: Request):
        if not available():return _module_error("Modules unavailable",503)
        try:
            data=await body(request)
            snapshot=await run_in_threadpool(apply_module,data)
            return JSONResponse(snapshot,headers={"Cache-Control":"no-store"})
        except ModuleError as exc:
            return _module_error(str(exc),exc.status)
        except (OSError,ValueError):
            return _module_error("Module state unavailable",409)

    def catalogue_snapshot(view=None):
        if view is None:view=hub.module_catalog.status()
        if not hub.module_catalog.private:
            remote=getattr(hub,"module_pet_remote",None)
            first=remote.status(view.get("commit"),allow_offer=view.get("ok") is True) if remote is not None else {"status":"unavailable","autoEligible":False,"offers":[]}
            view.update(pending=False,nativeDialogAvailable=False,firstParty=first)
            return view
        with hub.module_auth_lock:
            view["pending"]=bool(hub.module_auth_queued or hub.module_credential.pending())
        view["nativeDialogAvailable"]=getattr(ui_bridge,"module_catalog_auth_sig",None) is not None
        return view

    @app.get("/api/modules/catalog")
    def module_catalog_state():
        if not available():return _module_error("Modules unavailable",503)
        return JSONResponse(catalogue_snapshot(),headers={"Cache-Control":"no-store"})

    @app.post("/api/modules/catalog")
    async def module_catalog_action(request: Request):
        if not available():return _module_error("Modules unavailable",503)
        try:
            data=await body(request)
            out=await run_in_threadpool(hub.module_catalog.action,data)
            remote=getattr(hub,"module_pet_remote",None)
            if remote is not None and out.get("ok") is True and data.get("op") in ("refresh","auto-refresh"):
                # Metadata only. The exact artifact download is a separate explicit owner route.
                await run_in_threadpool(remote.refresh,out.get("commit"),force=data["op"]=="refresh")
            view=catalogue_snapshot(out)
            ledger=getattr(hub,"hub_notifications",None)
            if ledger is not None and out.get("ok") is True and data.get("op") in ("refresh","auto-refresh"):
                try:await run_in_threadpool(ledger.record_catalog,view)
                except (ValueError,OSError,RuntimeError):pass # local notification failure cannot undo verified catalog
            return JSONResponse(view,headers={"Cache-Control":"no-store"})
        except ModuleError as exc:return _module_error(str(exc),exc.status)
        except (OSError,ValueError):return _module_error("Module catalog unavailable",409)

    @app.post("/api/modules/catalog/first-party/download")
    async def module_first_party_download(request: Request):
        from pet_host_routes import _local_origin
        from module_catalog_remote import CatalogError
        if _local_origin(request,hub,owner=True) is None:return _module_error("Local owner required",403)
        remote=getattr(hub,"module_pet_remote",None)
        if not available() or hub.module_catalog.private or remote is None:return _module_error("First-party catalog unavailable",409)
        try:
            data=await body(request)
            def download():
                current=hub.module_catalog.status()
                if current.get("ok") is not True:raise CatalogError("catalog-unavailable")
                root=remote.download(data,current.get("commit"))
                # Network never runs inside the registry lock. Re-check commit
                # before selecting the verified source after a concurrent refresh.
                with hub.module_operation_lock:
                    latest=hub.module_catalog.status()
                    if latest.get("ok") is not True or latest.get("commit")!=data["commit"]:
                        raise CatalogError("stale-revision")
                    hub.module_registry.select_pet_source(root)
                    snap=_decorate_modules(hub,hub.module_registry.snapshot())
                    notify()
                    return {"ok":True,"firstParty":remote.status(latest["commit"]),"registry":snap}
            result=await run_in_threadpool(download)
            return JSONResponse(result,headers={"Cache-Control":"no-store"})
        except ModuleError as exc:return _module_error(str(exc),exc.status)
        except CatalogError as exc:return _module_error(str(exc),409)
        except (OSError,ValueError):return _module_error("First-party download unavailable",409)

    @app.post("/api/modules/catalog/connect")
    async def module_catalog_connect(request: Request):
        if not available():return _module_error("Modules unavailable",503)
        if not hub.module_catalog.private:return _module_error("Public catalog needs no connection",409)
        try:data=await body(request)
        except ModuleError as exc:return _module_error(str(exc),exc.status)
        if set(data)!={"confirm"} or data["confirm"] is not True:
            return _module_error("Confirm native module connection",400)
        signal=getattr(ui_bridge,"module_catalog_auth_sig",None)
        if signal is None:return _module_error("Native connection dialog unavailable",409)
        with hub.module_auth_lock:
            if hub.module_auth_queued or hub.module_credential.pending() or hub.module_credential.connected():
                return _module_error("Module connection already pending or present",409)
            hub.module_auth_generation+=1
            generation=hub.module_auth_generation
            hub.module_auth_queued=True
        try:signal.emit(generation)
        except Exception:
            with hub.module_auth_lock:
                if generation==hub.module_auth_generation:hub.module_auth_queued=False
            return _module_error("Native connection dialog unavailable",409)
        return JSONResponse({"ok":True,"pending":True},headers={"Cache-Control":"no-store"})

    @app.post("/api/modules/catalog/disconnect")
    async def module_catalog_disconnect(request: Request):
        if not available():return _module_error("Modules unavailable",503)
        if not hub.module_catalog.private:return _module_error("Public catalog needs no connection",409)
        try:data=await body(request)
        except ModuleError as exc:return _module_error(str(exc),exc.status)
        if set(data)!={"confirm"} or data["confirm"] is not True:
            return _module_error("Confirm module disconnect",400)
        with hub.module_auth_lock:
            hub.module_auth_generation+=1
            hub.module_auth_queued=False
            hub.module_credential.disconnect()
        return JSONResponse(catalogue_snapshot(),headers={"Cache-Control":"no-store"})


def create_app(hub: core.Hub, ui_bridge=None) -> FastAPI:
    """ui_bridge: optional object with thread-safe callables: clipboard_get(), clipboard_set(text), notify(title, text)."""
    app = FastAPI(title="AI Sync Hub API", version=core.VERSION, docs_url=None, redoc_url=None, openapi_url=None)
    from fastapi.middleware.cors import CORSMiddleware
    # 6.6: раніше allow_origins=["*"] при публічному тунелі — будь-який сайт міг слати запити.
    # Тепер лише локальний інтерфейс і власне розширення Chrome (chrome-extension://…).
    app.add_middleware(CORSMiddleware,
                       allow_origin_regex=r"^(chrome-extension://[a-p]{32}|http://(127\.0\.0\.1|localhost)(:\d+)?)$",
                       allow_credentials=False,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                       allow_headers=["*"],
                       expose_headers=["X-Hub-Version", "X-Image-Size", "X-Saved-Path"])
    log, cfg, folders, msgs, approvals, jobs = hub.log, hub.config, hub.folders, hub.messages, hub.approvals, hub.jobs
    _initialize_modules(hub)
    # Reserve the exact trusted package aliases before generic /ui serving.
    from pet_host_routes import register_pet_host
    register_pet_host(app, hub, ui_bridge)
    EXEMPT = ("/api/ping", "/api/bootstrap", "/", "/favicon.ico")
    guarded = hub_guard.AuthGuard(max_fails=int(cfg.get("auth_max_fails") or 12),
                                  block_seconds=int(cfg.get("auth_block_seconds") or 120))
    hub.auth_guard = guarded          # щоб вікно програми могло показати стан
    import hub_runtime.agents.pairing as hub_pairing
    hub.pairing = hub_pairing.Pairing(log=log)      # 6.6: одноразове підключення розширення

    def _pair_open(request):
        """Підключення розширення: дозволено з цього ПК навіть без ключа.

        Це єдиний виняток: розширенню ніде взяти ключ, доки власник не підтвердить
        підключення у вікні програми. Запит не дає доступу до API — лише одноразовий
        код. Ззовні (через тунель) цей шлях закритий, щоб не можна було «випросити»
        код із інтернету.
        """
        return (request.url.path.startswith("/api/v5/pair/")
                and hub_guard.is_local_request(request))

    def err(status, detail):
        raise HTTPException(status_code=status, detail=detail)

    import contextvars
    AGENT = contextvars.ContextVar("hub_agent", default="")
    CHAT_SCOPE = contextvars.ContextVar("hub_chat", default="")

    def _agent_token_ok(request):
        """6.3: валідний токен чату (X-Agent-Secret / X-Chat-Token) дає доступ без глобального ключа."""
        ch = getattr(hub, "chats", None)
        if ch is None:
            return ""
        for h in ("x-agent-secret", "x-chat-token"):
            tok = request.headers.get(h) or ""
            if tok:
                try:
                    c = ch.by_token(tok)
                except Exception:
                    c = None
                if c:
                    return c["id"]
        # 6.5: секрет «лобі» із загального AI_SYNC_HUB_AGENT.md — лише для /api/v5/agent/cmd (створює агенту чат)
        lobby = hub.config.get("agent_lobby_token") or ""
        tok = request.headers.get("x-agent-secret") or ""
        if lobby and tok and request.url.path == "/api/v5/agent/cmd":
            import hmac as _h
            if _h.compare_digest(tok, lobby):
                return "lobby"
        return ""

    def _allowed_roots_for_chat(cid):
        ch = getattr(hub, "chats", None)
        if ch is None or not cid:
            return None
        c = ch.get(cid)
        if not c:
            return set()
        roots = set()
        if c.get("folder"):
            roots.add(os.path.abspath(c["folder"]))
        for cat in (c.get("folders") or []):
            p = folders.mapping.get(cat)
            if p:
                roots.add(os.path.abspath(p))
        return roots

    def check_path_allowed(full_path, label=""):
        cid = CHAT_SCOPE.get()
        if not cid:
            return
        roots = _allowed_roots_for_chat(cid)
        if roots is None:
            return
        ap = os.path.abspath(full_path)
        if not any(ap == r or ap.startswith(r + os.sep) for r in roots):
            err(403, f"Доступ до «{label or full_path}» не дозволено для цього чату. Дозволені лише вибрані у чаті папки.")

    def safe(category, rel=""):
        if folders.role(category) == "hidden":
            err(403, f"Папка «{folders.names.get(category, category)}» прихована від агентів.")
        try:
            full = folders.safe(category, rel)
        except core.PathError as e:
            err(e.status, str(e))
        check_path_allowed(full, folders.names.get(category, category))
        return full

    def guard_chat_action(kind="file"):
        """6.3: тест зору й рівень доступу чату діють і на прямі /api/fs/*, /api/shell, а не лише на агентські маршрути."""
        cid = CHAT_SCOPE.get()
        ch = getattr(hub, "chats", None)
        if not cid or ch is None:
            return
        c = ch.get(cid)
        if not c:
            return
        if c.get("vision_test") and not c.get("vision_ok"):
            err(409, {"error": "Спершу пройди тест зору в цьому чаті.", "vision": True})
        lvl = c.get("access") or ""
        if lvl in ("ask", "readonly") and kind in ("file", "shell"):
            err(403, {"error": "Доступ цього чату: «%s» — зміни й команди потребують дозволу користувача." % lvl, "access": lvl})

    def feature(name, label):
        if not cfg.feature(name):
            err(403, f"Функцію «{label}» вимкнено у налаштуваннях AI Sync Hub.")

    def guard_readonly(category):
        """4.12: безумовний захист папок із роллю «лише читання» та «схована» для ВСІХ API-агентів (П2)."""
        if not folders.writable(category):
            err(403, f"Папка «{folders.names.get(category, category)}» має роль «{folders.role_name(category)}» — зміни заборонено. "
                     f"Попроси користувача змінити роль папки або працюй з іншою папкою.")

    def guard_write(*paths):
        """5.0: не дати писати у файли, заброньовані іншим агентом команди (бронь задачі)."""
        crew = getattr(hub, "crew", None)
        if not crew:
            return
        aid = AGENT.get() or None
        for fp in paths:
            ap = os.path.abspath(fp)
            for p in crew.projects.values():
                for cat in p.get("folders") or []:
                    root = folders.mapping.get(cat)
                    if not root:
                        continue
                    root = os.path.abspath(root)
                    if ap == root or ap.startswith(root + os.sep):
                        c = crew.check_write(p["id"], os.path.relpath(ap, root).replace(os.sep, "/"), aid)
                        if c:
                            raise HTTPException(status_code=409, detail={"error": f"Файл заброньовано агентом «{c['agent_name']}» (задача {c['task']}). Не чіпай його.",
                                                                         "claimed": True, "path": fp, "held_by": c["agent_id"], "task_id": c["task"]})

    # ── middleware: pause, auth, logging ────────────────────────────────────
    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        t0 = time.time()
        client = request.client.host if request.client else "?"
        if request.method == "OPTIONS":          # CORS preflight (Chrome extension) — answered by CORSMiddleware, carries no key
            return await call_next(request)
        from hub_optional_runtime import disabled_route
        if disabled_route(hub, path, request.method):
            return _module_error("Optional module is not installed", 404)
        if path.startswith(hub_rooms.BASE) and request.scope.get("query_string"):
            return JSONResponse({"detail": "Кімнати не приймають параметрів в адресі."}, status_code=400)
        exempt = path in EXEMPT or path.startswith(("/cli", "/ui", "/f/"))
        module_owner = path == "/api/modules" or path.startswith("/api/modules/")
        if module_owner or path == "/api/wb" or path.startswith("/api/wb/"):
            from urllib.parse import urlsplit
            local_names = {"127.0.0.1", "localhost", "::1"}
            try:
                target = urlsplit("//" + request.headers.get("host", ""))
                origin = request.headers.get("origin")
                local_target = (target.hostname in local_names and target.port == hub.port
                                and not target.username and not target.password)
                same_origin = not origin or (urlsplit(origin).scheme == "http" and
                    urlsplit(origin).hostname == target.hostname and urlsplit(origin).port == target.port)
            except (ValueError, TypeError):
                local_target = same_origin = False
            peer = any(k in request.headers for k in (
                "forwarded", "via", "cf-connecting-ip", "true-client-ip", "x-real-ip", "x-client-ip",
                "x-chat-token", "x-agent-secret", "x-chat-id", "x-agent-id", *hub_rooms.ROOM_HEADERS
            )) or any(k.lower().startswith("x-forwarded-") for k in request.headers)
            if module_owner:
                # A module install/disable is an owner-local decision, never an
                # agent/room/forwarded credential. POST requires exact origin.
                expected_origin = "http://" + request.headers.get("host","")
                origin_list = request.headers.getlist("origin")
                if (request.scope.get("query_string") or len(request.headers.getlist("host"))!=1 or
                        len(request.headers.getlist("x-hub-key"))!=1 or
                        origin_list not in ([],[expected_origin]) or
                        request.method=="POST" and origin_list!=[expected_origin] or
                        request.headers.get("sec-fetch-site","same-origin") not in ("same-origin","none")):
                    return _module_error("Modules require local owner authentication",403)
            if (peer or not local_target or not same_origin or not hub_guard.is_local_request(request)
                    or not hub.check_key(request.headers.get("x-hub-key") or "")):
                if module_owner:return _module_error("Modules require local owner authentication",403)
                return JSONResponse({"detail": "WorkBuddy доступний лише власнику в локальному Hub."},
                                    status_code=403, headers={"Cache-Control":"no-store"})
        if not exempt and _pair_open(request):
            exempt = True          # 6.6: лише одноразовий код підключення розширення
        if not exempt:
            if not hub.accepting:
                return JSONResponse({"detail": "Доступ призупинено користувачем у вікні AI Sync Hub.", "paused": True}, status_code=503)
            # 6.6: ключ приймаємо ЛИШЕ в заголовку. У query він осідає в журналах тунелю
            # (cloudflared / loca.lt / lhr.life) і в історії браузера — це витік.
            key = request.headers.get("x-hub-key") or ""
            if not key and request.query_params.get("key"):
                guarded.add_locked(ip_of(request))
                log.add("api", f"{request.method} {path} — ключ у query-параметрі відхилено (витікає в журнали)", "denied", client=client)
                return JSONResponse({
                    "detail": "Ключ не приймається в адресі запиту — передай його в заголовку X-Hub-Key.",
                    "auth": False, "hint": GUARD_HINT_HEADER}, status_code=401)
            # A room credential is never interchangeable with a hub/chat key.
            if path == hub_rooms.PEER:
                if not hub.rooms.authorized(request):
                    return JSONResponse({"detail": "Недійсний або прострочений доступ до кімнати."},
                                        status_code=403, headers=hub_rooms.NO_STORE)
            elif any(name in request.headers for name in hub_rooms.ROOM_HEADERS):
                return JSONResponse({"detail": "Цей заголовок дозволено лише для кімнати."}, status_code=403)
            elif not hub.check_key(key) and not _agent_token_ok(request):
                # 6.6: локальні запити (власник за своїм ПК) не блокуємо — інакше
                # власний скрипт із друкарською помилкою в ключі «вимикав» би хаб
                # на 2 хвилини. Перебір ззовні завжди приходить із заголовками
                # тунелю, тому захист від нього лишається повним.
                n = 0 if hub_guard.is_local_request(request) else guarded.fail(ip_of(request))
                log.add("api", f"{request.method} {path} — відхилено: невірний ключ ({client})", "denied", client=client)
                if n >= guarded.max_fails:
                    log.add("security", f"Забагато невдалих спроб входу з {client} — тимчасово заблоковано на {guarded.block_seconds} с", "warn", client=client)
                    return JSONResponse({
                        "detail": f"Забагато невдалих спроб входу. Спробуй через {guarded.block_seconds} секунд.",
                        "auth": False, "retry_after": guarded.block_seconds}, status_code=429)
                return JSONResponse({"detail": "Потрібен правильний заголовок X-Hub-Key.",
                                     "auth": False, "hint": GUARD_HINT_KEY}, status_code=401)
            guarded.ok(ip_of(request))
        if (path == "/api/v5/dubias" or path.startswith("/api/v5/dubias/")) and not module_enabled(hub,"hub.model-similarity"):
            return _module_error("Module disabled",404)
        aid = request.headers.get("x-agent-id") or request.query_params.get("agent") or ""
        AGENT.set(aid)
        ctok = request.headers.get("x-chat-token") or request.query_params.get("chat_token") or ""
        cid_hdr = request.headers.get("x-chat-id") or ""
        scoped_cid = ""
        if getattr(hub, "chats", None) is not None:
            if ctok:
                found_c = hub.chats.by_token(ctok)
                if not found_c:
                    return JSONResponse({"detail": "Невірний заголовок X-Chat-Token."}, status_code=403)
                scoped_cid = found_c["id"]
            elif cid_hdr and hub.chats.get(cid_hdr):
                scoped_cid = cid_hdr
            if not scoped_cid:
                scoped_cid = _agent_token_ok(request)      # 6.3: межа папок діє і для агентського токена
        CHAT_SCOPE.set(scoped_cid)
        if aid and getattr(hub, "crew", None) is not None:
            try:
                hub.crew.touch(aid)                      # file/shell calls are signs of life too
            except Exception:
                pass
        try:
            response = await call_next(request)
        except Exception as e:  # pragma: no cover
            log.add("error", f"{request.method} {path}: {e}", "error")
            return JSONResponse({"detail": str(e)}, status_code=500)
        quiet = (exempt or path.startswith("/api/ext2/") or path.startswith("/api/v5/ui") or path.startswith("/api/v5/events")
                 or path.startswith("/api/v5/agent/next") or path.startswith("/api/v5/crew") and request.method == "GET"
                 or path.startswith("/api/ext/pull") or path.startswith("/api/ext/report") or path.startswith("/api/ext/result")
                 or path.startswith("/api/questions/badge") or path.startswith("/api/chats/badge")
                 or (request.method == "GET" and (path.startswith("/api/chats") or path.startswith("/api/v5/"))))
        if not quiet and not (path == "/api/messages" and request.method == "GET") and not path.startswith("/api/jobs/") and path != "/api/approvals":
            q = str(request.url.query)[:120]
            log.add("api", f"{request.method} {path}{'?' + q if q else ''} → {response.status_code}", "ok" if response.status_code < 400 else "warn", ms=int((time.time() - t0) * 1000), client=client)
        response.headers["X-Hub-Version"] = core.VERSION
        return response

    # ── health / status ─────────────────────────────────────────────────────

    # ── 4.17: Єдина безвідмовна система спілкування з ШІ-агентами та між агентами ──
    @app.get("/api/agent/sdk")
    def agent_sdk():
        from fastapi.responses import PlainTextResponse
        sdk_file = os.path.join(os.path.dirname(__file__), "hub_agent.py")
        return PlainTextResponse(open(sdk_file, encoding="utf-8").read())

    @app.get("/api/agent/directory")
    def agent_directory():
        ch = getattr(hub, "chats", None)
        return {"ok": True, "chats": ch.all(include_archived=False) if ch else []}

    @app.get("/api/agent/bus")
    def agent_bus_get(request: Request, unread: int = 1):
        target = request.query_params.get("for") or AGENT.get() or ""
        items = hub.agent_bus.fetch(target, unread_only=bool(unread), mark_read=True)
        return {"ok": True, "items": items}

    @app.post("/api/agent/bus")
    async def agent_bus_post(request: Request):
        body = await request.json()
        item = hub.agent_bus.post(
            sender=body.get("from") or AGENT.get() or "agent",
            to=body.get("to") or "*",
            text=body.get("text") or "",
            sender_name=body.get("from_name") or "",
            kind=body.get("kind") or "message",
            payload=body.get("payload") or {},
        )
        return {"ok": True, "item": item}

    @app.post("/api/agent/sync")
    async def agent_sync(request: Request):
        import asyncio
        body = await request.json()
        cid = str(body.get("chat_id") or "").strip()
        ag_name = str(body.get("agent_name") or "ШІ-агент").strip()
        ch = getattr(hub, "chats", None)
        marked_done = []
        if ch and cid and body.get("done_ids") is not None:
            marked_done = ch.mark_done(
                cid,
                body.get("done_ids") or [],
                done=bool(body.get("done", True)),
                note=str(body.get("done_note") or ""),
                agent_name=ag_name,
            )
        sent_msg = None
        if ch and cid and str(body.get("reply") or "").strip():
            msgs_now = ch.messages(cid)
            r_to = body.get("reply_to")
            if not r_to:
                u_msgs = [m for m in msgs_now if m.get("sender") == "user"]
                if u_msgs:
                    r_to = u_msgs[-1]["id"]
            sent_msg = ch.add_message(
                cid, str(body.get("reply")).strip(), "ai",
                reply_to=r_to, attachments=body.get("attachments") or [],
                agent_name=ag_name, via="agent_sync",
            )
            if ui_bridge is not None:
                try:
                    c_info = ch.get(cid) or {}
                    ui_bridge.notify(c_info.get("name") or ag_name, str(body.get("reply")).strip()[:160])
                except Exception:
                    pass
        wait_s = int(body.get("wait_timeout") or 0)
        since = int(body.get("since_id") or 0)
        if ch and cid and wait_s > 0:
            await asyncio.to_thread(ch.wait, cid, since, min(wait_s, 60))
        msgs = ch.messages(cid, since_id=since, mark_ai_read=True) if (ch and cid) else []
        last_ai = max([int(m.get("id") or 0) for m in msgs if m.get("sender") == "ai"] or [0])
        unanswered = [m for m in msgs if m.get("sender") == "user" and int(m.get("id") or 0) > last_ai]
        bus_in = hub.agent_bus.fetch(cid or ag_name, unread_only=True, mark_read=True)
        return {
            "ok": True,
            "chat": cid,
            "sent": sent_msg,
            "marked_done": marked_done,
            "messages": msgs,
            "unanswered_user_messages": unanswered,
            "reply_required": bool(unanswered),
            "bus_messages": bus_in,
            "instruction": "НЕГАЙНО дай відповідь користувачу через reply / POST /api/chats/<id>/messages!" if unanswered else "",
        }

    @app.get("/api/ping")
    def ping():
        out = {"ok": True, "name": core.APP_NAME, "version": core.VERSION, "api": API_VERSION, "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
               "started": datetime.fromtimestamp(hub.started).strftime("%Y-%m-%d %H:%M:%S"), "uptime_seconds": int(time.time() - hub.started),
               "accepting": hub.accepting}
        if getattr(hub, "incident", None):
            out["incident"] = hub.incident          # previous run ended abruptly → agents re-verify their last steps first
        out["bin_id"] = cfg.get("bin_id") or ""
        out["spare_bin_id"] = cfg.get("spare_bin_id") or ""
        out["last_urls"] = (cfg.get("url_history") or [])[:3]
        out["bootstrap"] = "/api/bootstrap"
        out["tunnel_reconnects"] = getattr(getattr(hub, "_tunnel", None), "reconnects", None)
        return out

    @app.get("/api/bootstrap")
    def bootstrap():
        """Публічна (без ключа) картка хаба: як знайти його адресу, навіть коли тунель змінився.

        Агент викликає це ЛИШЕ якщо не має збереженого довідника; ключ тут не потрібен і не видається.
        """
        if getattr(hub.paths, "public_install", False):
            return {"ok": True, "name": core.APP_NAME, "version": core.VERSION,
                    "api": API_VERSION, "directory": "", "spare_directory": "",
                    "current_url": "", "last_urls": [], "tunnel_state": "off",
                    "accepting": False, "hint": "Local core; optional modules not installed"}
        if cfg.get("hide_directory_card"):
            return {"ok": True, "name": core.APP_NAME, "version": core.VERSION,
                    "hint": "Публічну картку приховано. Адресу й запрошення видає програма: Налаштування → Безпека."}
        bin_id = cfg.get("bin_id")
        return {"ok": True, "name": core.APP_NAME, "version": core.VERSION, "api": API_VERSION,
                "directory": f"https://extendsclass.com/api/json-storage/bin/{bin_id}" if bin_id else "",
                "spare_directory": f"https://extendsclass.com/api/json-storage/bin/{cfg.get('spare_bin_id')}" if cfg.get("spare_bin_id") else "",
                "current_url": hub.tunnel_url, "last_urls": (cfg.get("url_history") or [])[:5],
                "tunnel_state": hub.tunnel_state, "accepting": hub.accepting,
                "refresh_hint": "Тримай цю картку як запасну точку входу: current_url і last_urls завжди актуальні.",
                "how": "GET до directory (можна з ?_=<timestamp>, без ключа) → JSON: поле url = адреса хаба; urls = запасні. "
                       "Далі всі запити з заголовком X-Hub-Key.",
                "endpoints": {"ping": "/api/ping", "instructions": "/api/instructions", "team_instructions": "/api/team/instructions",
                              "join": "/api/team/join", "brief": "/api/team/brief", "wait": "/api/team/wait", "stream": "/api/team/stream",
                              "pulse": "/api/team/pulse", "connection": "/api/team/connection"}}

    @app.get("/")
    def root():
        return PlainTextResponse(f"{core.APP_NAME} {core.VERSION} — API потребує заголовок X-Hub-Key.")

    @app.get("/api/status")
    def status():
        team = getattr(hub, "team", None)
        qsum = hub.questions.summary() if getattr(hub, "questions", None) else {"open": 0, "chats": []}
        out = {"status": "online", "questions": qsum, "version": core.VERSION, "api": API_VERSION, "accepting_connections": hub.accepting, "bin_id": cfg.get("bin_id"),
               "spare_bin_id": cfg.get("spare_bin_id"), "bootstrap": "/api/bootstrap",
               "agent_workspace": folders.agent_workspace, "pending_messages": msgs.pending_count(), "pending_approvals": len(approvals.pending()),
               "approval_mode": "off" if cfg.get("auto_permissions", False) else cfg.get("approval_mode"),
               "auto_permissions": bool(cfg.get("auto_permissions", False)),
               "features": {k: cfg.feature(k) for k in core.DEFAULT_CONFIG["features"]},
               "tunnel": {"url": hub.tunnel_url, "state": hub.tunnel_state, "last_urls": (cfg.get("url_history") or [])[:5]},
               "categories": folders.describe(), "folder_roles": folders.folder_notes(),
               "uptime": int(time.time() - hub.started), "profile": hub.profile, "port": hub.port}
        if False and team:
            out["team"] = {"projects": [{"id": p["id"], "name": p["name"], "code": p["code"], "status": p.get("status"),
                                         "auto_stage": (team.auto.get(p["id"]) or {}).get("stage"),
                                         "agents": sum(1 for a in team.agents.values() if a.get("project_id") == p["id"])}
                                        for p in team.projects.values() if p.get("status") != "archived"],
                           "agents": len(team.agents), "settings": team.settings, "extension": team.ext_status()}
        return out

    @app.get("/api/categories")
    def categories():
        return {"status": "success", "categories": folders.describe(), "agent_workspace": folders.agent_workspace}

    @app.post("/api/categories")
    def add_category(body: FolderAdd):
        feature("file_creation", "робота з файлами")
        try:
            cid = folders.add(body.name, body.path)
        except core.PathError as e:
            err(e.status, str(e))
        log.add("file", f"Додано папку [{cid}] {body.path}")
        msgs.sync_tasks_file()
        return {"status": "success", "id": cid, "categories": folders.describe()}

    @app.post("/api/categories/roles")
    def set_category_roles(body: dict):
        """Поставити роль одразу кільком папкам: {"categories": ["roseplay","workspace1"], "role": "readonly"}."""
        feature("file_creation", "робота з файлами")
        role = str((body or {}).get("role") or "")
        cats = (body or {}).get("categories") or []
        if not isinstance(cats, list) or not cats:
            err(400, "Передай список categories")
        try:
            done = folders.set_roles(cats, role)
        except core.PathError as e:
            err(e.status, str(e))
        if not done:
            err(400, f"Жодної папки не оновлено. Ролі: {list(core.FOLDER_ROLES)}")
        log.add("file", f"Ролі папок оновлено: {', '.join(done)} → {role}")
        return {"status": "success", "updated": done, "roles": folders.folder_notes(), "all_roles": core.FOLDER_ROLES}

    @app.get("/api/categories/roles")
    def get_category_roles():
        return {"status": "success", "roles": folders.folder_notes(), "all_roles": core.FOLDER_ROLES}

    @app.get("/api/system")
    def system():
        return core.system_info(folders)

    # ── files: listing & transfer (v3-compatible) ───────────────────────────
    def entry(fp, name):
        st = os.stat(fp)
        is_dir = os.path.isdir(fp)
        count = None
        if is_dir:
            try:
                count = len(os.listdir(fp))
            except Exception:
                count = None
        return {"name": name, "type": "directory" if is_dir else "file", "bytes": 0 if is_dir else st.st_size,
                "size": (f"{count} елем." if count is not None else "папка") if is_dir else core.human_size(st.st_size),
                "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"), "ext": "" if is_dir else os.path.splitext(name)[1].lower().lstrip(".")}

    @app.get("/api/files")
    def list_files(category: str = "received_files", subdir: str = "", sort: str = "name"):
        d = safe(category, subdir)
        if not os.path.isdir(d):
            err(404, "Папки не існує")
        items = []
        for name in os.listdir(d):
            try:
                items.append(entry(os.path.join(d, name), name))
            except OSError:
                continue
        keyf = {"name": lambda e: (e["type"] != "directory", e["name"].lower()), "modified": lambda e: (e["type"] != "directory", e["modified"]), "size": lambda e: (e["type"] != "directory", -e["bytes"])}.get(sort, lambda e: e["name"].lower())
        items.sort(key=keyf)
        return items

    @app.get("/api/fs/tree")
    def tree(category: str, subdir: str = "", depth: int = 2, limit: int = 2000, hidden: bool = False):
        root = safe(category, subdir)
        out, n = [], 0
        for cur, dirs, files in os.walk(root):
            rel = os.path.relpath(cur, root)
            level = 0 if rel == "." else rel.count(os.sep) + 1
            if not hidden:
                dirs[:] = [x for x in dirs if not x.startswith(".") and x.lower() not in ("node_modules", "__pycache__", ".git")]
            if level >= depth:
                dirs[:] = []
            for name in files:
                if not hidden and name.startswith("."):
                    continue
                fp = os.path.join(cur, name)
                try:
                    st = os.stat(fp)
                except OSError:
                    continue
                out.append({"path": os.path.relpath(fp, root).replace(os.sep, "/"), "bytes": st.st_size, "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")})
                n += 1
                if n >= limit:
                    return {"root": root, "truncated": True, "files": out}
        return {"root": root, "truncated": False, "files": out}

    @app.get("/api/fs/search")
    def search(category: str, pattern: str = "*", subdir: str = "", text: str = "", limit: int = 200, max_bytes: int = 2_000_000):
        root = safe(category, subdir)
        hits = []
        for cur, dirs, files in os.walk(root):
            dirs[:] = [x for x in dirs if x.lower() not in ("node_modules", "__pycache__", ".git")]
            for name in files:
                if not fnmatch.fnmatch(name.lower(), pattern.lower()):
                    continue
                fp = os.path.join(cur, name)
                rel = os.path.relpath(fp, root).replace(os.sep, "/")
                if text:
                    try:
                        if os.path.getsize(fp) > max_bytes:
                            continue
                        with open(fp, "rb") as f:
                            data = f.read()
                        content = core._oem_decode(data)
                        lines = [i + 1 for i, ln in enumerate(content.splitlines()) if text.lower() in ln.lower()]
                        if not lines:
                            continue
                        hits.append({"path": rel, "lines": lines[:50]})
                    except Exception:
                        continue
                else:
                    hits.append({"path": rel})
                if len(hits) >= limit:
                    return {"hits": hits, "truncated": True}
        return {"hits": hits, "truncated": False}

    @app.get("/api/fs/stat")
    def stat(category: str, filepath: str = ""):
        fp = safe(category, filepath)
        if not os.path.exists(fp):
            err(404, "Не знайдено")
        e = entry(fp, os.path.basename(fp) or fp)
        e["path"] = fp
        if e["type"] == "file":
            h = hashlib.sha256()
            with open(fp, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            e["sha256"] = h.hexdigest()
        return e

    @app.get("/api/fs/read")
    def read_file(category: str, filepath: str, offset: int = 0, length: int = 1_000_000, encoding: str = "utf-8"):
        fp = safe(category, filepath)
        if not os.path.isfile(fp):
            err(404, "Файл не знайдено")
        size = os.path.getsize(fp)
        with open(fp, "rb") as f:
            f.seek(max(0, offset))
            data = f.read(max(0, min(length, 20_000_000)))
        if encoding == "base64":
            return {"path": fp, "size": size, "offset": offset, "length": len(data), "encoding": "base64", "content": base64.b64encode(data).decode("ascii")}
        try:
            text = data.decode("utf-8-sig" if offset == 0 else "utf-8")
            enc = "utf-8"
        except UnicodeDecodeError:
            text = core._oem_decode(data)
            enc = "oem"
        return {"path": fp, "size": size, "offset": offset, "length": len(data), "encoding": enc, "content": text, "eof": offset + len(data) >= size}

    @app.post("/api/fs/write")
    def write_file(body: WriteFile):
        guard_chat_action()          # 6.3
        feature("file_creation", "створення файлів")
        guard_readonly(body.category)
        fp = safe(body.category, body.filepath)
        guard_write(fp)
        guard_disk(fp, len((body.content or "").encode("utf-8", "replace")))
        if body.mkdirs:
            os.makedirs(os.path.dirname(fp), exist_ok=True)
        data = base64.b64decode(body.content) if body.encoding == "base64" else body.content.encode("utf-8")
        if body.append:
            with open(fp, "ab") as f:
                f.write(data)
        else:
            tmp = fp + ".hub-tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, fp)
        hub.exec_gate.invalidate()
        log.add("file", f"Записано {fp} ({core.human_size(len(data))}{', дописано' if body.append else ''})")
        return {"status": "success", "path": fp, "bytes": len(data)}

    @app.post("/api/fs/mkdir")
    def mkdir(body: SimplePath):
        feature("file_creation", "створення папок")
        guard_readonly(body.category)
        fp = safe(body.category, body.filepath)
        os.makedirs(fp, exist_ok=True)
        log.add("file", f"Створено папку {fp}")
        return {"status": "success", "path": fp}

    @app.post("/api/fs/move")
    def move(body: PathOp):
        guard_chat_action()          # 6.3
        feature("file_creation", "переміщення файлів")
        guard_readonly(body.category)
        guard_readonly(body.to_category or body.category)
        src = safe(body.category, body.filepath)
        dst = safe(body.to_category or body.category, body.to_filepath or body.filepath)
        guard_write(src, dst)
        if not os.path.exists(src):
            err(404, "Джерело не знайдено")
        if os.path.exists(dst) and not body.overwrite:
            err(409, "Ціль уже існує (overwrite=true, щоб замінити)")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.exists(dst) and body.overwrite:
            if os.path.isdir(dst):
                shutil.rmtree(dst)
            else:
                os.remove(dst)
        shutil.move(src, dst)
        log.add("file", f"Переміщено {src} → {dst}")
        return {"status": "success", "from": src, "to": dst}

    @app.post("/api/fs/copy")
    def copy(body: PathOp):
        feature("file_creation", "копіювання файлів")
        guard_readonly(body.to_category or body.category)
        src = safe(body.category, body.filepath)
        dst = safe(body.to_category or body.category, body.to_filepath or body.filepath)
        guard_write(dst)
        if not os.path.exists(src):
            err(404, "Джерело не знайдено")
        if os.path.exists(dst) and not body.overwrite:
            err(409, "Ціль уже існує (overwrite=true, щоб замінити)")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.isdir(src):
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst)
        log.add("file", f"Скопійовано {src} → {dst}")
        return {"status": "success", "from": src, "to": dst}

    @app.get("/api/download")
    def download(category: str, filepath: str):
        fp = safe(category, filepath)
        if not os.path.isfile(fp):
            err(404, "Файл не знайдено")
        return FileResponse(fp, filename=os.path.basename(fp))

    @app.post("/api/upload")
    async def upload(category: str = "received_files", subdir: str = "", file: UploadFile = File(...), overwrite: bool = True):
        feature("file_creation", "приймання файлів")
        guard_readonly(category)
        name = os.path.basename(file.filename or "file")
        d = safe(category, subdir)
        guard_disk(d)
        os.makedirs(d, exist_ok=True)
        dest = os.path.join(d, name)
        guard_write(dest)
        if os.path.exists(dest) and not overwrite:
            err(409, "Файл уже існує")
        tmp = dest + ".part"
        written = 0
        try:
            with open(tmp, "wb") as out:
                while True:
                    chunk = await file.read(256 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    written += len(chunk)
                    if ui_bridge:
                        ui_bridge.progress(name, written)
            os.replace(tmp, dest)
        except Exception as e:
            try:
                os.remove(tmp)
            except Exception:
                pass
            log.add("file", f"Помилка приймання {name}: {e}", "error")
            err(500, str(e))
        log.add("file", f"Отримано {name} → {dest} ({core.human_size(written)})")
        if ui_bridge:
            ui_bridge.transfer_done(name, dest, written)
        return {"status": "success", "filename": name, "size": written, "path": dest}

    @app.delete("/api/delete")
    def delete(category: str, filepath: str, permanent: bool = False):
        guard_chat_action()          # 6.3
        feature("file_creation", "видалення файлів")
        guard_readonly(category)
        fp = safe(category, filepath)
        guard_write(fp)
        if not os.path.exists(fp):
            err(404, "Не знайдено")
        if fp == os.path.abspath(folders.mapping[category]):
            err(403, "Кореневу папку категорії видаляти не можна")
        if not permanent and core.recycle(fp):
            log.add("file", f"У кошик: {fp}")
            return {"status": "success", "message": f"Переміщено в кошик: {filepath}", "recycled": True}
        if not permanent:
            # 6.3: кошик недоступний — файл лишається на місці (безповоротне видалення лише явно)
            log.add("file", f"Кошик недоступний — файл НЕ видалено: {fp}", "warn")
            return JSONResponse({"detail": f"Не вдалося перемістити «{filepath}» у кошик — файл залишено на місці. "
                                            f"Щоб видалити остаточно, повтори з permanent=true."}, status_code=409)
        if os.path.isdir(fp):
            shutil.rmtree(fp)
        else:
            os.remove(fp)
        log.add("file", f"Видалено назавжди: {fp}", "warn")
        return {"status": "success", "message": f"Видалено: {filepath}", "recycled": False}

    @app.post("/api/unpack")
    def unpack(category: str, filepath: str, to: str = ""):
        feature("file_creation", "розпакування")
        guard_readonly(category)
        fp = safe(category, filepath)
        if not zipfile.is_zipfile(fp):
            err(400, "Це не ZIP-архів")
        dest = safe(category, to) if to else os.path.splitext(fp)[0]
        os.makedirs(dest, exist_ok=True)
        with zipfile.ZipFile(fp) as z:
            for member in z.namelist():
                target = os.path.abspath(os.path.join(dest, member))
                if not target.startswith(os.path.abspath(dest)):
                    err(400, "Архів містить небезпечні шляхи")
            z.extractall(dest)
        log.add("file", f"Розпаковано {fp} → {dest}")
        return {"status": "success", "path": dest}

    # ── shell, jobs, processes ──────────────────────────────────────────────
    def shell_label(cmd):
        s = cmd.command if isinstance(cmd.command, str) else " ".join(map(str, cmd.command))
        return s

    import re as _re
    _KILL = _re.compile(r"\b(stop-process|taskkill|kill(-tree)?|terminate)\b|\.kill\(\)", _re.I)
    _ALL_PYW = _re.compile(r"((-name|/im|-processname)\s*[\"']?pythonw(\.exe)?\b|get-process\s+[\"']?pythonw(\.exe)?[\"']?\s*\|\s*(stop-process|kill)|"
                           r"process\.getprocessesbyname\([\"']pythonw)", _re.I)

    def guard_self_kill(text):
        """The hub itself is `pythonw app.pyw` — an agent closing «the test app» must not take the hub down with it."""
        if not _KILL.search(text or ""):
            return
        pid = os.getpid()
        if _re.search(rf"(?<![\d.]){pid}(?![\d.])", text):
            err(403, f"Процес {pid} — це сам AI Sync Hub. Завершувати його не можна: усі ваші запити йдуть через нього. "
                     "Знайдіть потрібний процес за шляхом у CommandLine (GET /api/processes?name=pythonw&cmdline=1, поле hub=true позначає хаб).")
        if _ALL_PYW.search(text):
            err(403, "Команда зупиняє всі процеси pythonw — серед них сам AI Sync Hub. Фільтруйте за CommandLine (шлях до потрібного app.pyw) "
                     "і зупиняйте конкретний pid; хаб позначений у GET /api/processes полем hub=true.")

    def resolve_cwd(cwd):
        if not cwd:
            cid = CHAT_SCOPE.get()
            if cid and getattr(hub, "chats", None) is not None:
                c = hub.chats.get(cid)
                for cat in ((c or {}).get("folders") or []):
                    if cat in folders.mapping and os.path.isdir(folders.mapping[cat]):
                        return folders.mapping[cat]
            target = folders.agent_workspace or hub.paths.workspace
        elif cwd in folders.mapping:
            if folders.role(cwd) == "hidden":
                err(403, f"Папка «{cwd}» прихована від агентів.")
            target = folders.mapping[cwd]
        elif os.path.isdir(cwd):
            target = os.path.abspath(cwd)
        else:
            err(400, f"Папки cwd не існує: {cwd}")
        check_path_allowed(target, cwd or "cwd")
        return target

    def do_run(cmd: ShellCommand, actor=None):
        cwd = resolve_cwd(cmd.cwd)
        actor = actor or AGENT.get() or CHAT_SCOPE.get() or "api"
        res = hub.exec_gate.run(actor, cmd.command,
                                lambda: core.run_command(cmd.command, cmd.shell, cmd.timeout or 60, cwd, cmd.env, int(cfg.get("max_output_bytes") or 400_000), output_dir=hub.paths.output_dir),
                                cwd=cwd, shell=cmd.shell, label=shell_label(cmd))
        log.add("shell", f"{shell_label(cmd)[:200]} → код {res['returncode']}{' (timeout)' if res['timed_out'] else ''} за {res['duration']} с", "ok" if res["returncode"] == 0 else "warn")
        res.update({"status": "success" if res["returncode"] == 0 else "error", "command": shell_label(cmd), "success": res["returncode"] == 0})
        return res

    def guard_disk(path, incoming_bytes=0):
        """Never let an agent fill the drive: keep at least `min_free_gb` free."""
        free = hub.free_gb(os.path.dirname(path) or path)
        need = hub.safety("min_free_gb")
        if free is not None and free - incoming_bytes / 1e9 < need:
            err(507, f"На диску лишилося {free:.1f} GB — хаб не записує, коли вільного місця менше {need:g} GB. Звільніть місце або змініть ліміт у налаштуваннях.")

    @app.post("/api/shell")
    async def shell(cmd: ShellCommand):
        guard_chat_action("shell")   # 6.3
        feature("shell_access", "виконання команд")
        text = shell_label(cmd)
        guard_self_kill(text)
        cap = hub.safety("max_shell_timeout")
        if not cmd.timeout or cmd.timeout > cap:
            cmd.timeout = min(cmd.timeout or 60, cap)
        if (text.lstrip().startswith(("pip ", "pip3 ", "python -m pip", "py -m pip")) and not cfg.feature("pip_install")):
            err(403, "pip вимкнено користувачем у налаштуваннях AI Sync Hub.")
        needed, reason = approvals.needs_approval("shell", text)
        if cmd.detached:
            if needed:
                rec = approvals.create("shell", text, f"запуск у фоні · {reason}", runner=lambda: {"pid": core.start_detached(cmd.command, cmd.shell, resolve_cwd(cmd.cwd))})
                return JSONResponse({"status": "approval_required", "approval_id": rec["id"], "reason": reason, "poll": f"/api/approvals/{rec['id']}"}, status_code=202)
            pid = await run_in_threadpool(core.start_detached, cmd.command, cmd.shell, resolve_cwd(cmd.cwd))
            log.add("shell", f"Запущено окремо (pid {pid}): {text[:200]}")
            return {"status": "success", "detached": True, "pid": pid}
        if needed:
            rec = approvals.create("shell", text, reason, runner=lambda: do_run(cmd))
            return JSONResponse({"status": "approval_required", "approval_id": rec["id"], "reason": reason, "poll": f"/api/approvals/{rec['id']}"}, status_code=202)
        return await run_in_threadpool(do_run, cmd)

    @app.get("/api/approvals")
    def approvals_list():
        return {"pending": approvals.pending()}

    @app.get("/api/approvals/{aid}")
    def approval_get(aid: str):
        rec = approvals.get(aid)
        if not rec:
            err(404, "Запит не знайдено")
        return approvals.public(rec)

    @app.post("/api/jobs")
    async def job_start(cmd: ShellCommand):
        feature("shell_access", "виконання команд")
        text = shell_label(cmd)
        guard_self_kill(text)
        max_jobs = hub.safety("max_running_jobs")
        if len(jobs.running()) >= max_jobs:
            err(429, f"Уже виконується {max_jobs} фонових завдань — дочекайтеся завершення або зупиніть зайві (DELETE /api/jobs/<id>). Це обмеження береже ПК від перевантаження.")
        max_min = hub.safety("max_job_minutes")
        needed, reason = approvals.needs_approval("shell", text)
        if needed:
            rec = approvals.create("shell", text, f"фонове завдання · {reason}", runner=lambda: jobs.start(cmd.command, cmd.shell, cmd.timeout or 0, resolve_cwd(cmd.cwd), cmd.name, max_minutes=max_min) and None)
            return JSONResponse({"status": "approval_required", "approval_id": rec["id"], "reason": reason, "poll": f"/api/approvals/{rec['id']}"}, status_code=202)
        rec = jobs.start(cmd.command, cmd.shell, cmd.timeout or 0, resolve_cwd(cmd.cwd), cmd.name, max_minutes=max_min)
        return {"status": "success", "job_id": rec["id"], "poll": f"/api/jobs/{rec['id']}", "max_minutes": max_min}

    @app.get("/api/jobs")
    def job_list():
        return {"jobs": jobs.list()}

    @app.get("/api/jobs/{jid}")
    def job_get(jid: str, tail: int = 20000):
        rec = jobs.get(jid, tail)
        if not rec:
            err(404, "Завдання не знайдено")
        return rec

    @app.post("/api/jobs/{jid}/kill")
    def job_kill(jid: str):
        if not jobs.kill(jid):
            err(404, "Завдання не виконується")
        log.add("job", f"Завдання {jid} зупинено", "warn")
        return {"status": "success"}

    @app.get("/api/processes")
    def processes(filter: str = "", name: str = "", cmdline: bool = False, detail: bool = False):
        # 4.22.1: detail=true додає заголовки вікон/статус/користувача, але коштує 13–16 с
        rows = core.list_processes(filter or name, detail=detail)
        if cmdline and rows:
            info = core.process_cmdlines([r["pid"] for r in rows[:200]])
            for r in rows:
                r.update(info.get(r["pid"], {}))
        me = os.getpid()
        for r in rows:
            if r.get("pid") == me:
                r["hub"] = True                  # this one is AI Sync Hub itself — never stop it
        return {"processes": rows, "count": len(rows), "hub_pid": me}

    @app.post("/api/processes/kill")
    async def kill(body: KillRequest):
        feature("shell_access", "керування процесами")
        if not body.pid and not body.name:
            err(400, "Вкажіть pid або name")
        if body.pid == os.getpid():
            err(403, "Hub не завершує сам себе")
        if body.name and body.name.lower().startswith("pythonw"):
            err(403, "Завершення всіх pythonw зупинило б і сам AI Sync Hub — вкажіть конкретний pid (хаб у GET /api/processes позначений hub=true).")
        label = f"pid {body.pid}" if body.pid else f"name {body.name}"

        def run():
            if body.pid:
                core.kill_tree(body.pid) if body.tree else os.kill(body.pid, 9)
                return {"status": "success", "killed": label}
            res = core.run_command(["taskkill", "/F", "/IM", body.name] + (["/T"] if body.tree else []), False, 30)
            return {"status": "success" if res["returncode"] == 0 else "error", "detail": (res["stdout"] + res["stderr"]).strip()}
        needed, reason = approvals.needs_approval("process", label)
        if needed:
            rec = approvals.create("process", f"Завершити процес {label}", reason, runner=run)
            return JSONResponse({"status": "approval_required", "approval_id": rec["id"], "reason": reason, "poll": f"/api/approvals/{rec['id']}"}, status_code=202)
        res = await run_in_threadpool(run)
        log.add("shell", f"Процес завершено: {label}", "warn")
        return res

    # ── screenshot / clipboard / notify ─────────────────────────────────────
    async def _screenshot(filename, region, scale, format, quality, inline, save):
        feature("screenshots", "знімки екрана")
        reg = None
        if region:
            try:
                reg = tuple(int(x) for x in region.split(","))
                assert len(reg) == 4
            except Exception:
                err(400, "region має вигляд x,y,w,h")
        try:
            data, size = await run_in_threadpool(core.screenshot_png, reg, scale, format, quality)
        except Exception as e:
            err(500, f"Знімок не вдався: {e}")
        path = None
        if save:
            name = os.path.basename(filename) or "screenshot.png"
            if format.lower() in ("jpg", "jpeg") and not name.lower().endswith((".jpg", ".jpeg")):
                name = os.path.splitext(name)[0] + ".jpg"
            path = os.path.join(hub.paths.received, name)
            with open(path, "wb") as f:
                f.write(data)
        log.add("system", f"Знімок екрана {size[0]}×{size[1]}{' → ' + os.path.basename(path) if path else ''}")
        if inline:
            return Response(content=data, media_type="image/jpeg" if format.lower() in ("jpg", "jpeg") else "image/png",
                            headers={"X-Image-Size": f"{size[0]}x{size[1]}", "X-Saved-Path": path or ""})
        return {"status": "success", "path": path, "filename": os.path.basename(path) if path else None, "width": size[0], "height": size[1], "bytes": len(data)}

    async def _window_shot(window, filename, scale, format, quality, inline, save, method, client, restore):
        feature("screenshots", "знімки екрана")
        try:
            import hub_runtime.services.windows as hub_win
            img, info = await run_in_threadpool(hub_win.capture_window, window, method, bool(client), bool(restore))
            data, size = hub_win.encode(img, scale, format, quality)
        except RuntimeError as e:
            err(404 if "не знайдено" in str(e) else 409, str(e))
        except Exception as e:
            err(500, f"Знімок вікна не вдався: {e}")
        path = None
        if save:
            name = os.path.basename(filename) or "window.png"
            if format.lower() in ("jpg", "jpeg") and not name.lower().endswith((".jpg", ".jpeg")):
                name = os.path.splitext(name)[0] + ".jpg"
            path = os.path.join(hub.paths.received, name)
            with open(path, "wb") as f:
                f.write(data)
        log.add("system", f"Знімок вікна «{info['title'][:60]}» {size[0]}×{size[1]} ({info['method']}){' → ' + os.path.basename(path) if path else ''}")
        if inline:
            return Response(content=data, media_type="image/jpeg" if format.lower() in ("jpg", "jpeg") else "image/png",
                            headers={"X-Image-Size": f"{size[0]}x{size[1]}", "X-Saved-Path": path or "", "X-Window": str(info["hwnd"]), "X-Window-Method": info["method"]})
        return {"status": "success", "path": path, "filename": os.path.basename(path) if path else None, "width": size[0], "height": size[1], "bytes": len(data), "window": info}

    @app.get("/api/windows")
    def windows(all: int = 0):
        """Top-level windows (front-to-back): hwnd, title, process, pid, rect, minimized, foreground."""
        try:
            import hub_runtime.services.windows as hub_win
            rows = hub_win.list_windows(bool(all))
        except Exception as e:
            err(500, f"Список вікон недоступний: {e}")
        return {"windows": rows, "count": len(rows), "hint": "GET /api/screenshot?window=<частина заголовка | hwnd | pid:N | name.exe> — знімок саме цього вікна, навіть якщо воно перекрите"}

    @app.get("/api/screenshot")
    async def screenshot_get(region: str = "", scale: float = 1.0, format: str = "png", quality: int = 85, inline: int = 1, save: int = 0, filename: str = "screenshot.png",
                             window: str = "", method: str = "auto", client: int = 0, restore: int = 0):
        """GET → the image itself (inline=1 by default); add save=1 to also keep a copy in received_files.
        window=<title|hwnd|pid:N|name.exe> captures just that window (PrintWindow — works when covered); method=auto|print|screen; client=1 — without the title bar."""
        if window:
            return await _window_shot(window, filename, scale, format, quality, inline, save, method, client, restore)
        return await _screenshot(filename, region, scale, format, quality, inline, save)

    @app.post("/api/screenshot")
    async def screenshot_post(filename: str = "screenshot.png", region: str = "", scale: float = 1.0, format: str = "png", quality: int = 85, inline: int = 0, save: int = 1,
                              window: str = "", method: str = "auto", client: int = 0, restore: int = 0):
        """POST → saves into received_files and returns JSON {path, width, height} (v3-compatible)."""
        if window:
            return await _window_shot(window, filename, scale, format, quality, inline, save, method, client, restore)
        return await _screenshot(filename, region, scale, format, quality, inline, save)

    @app.get("/api/clipboard")
    async def clipboard_get():
        if ui_bridge:
            return {"text": await run_in_threadpool(ui_bridge.clipboard_get)}
        res = core.run_command("Get-Clipboard -Raw", "powershell", 15)
        return {"text": res["stdout"]}

    @app.post("/api/clipboard")
    async def clipboard_set(body: Clip):
        if ui_bridge:
            await run_in_threadpool(ui_bridge.clipboard_set, body.text)
        else:
            core.run_command(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value ([Console]::In.ReadToEnd())"], False, 15)
        log.add("system", "Буфер обміну оновлено агентом")
        return {"status": "success"}

    @app.post("/api/notify")
    def notify_user(body: Notify):
        ok = core.notify(body.title, body.text, bool(cfg.get("notifications", True)))
        if ui_bridge:
            ui_bridge.notify(body.title, body.text)
        log.add("message", f"Сповіщення: {body.title} — {body.text[:120]}")
        return {"status": "success", "toast": ok}

    # ── messages ────────────────────────────────────────────────────────────
    @app.get("/api/messages")
    def get_messages(chat: str = "", since_id: int = 0, limit: int = 100):
        ch = getattr(hub, "chats", None)
        if ch is not None and chat:
            return {"status": "success", "count": len(ch.messages(chat, since_id=since_id, limit=limit)),
                    "messages": ch.messages(chat, since_id=since_id, limit=limit)}
        return {"status": "success", "count": 0, "messages": [],
                "deprecated": "Використовуйте GET /api/chats/{chat_id}/messages."}

    @app.post("/api/window/show")
    def window_show():
        if ui_bridge is not None and hasattr(ui_bridge, "show_window_sig"):
            ui_bridge.show_window_sig.emit()
        return {"ok": True}

    @app.post("/api/system/restart")
    def system_restart():
        log.add("system", "Запит на штатний перезапуск AI Sync Hub через API")
        if ui_bridge is not None and hasattr(ui_bridge, "restart_sig"):
            ui_bridge.restart_sig.emit()
            return {"ok": True, "mode": "ui"}
        return {"ok": False, "detail": "Вікно програми недоступне"}

    @app.get("/api/questions")
    def questions_list(state: str = "open", chat_id: str = "", limit: int = 100):
        q = hub.questions
        if q is None:
            return {"items": [], "summary": {"open": 0}}
        items = q.all(state=state, chat_id=chat_id or None, limit=limit)
        return {"items": [q.public(x) for x in items[-limit:]], "summary": q.summary()}

    @app.get("/api/questions/badge")
    def questions_badge():
        q = hub.questions
        return q.summary() if q is not None else {"open": 0}

    @app.post("/api/questions/ingest")
    def questions_ingest(body: QuestionIngest):
        """Ручне додавання питання (тести, зовнішні інтеграції)."""
        q = hub.questions
        if q is None:
            err(503, "Міст питань недоступний")
        item = q.ingest(body.chat_id, body.text, body.title, body.url, body.options, body.fingerprint)
        return {"status": "success" if item else "ignored", "item": q.public(item) if item else None}

    @app.get("/api/questions/{qid}")
    def questions_get_one(qid: str):
        q = hub.questions
        if q is None:
            err(503, "Міст питань недоступний")
        it = q.get(qid)
        if not it:
            err(404, "Питання не знайдено")
        return {"status": "success", "item": q.public(it)}

    @app.get("/api/questions/{qid}/wait")
    def questions_wait(qid: str, timeout: float = 25.0):
        q = hub.questions
        if q is None:
            err(503, "Міст питань недоступний")
        it = q.wait_for_answer(qid, timeout=timeout)
        if not it:
            err(404, "Питання не знайдено")
        return {"status": it.get("status") or "open", "answered": (it.get("status") == "answered"), "item": q.public(it)}

    @app.post("/api/questions")
    def questions_ask(body: QuestionIngest):
        """4.9.4: агент питає користувача через API (розширення більше не переносить питання
        зі сторінки arena.ai). chat_id — id чату хаба (chat-…); відповідь прийде повідомленням
        у той самий чат і через GET /api/questions."""
        q = hub.questions
        if q is None:
            err(503, "Міст питань недоступний")
        item = q.ingest(
            body.chat_id, body.text, body.title, body.url, body.options, body.fingerprint,
            kind="api", agent_name=body.agent_name or "", timeout_sec=body.timeout_sec or 180,
            wait_mode=body.wait_mode or "waiting", parallel_note=body.parallel_note or "",
        )
        if not item:
            err(400, "Порожнє питання або не вказано chat_id")
        return {"status": "success", "ok": True, "item": q.public(item)}

    @app.post("/api/questions/{qid}/extend")
    def questions_extend(qid: str, body: QuestionExtend):
        q = hub.questions
        if q is None:
            err(503, "Міст питань недоступний")
        item = q.extend_deadline(qid, extra_seconds=body.seconds or 120)
        if not item:
            err(404, "Питання не знайдено")
        return {"status": "success", "ok": True, "item": item}

    @app.post("/api/questions/{qid}/answer")
    def questions_answer(qid: str, body: QuestionAnswer):
        q = hub.questions
        if q is None:
            err(503, "Міст питань недоступний")
        item, why = q.answer(qid, body.text, by=body.by or "user", via="api", agent=body.agent or "")
        if why == "not_found":
            err(404, "Питання не знайдено")
        if why == "empty":
            err(400, "Порожня відповідь")
        if why == "closed":
            return {"status": "closed", "item": q.public(item), "detail": "Питання вже закрите"}
        log.add("message", f"Відповідь на питання {qid}: {body.text[:160]}", "ok")
        return {"status": "success", "item": q.public(item)}

    @app.post("/api/questions/{qid}/auto")
    def questions_auto(qid: str, body: QuestionAuto):
        q = hub.questions
        if q is None:
            err(503, "Міст питань недоступний")
        item, why = q.auto_route(qid, body.agent or "", body.note or "")
        if why:
            err(404, "Питання не знайдено")
        log.add("message", f"Питання {qid} віддано агенту «{body.agent or 'команда'}» (авто-режим)", "ok")
        return {"status": "success", "item": q.public(item)}

    @app.post("/api/questions/{qid}/dismiss")
    def questions_dismiss(qid: str):
        q = hub.questions
        if q is None:
            err(503, "Міст питань недоступний")
        item = q.dismiss(qid)
        if not item:
            err(404, "Питання не знайдено")
        return {"status": "success", "item": q.public(item)}

    # ── log ─────────────────────────────────────────────────────────────────
    # ── 4.9: чати з агентами (сторінка «Чат з агентом») ─────────────────────
    chats = getattr(hub, "chats", None)

    def need_chats():
        if chats is None:
            err(503, "Реєстр чатів недоступний.")

    def chat_of(cid):
        need_chats()
        c = chats.get(cid)
        if not c:
            err(404, f"Чат «{cid}» не знайдено. Список: GET /api/chats")
        return c

    @app.get("/api/chats")
    def chats_list(include_archived: int = 1, with_messages: int = 0):
        need_chats()
        items = [chats.public(c, with_messages) for c in chats.all(include_archived=bool(include_archived))]
        return {"status": "success", "ok": True, "total": len(items), "chats": items, "summary": chats.summary(),
                "auto_clean": {"enabled": chats.auto_clean_enabled(), "days": chats.auto_clean_days()}}

    @app.get("/api/chats/folders")
    def chats_folders():
        need_chats()
        return {"status": "success", "ok": True, "folders": chats.selectable_folders()}

    @app.get("/api/chats/badge")
    def chats_badge():
        need_chats()
        s = chats.summary()
        q = getattr(hub, "questions", None)
        s["questions"] = len(q.open_items()) if q is not None else 0
        return {"status": "success", "ok": True, **s}

    @app.post("/api/chats/cleanup")
    def chats_cleanup(body: ChatCleanup):
        need_chats()
        if body.days:
            cfg.set("chat_auto_clean_days", max(1, int(body.days)))
        removed = chats.auto_clean(force=bool(body.force))
        return {"status": "success", "ok": True, "removed": removed,
                "enabled": chats.auto_clean_enabled(), "days": chats.auto_clean_days()}

    @app.post("/api/chats")
    def chats_create(body: ChatCreate):
        need_chats()
        try:
            c = chats.create(body.name, body.folders or [], body.goal or "", body.agent_name or "")
        except Exception as e:
            err(getattr(e, "status", 400), str(e))
        return {"status": "success", "ok": True, "chat": chats.public(c, 50), "invite": chats.invite_text(c["id"], mask=True)}

    @app.get("/api/chats/{cid}")
    def chats_get(cid: str, with_messages: int = 200):
        c = chat_of(cid)
        return {"status": "success", "ok": True, "chat": chats.public(c, with_messages)}

    @app.patch("/api/chats/{cid}")
    def chats_patch(cid: str, body: ChatPatch):
        c = chat_of(cid)
        try:
            if body.name is not None and body.name.strip() and body.name.strip() != c.get("name"):
                c = chats.rename(cid, body.name)
            if body.folders is not None:
                c = chats.set_folders(cid, body.folders)
            if body.goal is not None:
                c = chats.set_goal(cid, body.goal)
            if body.agent_name is not None:
                c["agent_name"] = str(body.agent_name)[:60]
                chats._save()
            if body.archived is not None:
                c = chats.archive(cid, bool(body.archived))
        except Exception as e:
            err(getattr(e, "status", 400), str(e))
        return {"status": "success", "ok": True, "chat": chats.public(c, 0)}

    @app.delete("/api/chats/{cid}")
    def chats_delete(cid: str, files: int = 1):
        chat_of(cid)
        try:
            chats.delete(cid, remove_files=bool(files))
        except Exception as e:
            err(getattr(e, "status", 400), str(e))
        return {"status": "success", "ok": True}

    @app.get("/api/chats/{cid}/messages")
    def chats_messages(cid: str, since_id: int = 0, limit: int = 200, mark_read: int = 0, noseen: int = 0):
        chat_of(cid)
        items = chats.messages(cid, since_id=since_id, limit=limit, mark_ai_read=not bool(noseen))
        if mark_read:
            chats.mark_read(cid)
            msgs.mark_read(chat=cid)
        if not noseen:
            try:
                chats.agent_seen(cid)
                with chats.lock:
                    raw_all = chats._load_messages(cid)
                    dirty_read = False
                    for m in raw_all:
                        if m.get("sender") == "user" and (not m.get("read_by_ai") or (m.get("delivery") or "") in ("", "waiting", "queued")):
                            m["read_by_ai"] = True
                            m["read_ts"] = time.time()
                            m["delivery"] = "seen"
                            dirty_read = True
                    if dirty_read:
                        c_obj = chats.get(cid)
                        if c_obj is not None:
                            c_obj["typing_until"] = time.time() + 35.0
                        chats._save_messages(cid)
                        chats._emit("message", cid, {})
                items = chats.messages(cid, since_id=since_id, limit=limit)
            except Exception:
                pass
        last_ai = max([int(m.get("id") or 0) for m in items if m.get("sender") == "ai"] or [0])
        unans = [m for m in items if m.get("sender") == "user" and int(m.get("id") or 0) > last_ai]
        return {
            "status": "success",
            "ok": True,
            "chat": cid,
            "count": len(items),
            "messages": items,
            "reply_required": bool(unans),
            "unanswered_count": len(unans),
            "instruction": f"Користувач чекає на миттєву відповідь — ОДРАЗУ надішли повну відповідь у POST /api/chats/{cid}/messages!" if unans else "",
        }

    @app.post("/api/chats/bind")
    def chats_bind(body: ChatBind):
        """4.9.4: привʼязка чату до агента за кодом — єдиний спосіб «підключення» тепер."""
        need_chats()
        try:
            c = chats.bind(body.code, body.agent_name or "")
        except Exception as e:
            err(getattr(e, "status", 400), str(e))
        return {"status": "success", "ok": True, "chat": chats.public(c, 0),
                "chat_id": c["id"], "name": c.get("name"),
                "next": f"GET /api/chats/{c['id']}/messages — нові повідомлення; "
                        f"POST /api/chats/{c['id']}/messages {{\"text\": \"…\", \"sender\": \"ai\"}} — твоя відповідь"}

    @app.post("/api/chats/{cid}/messages")
    def chats_post_message(cid: str, body: ChatMessageCreate):
        chat_of(cid)
        text = (body.text or "").strip()
        if not text:
            err(400, "Текст не може бути порожнім.")
        atts = []
        for a in body.attachments or []:
            if a.get("category") and a.get("filepath"):
                fp = safe(a["category"], a["filepath"])
                atts.append({"name": os.path.basename(fp), "path": fp})
            elif a.get("path"):
                atts.append({"name": a.get("name") or os.path.basename(a["path"]), "path": a["path"]})
        try:
            m = chats.add_message(cid, text, sender=body.sender or "ai", reply_to=body.reply_to,
                                  attachments=atts, via="api", status=body.status, agent_name=body.agent_name or "")
        except Exception as e:
            err(getattr(e, "status", 400), str(e))
        if (body.sender or "ai") != "user":
            pass  # 4.15: сповіщення охайно показує MainWindow.on_chat_event
        return {"status": "success", "ok": True, "message": m, "chat": cid}

    @app.post("/api/chats/{cid}/status")
    def chats_status(cid: str, body: ChatStatus):
        chat_of(cid)
        try:
            m = chats.set_status(cid, body.mid, body.status, body.reply)
        except Exception as e:
            err(getattr(e, "status", 400), str(e))
        return {"status": "success", "ok": True, "message": m}

    @app.patch("/api/chats/{cid}/messages/{mid}")
    def chats_edit(cid: str, mid: int, body: MessageEdit):
        chat_of(cid)
        try:
            m = chats.edit_message(cid, mid, body.text)
        except Exception as e:
            err(getattr(e, "status", 400), str(e))
        return {"status": "success", "ok": True, "message": m}

    @app.post("/api/chats/{cid}/messages/{mid}/done")
    async def chat_msg_mark_done(cid: str, mid: int, request: Request):
        c = chat_of(cid)
        try:
            body = await request.json()
        except Exception:
            body = {}
        done_val = bool(body.get("done", True))
        note_val = str(body.get("note") or "")
        who_val = str(body.get("agent_name") or AGENT.get() or "ШІ-агент")
        updated = chats.mark_done(c["id"], [mid], done=done_val, note=note_val, agent_name=who_val)
        return {"ok": True, "updated": updated}

    @app.delete("/api/chats/{cid}/messages/{mid}")
    def chats_delete_message(cid: str, mid: int):
        chat_of(cid)
        ok = chats.delete_message(cid, mid)
        if not ok:
            err(404, "Повідомлення не знайдено")
        return {"status": "success", "ok": True}

    @app.delete("/api/chats/{cid}/messages")
    def chats_clear(cid: str):
        chat_of(cid)
        chats.clear(cid)
        log.add("message", f"Історію чату {cid} очищено", "warn")
        return {"status": "success", "ok": True}

    @app.get("/api/chats/{cid}/invite")
    def chats_invite(cid: str, mask: int = 0):
        chat_of(cid)
        text = chats.invite_text(cid, mask=bool(mask))
        return {"status": "success", "ok": True, "chat": cid, "code": chats.get(cid).get("code"),
                "url": chats._public_base(), "bootstrap": chats._bootstrap_url(), "text": text}

    @app.post("/api/chats/{cid}/invite")
    def chats_invite_copy(cid: str):
        chat_of(cid)
        text = chats.invite_text(cid)
        if ui_bridge:
            try:
                ui_bridge.clipboard_set(text)
            except Exception:
                pass
        return {"status": "success", "ok": True, "text": text}

    @app.post("/api/chats/{cid}/open")
    def chats_open(cid: str):
        """Відкрити чат arena.ai у фоновому вікні (ваші вкладки не перемикаються)."""
        c = chat_of(cid)
        if getattr(hub, "bridge", None) is None:
            err(503, "Міст розширення недоступний")
        arena = (c.get("arena") or {}).get("chat_id") or ""
        url = (c.get("arena") or {}).get("url") or "https://arena.ai/"
        cmd = hub.bridge.command("open", {"url": url, "background": False, "chat": cid}, arena_id=arena)
        return {"status": "success", "ok": True, "command": cmd.get("id"), "url": url}

    @app.post("/api/chats/{cid}/send")
    def chats_send(cid: str, body: ChatMessageCreate):
        """4.9.5: надсилання у вкладку arena.ai — лише ВРУЧНУ, кнопкою «Написати в arena»
        у вікні програми (внутрішній виклик, не HTTP). Через API — заборонено, щоб агенти
        не могли друкувати одне одному в чатах arena.
        Листування: POST /api/chats/{cid}/messages (агент читає чергу сам через тунель)."""
        err(410, "4.9.5: надсилання у вкладку arena.ai — лише вручну кнопкою «Написати в arena» "
                 "у вікні програми (не через API). Листування: POST /api/chats/{chat_id}/messages")

    @app.get("/api/chats/{cid}/wait")
    async def chats_wait(cid: str, since_id: int = 0, timeout: int = 50):
        need_chats()
        chat_of(cid)
        return await asyncio.to_thread(chats.wait, cid, since_id, timeout)

    @app.post("/api/chats/{cid}/progress")
    def chats_progress(cid: str, body: ChatProgress):
        need_chats()
        chat_of(cid)
        st = chats.set_progress(cid, body.text, body.percent, body.active)
        return {"status": "success", "ok": True, "progress": st}

    @app.get("/api/chats_search")
    def chats_search(q: str = "", limit: int = 40):
        need_chats()
        return {"status": "success", "ok": True, "results": chats.search_all(q, limit=limit)}

    @app.get("/api/log")
    def get_log(limit: int = 200, kind: str = "", q: str = ""):
        return {"records": log.recent(limit, kind or None, q)}

    try:
        hub.write_ext_config()          # 4.8: ключ і адреса лежать у папці розширення — вписувати руками не треба
    except Exception:
        pass

    if True:
        try:
            import hub_runtime.api.routes as hub_routes

            def run_agent_command(command, shell, timeout, cwd_full, actor):
                text = command
                guard_self_kill(text)
                cap = hub.safety("max_shell_timeout")
                timeout = min(max(5, int(timeout or 120)), cap)
                needed, reason = approvals.needs_approval("shell", text)
                sh = shell if shell in ("cmd", "powershell", "python") else True
                runner = lambda: hub.exec_gate.run(actor, command, lambda: core.run_command(command, sh, timeout, cwd_full, None, int(cfg.get("max_output_bytes") or 400_000), output_dir=hub.paths.output_dir),
                                                   cwd=cwd_full, shell=sh, label=command)
                if needed:
                    rec = approvals.create("shell", text, f"{actor} · {reason}", runner=runner)
                    t_end = time.time() + 150              # людина бачить запит у програмі й натискає «Дозволити»
                    while time.time() < t_end and rec["state"] in ("pending", "approved"):
                        time.sleep(1.0)
                    if rec["state"] == "done":
                        return rec.get("result") or {}
                    if rec["state"] == "denied":
                        return {"say": "Людина ВІДХИЛИЛА цю команду. Не повторюй її — зроби інакше або спитай (`python3 hub.py ask`)."}
                    return {"say": f"Команда потребує дозволу людини ({reason}). Запит {rec['id']} висить у програмі. "
                                   "Не повторюй її зараз — продовжуй іншу роботу або заверши хід; результат буде в журналі."}
                res = runner()
                log.add("shell", f"{actor}: {text[:200]} → код {res.get('returncode')}", "ok" if res.get("returncode") == 0 else "warn")
                return res

            hub_routes.register(app, hub, hub_routes.Ctx(err=err, feature=feature, guard_disk=guard_disk, ui_bridge=ui_bridge,
                                                 run_agent_command=run_agent_command))
        except Exception as e:
            import traceback
            log.add("system", f"Маршрути 5.0 не зареєстровано: {e}\n{traceback.format_exc()[-800:]}", "error")
    # ── 6.6: підключення розширення без ключа у файлі ──────────────────────
    @app.post("/api/v5/pair/request")
    async def pair_request(request: Request):
        if not hub_guard.is_local_request(request):
            return JSONResponse({"detail": "Підключення розширення можливе лише з цього компʼютера.",
                                 "local_only": True}, status_code=403)
        b = {}
        try:
            b = await request.json()
        except Exception:
            pass
        try:
            out = hub.pairing.request(ip=hub_guard.ip_of(request),
                                      ua=request.headers.get("user-agent") or (b or {}).get("ua") or "")
        except ValueError as e:
            return JSONResponse({"detail": str(e)}, status_code=429)
        try:
            if ui_bridge is not None and getattr(ui_bridge, "notify", None):
                ui_bridge.notify("AI Sync Hub", "Розширення просить підключення. Підтвердьте у вікні програми: "
                                                f"{out['code']}")
        except Exception:
            pass
        return out

    @app.post("/api/v5/pair/claim")
    async def pair_claim(request: Request):
        if not hub_guard.is_local_request(request):
            return JSONResponse({"detail": "Підключення розширення можливе лише з цього компʼютера.",
                                 "local_only": True}, status_code=403)
        try:
            b = await request.json()
        except Exception:
            b = {}
        code = str((b or {}).get("code") or "").strip().upper()
        try:
            hub.pairing.claim(code)
        except KeyError as e:
            return JSONResponse({"detail": str(e).strip("'\"")}, status_code=404)
        except PermissionError as e:
            return JSONResponse({"detail": str(e)}, status_code=403)
        return {"ok": True, "hub_url": f"http://127.0.0.1:{hub.port}",
                "key": cfg.get("access_key") or "", "hub_version": core.VERSION}

    @app.get("/api/v5/pair/pending")
    def pair_pending():
        return {"items": hub.pairing.pending(), "stats": hub.pairing.snapshot()["stats"]}

    @app.post("/api/v5/pair/approve")
    async def pair_approve(request: Request):
        try:
            b = await request.json()
        except Exception:
            b = {}
        try:
            item = hub.pairing.approve(str((b or {}).get("code") or ""))
        except KeyError as e:
            return JSONResponse({"detail": str(e).strip("'\"")}, status_code=404)
        return {"ok": True, "item": item}

    @app.post("/api/v5/pair/deny")
    async def pair_deny(request: Request):
        try:
            b = await request.json()
        except Exception:
            b = {}
        try:
            hub.pairing.deny(str((b or {}).get("code") or ""))
        except KeyError as e:
            return JSONResponse({"detail": str(e).strip("'\"")}, status_code=404)
        return {"ok": True}

    from hub_optional_runtime import public as public_runtime, RoomProtocol
    if public_runtime(hub):
        hub_rooms = RoomProtocol
        hub.rooms = None
    else:
        import hub_runtime.rooms.sessions as hub_rooms
        hub_rooms.register(app, hub)
    # Лише читання локальних даних WorkBuddy; жодних його процесів чи хмарних адрес.
    try:
        import wb_bridge
        wb_bridge.register(app, hub)
    except Exception as e:
        log.add("system", f"Міст WorkBuddy не зареєстровано: {e}", "error")
    _register_modules(app, hub, ui_bridge)
    return app


def run_server(app, port, log=None):
    """Blocking uvicorn runner (called from a thread)."""
    import uvicorn
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None, log_level="warning", access_log=False, timeout_keep_alive=30)
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    return server
