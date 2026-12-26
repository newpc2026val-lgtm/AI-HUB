"""Trusted first-party Orbit assets and user-mediated source selection.
No API path inputs, remote requests, code eval, or persistent asset tickets.
"""
import json
import os
import secrets
import threading
import time
from starlette.concurrency import run_in_threadpool
from fastapi import Request
from fastapi.responses import JSONResponse,Response
from hub_modules import ModuleError, _checked
PREFIX="/ui/trusted-modules/hub.pet/1.0.0/"
COOKIE="hub_pet_asset_ticket"
AUTH="/api/modules/pet-assets/session"
SELECT="/api/modules/pet-source/select"
LOCAL_OPEN="/api/modules/local/open"
TTL=30
HEADERS={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff",
         "Cross-Origin-Resource-Policy":"same-origin"}
def reject(detail,status):
    return JSONResponse({"detail":detail},status_code=status,headers=HEADERS)
def _local_origin(request,hub,*,owner):
    # Browser-controlled request metadata + exact loopback authority. Never
    # trust forwarded headers or a localhost referer from another port.
    host=request.headers.getlist("host")
    names={"127.0.0.1:"+str(hub.port),"localhost:"+str(hub.port),"[::1]:"+str(hub.port)}
    if len(host)!=1 or host[0] not in names:return None
    if request.client is None or request.client.host not in ("127.0.0.1","::1"):return None
    for k in request.headers:
        if k.lower().startswith("x-forwarded-") or k.lower() in {
            "forwarded","via","cf-connecting-ip","true-client-ip","x-real-ip","x-client-ip",
            "x-agent-id","x-agent-secret","x-chat-token","x-chat-id","authorization",
        } or k.lower().startswith("x-room-"):
            return None
    if request.scope.get("query_string"):return None
    expected="http://"+host[0]
    origin=request.headers.getlist("origin")
    if owner and origin!=[expected]:return None
    if not owner and origin not in ([],[expected]):return None
    if request.headers.getlist("sec-fetch-site")!=["same-origin"]:return None
    if owner:
        keys=request.headers.getlist("x-hub-key")
        if len(keys)!=1 or not hub.check_key(keys[0]):return None
    return expected
async def _exact_body(request,expected):
    if request.headers.get("content-type","").split(";",1)[0].strip().lower()!="application/json":return False
    raw=bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw)>128:return False
    try:
        def pairs(items):
            out={}
            for key,value in items:
                if key in out:raise ValueError("Duplicate field")
                out[key]=value
            return out
        obj=json.loads(raw,object_pairs_hook=pairs)
        return type(obj) is dict and obj.keys()==expected.keys() and all(obj[k] is v for k,v in expected.items())
    except (ValueError,UnicodeError):return False
class TicketStore:
    def __init__(self,clock=time.monotonic):
        self.clock=clock;self.guard=threading.Lock();self.tickets={}
    def issue(self,origin,registry,revision):
        token=secrets.token_urlsafe(32)
        with self.guard:
            now=self.clock()
            self.tickets={k:v for k,v in self.tickets.items() if v[0]>now}
            while len(self.tickets)>=16:self.tickets.pop(next(iter(self.tickets)))
            self.tickets[token]=(now+TTL,origin,registry,revision)
        return token
    def check(self,token,origin,registry):
        if not isinstance(token,str):return None
        with self.guard:
            item=self.tickets.get(token)
            if item is None:return None
            expiry,bound,reg,rev=item
            if expiry<=self.clock():
                self.tickets.pop(token,None);return None
            return rev if bound==origin and reg is registry else None
def register_pet_host(app,hub,ui_bridge=None,*,clock=time.monotonic):
    tickets=TicketStore(clock);picker_lock=threading.Lock()

    @app.middleware("http")
    async def no_pet_cors(request,call_next):
        path=request.url.path
        reserved=path in (AUTH,SELECT,LOCAL_OPEN,"/ui/trusted-modules") or path.startswith("/ui/trusted-modules/")
        if reserved and request.method=="OPTIONS":
            return reject("Cross-origin pet requests not supported",403)
        response=await call_next(request)
        if reserved:
            # This barrier is registered after the general CORS middleware.
            # No credentialed or CORS-readable pet response, even error bodies.
            for name in list(response.headers):
                if name.lower().startswith("access-control-"):
                    del response.headers[name]
        return response

    @app.post(AUTH)
    async def pet_asset_session(request:Request):
        origin=_local_origin(request,hub,owner=True)
        if origin is None:return reject("Local owner required",403)
        if not await _exact_body(request,{}):return reject("Invalid pet asset session",400)
        reg=getattr(hub,"module_registry",None)
        if reg is None:return reject("Pet module unavailable",404)
        try:
            revision=reg.snapshot()["revision"];reg.pet_asset("orbit.js",revision=revision)
        except (ModuleError,OSError,ValueError):return reject("Pet module unavailable",404)
        response=JSONResponse({"ok":True},headers=HEADERS)
        # Plain HTTP loopback transport: no Secure cookie claim. HttpOnly,
        # Strict and path-only capability; never put the Hub key/token in URLs.
        response.set_cookie(COOKIE,tickets.issue(origin,reg,revision),max_age=TTL,
                            path=PREFIX,httponly=True,samesite="strict",secure=False)
        return response

    def pet_asset(request,name):
        origin=_local_origin(request,hub,owner=False)
        if origin is None:return reject("Local pet asset request required",403)
        reg=getattr(hub,"module_registry",None)
        revision=tickets.check(request.cookies.get(COOKIE),origin,reg)
        if revision is None:return reject("Pet asset authorization required",403)
        try:
            data,media=reg.pet_asset(name,revision=revision)
            return Response(data,media_type=media,headers=HEADERS)
        except ModuleError as exc:return reject("Pet artifact unavailable",404 if exc.status!=403 else 403)
        except (OSError,ValueError):return reject("Pet artifact unavailable",404)

    @app.get(PREFIX+"orbit.js")
    def pet_js(request:Request):return pet_asset(request,"orbit.js")
    @app.get(PREFIX+"orbit.css")
    def pet_css(request:Request):return pet_asset(request,"orbit.css")
    # Registered before the generic /ui path in the real host.
    @app.get("/ui/trusted-modules")
    def reserved_root():return reject("Unknown trusted module artifact",404)
    @app.get("/ui/trusted-modules/{path:path}")
    def reserved(path:str):return reject("Unknown trusted module artifact",404)

    @app.post(LOCAL_OPEN)
    async def open_local_folder(request:Request):
        # Exact owner click and host-derived folder; no arbitrary path, mkdir or package install.
        if _local_origin(request,hub,owner=True) is None:return reject("Local owner required",403)
        if not await _exact_body(request,{"confirm":True}):return reject("Confirm local folder opening",400)
        reg=getattr(hub,"module_registry",None)
        if reg is None:return reject("Local module folder unavailable",409)
        def open_known():
            folder=_checked(reg.root / "Modules" / "local",directory=True)
            paths=getattr(hub,"paths",None)
            if getattr(paths,"public_install",False):
                from hub_data_locations import _ordinary
                if folder!=paths.locations.modules_local:raise ValueError("Mismatched public location")
                _ordinary(folder,must_exist=True)
            if not folder.is_dir():raise ValueError("Missing module folder")
            os.startfile(str(folder),"explore")
        try:
            await run_in_threadpool(open_known)
            return JSONResponse({"ok":True},headers=HEADERS)
        except (ModuleError,OSError,ValueError):return reject("Local module folder unavailable",409)

    @app.post(SELECT)
    async def select_source(request:Request):
        if _local_origin(request,hub,owner=True) is None:return reject("Local owner required",403)
        if not await _exact_body(request,{"confirm":True}):return reject("Confirm native package selection",400)
        reg=getattr(hub,"module_registry",None)
        picker=getattr(ui_bridge,"pick_pet_package",None)
        if reg is None or not reg.pet_selection_supported() or not callable(picker):
            return reject("Native package selection unavailable",409)
        if not picker_lock.acquire(blocking=False):return reject("Native package selection pending",409)
        try:
            selected=await run_in_threadpool(picker)
            if not selected:return JSONResponse({"ok":True,"selected":False},headers=HEADERS)
            if getattr(hub,"module_registry",None) is not reg:return reject("Module registry changed",409)
            await run_in_threadpool(reg.select_pet_source,selected)
            return JSONResponse({"ok":True,"selected":True},headers=HEADERS)
        except (ModuleError,OSError,ValueError):return reject("Selected package did not match release pins",409)
        finally:picker_lock.release()
    return tickets
