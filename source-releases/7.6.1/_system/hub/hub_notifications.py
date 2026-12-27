"""Local notification ledger for verified public catalog changes and release metadata.
No account reads, credential use, arbitrary URLs, downloads, or automatic installs.
"""
from __future__ import annotations
import http.client
import json
import re
import ssl
import time
from pathlib import Path
from threading import RLock
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from module_catalog_remote import (_guard,_loads,_dump,_atomic,_bound_read,_profile_lock,
                                  _matches,COMMIT,MID,VER,HASH,REPO,HOST,MAX_RETAINED)
from pet_host_routes import _local_origin
from pet_package import PET_ID,VERSION as PET_VERSION,PINS
MAX_STATE=128*1024
MAX_RELEASE=128*1024
MAX_ITEMS=128
MAX_OVERFLOW=2**31-1
SUCCESS_TTL=1800
OFFLINE_TTL=300
RATE_TTL=3600
RELEASE_PATH=REPO+"/releases/latest"
ERRORS={"unavailable","rate-limited","invalid-metadata"}
class NotificationError(ValueError):pass
def need(ok):
    if not ok:raise NotificationError("Invalid notification state or metadata")
def version(s):
    if type(s) is not str:return None
    s=s.removeprefix("v")
    return tuple(map(int,s.split("."))) if _matches(VER,s) else None
def module_key(mid,ver):
    need((_matches(MID,mid) or mid==PET_ID) and _matches(VER,ver))
    return mid+"@"+ver
def key_parts(key):
    need(type(key) is str and key.count("@")==1)
    mid,ver=key.split("@");need(module_key(mid,ver)==key);return mid,ver
def fresh():
    return {"schema":1,"catalog_baseline":False,"first_baseline":False,"catalog_known":[],"first_known":[],
            "release_max":None,"release_attempt":0,"release_success":0,"release_error":None,
            "items":[],"overflow":0}
def now():return int(time.time())
def item_id(kind,mid,ver):return ("release:"+ver) if kind=="release" else ("module:"+module_key(mid,ver))
def _release():
    """A single fixed official HTTPS feed read. Metadata only, never follow a URL."""
    conn=None
    try:
        conn=http.client.HTTPSConnection(HOST,timeout=8,context=ssl.create_default_context())
        conn.request("GET",RELEASE_PATH,headers={"Accept":"application/vnd.github+json","Accept-Encoding":"identity",
          "User-Agent":"AI-Sync-Hub-Rebuilt/release-notifications","X-GitHub-Api-Version":"2022-11-28"})
        r=conn.getresponse()
        if r.status==404:return None
        if r.status==429 or r.status==403 and (r.getheader("X-RateLimit-Remaining")=="0" or r.getheader("Retry-After") is not None):
            raise NotificationError("rate-limited")
        if r.status!=200:raise NotificationError("unavailable")
        need(r.getheader("Content-Encoding","identity").lower()=="identity")
        n=r.getheader("Content-Length");need(n is None or n.isascii() and n.isdecimal() and len(n)<10 and int(n)<=MAX_RELEASE)
        raw=r.read(MAX_RELEASE+1);need(len(raw)<=MAX_RELEASE and (n is None or int(n)==len(raw)))
        data=_loads(raw,MAX_RELEASE);need(type(data) is dict and data.get("draft") is False and data.get("prerelease") is False
           and type(data.get("id")) is int and data["id"]>0
           and type(data.get("tag_name")) is str and data["tag_name"].startswith("v") and version(data["tag_name"]) is not None
           and type(data.get("published_at")) is str and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ",data["published_at"]))
        # No HTML, asset URLs, notes, author details, or claims about installers.
        return ".".join(map(str,version(data["tag_name"])))
    except NotificationError:raise
    except Exception:raise NotificationError("unavailable") from None
    finally:
        if conn is not None:conn.close()

class HubNotifications:
    def __init__(self,root,*,private_root,current_version,release_reader=None):
        private=_guard(Path(private_root).absolute());self.root=_guard(Path(root).absolute())
        need(private.is_dir() and self.root!=private and self.root.is_relative_to(private))
        self.path=_guard(self.root/"ledger.json");self.lock_path=_guard(self.root/".notifications.lock")
        self.current=version(current_version);self.reader=release_reader or _release;self.guard=RLock()
    def _load(self):
        if not _guard(self.path).exists():return fresh()
        d=_loads(_bound_read(self.path,MAX_STATE),MAX_STATE)
        need(type(d) is dict and set(d)==set(fresh()) and type(d["schema"]) is int and d["schema"]==1)
        need(type(d["catalog_baseline"]) is bool and type(d["first_baseline"]) is bool)
        for field,bound,first in (("catalog_known",MAX_RETAINED,False),("first_known",32,True)):
            keys=d[field];need(type(keys) is list and len(keys)<=bound and all(type(k) is str for k in keys) and len(set(keys))==len(keys))
            for k in keys:
                mid,_=key_parts(k);need((mid==PET_ID) if first else bool(_matches(MID,mid)))
        need(d["release_max"] is None or _matches(VER,d["release_max"]))
        need(type(d["release_attempt"]) is int and type(d["release_success"]) is int and
             0<=d["release_success"]<=d["release_attempt"]<=2**53 and (d["release_error"] is None or d["release_error"] in ERRORS))
        need(type(d["overflow"]) is int and 0<=d["overflow"]<=MAX_OVERFLOW)
        need(type(d["items"]) is list and len(d["items"])<=MAX_ITEMS);seen=set()
        for x in d["items"]:
            need(type(x) is dict and set(x)=={"id","kind","module","version","at","read"} and x["kind"] in ("module","release")
                 and _matches(VER,x["version"]) and type(x["at"]) is int and 0<=x["at"]<=2**53 and type(x["read"]) is bool)
            if x["kind"]=="release":need(x["module"] is None)
            else:module_key(x["module"],x["version"])
            need(x["id"]==item_id(x["kind"],x["module"],x["version"]) and x["id"] not in seen);seen.add(x["id"])
        return d
    def _write(self,d):_atomic(self.path,_dump(d))
    def _lock(self):
        _guard(self.root);self.root.mkdir(parents=True,exist_ok=True);_guard(self.root);return _profile_lock(self.lock_path)
    def _due(self,d,t=None):
        if self.current is None:return False
        t=now() if t is None else t
        ttl=RATE_TTL if d["release_error"]=="rate-limited" else OFFLINE_TTL if d["release_error"] else SUCCESS_TTL
        return d["release_attempt"]==0 or t>=d["release_attempt"]+ttl
    def status(self):
        try:
            d=self._load()
            return {"ok":True,"items":list(reversed(d["items"])),"overflow":d["overflow"],
                "unread":sum(not x["read"] for x in d["items"])+d["overflow"],
                "releaseCheckDue":self._due(d),"releaseCheckedAt":d["release_success"],"releaseError":d["release_error"]}
        except Exception:return {"ok":False,"items":[],"overflow":0,"unread":0,"releaseCheckDue":False,"releaseCheckedAt":0,"releaseError":"invalid-metadata"}
    def _append(self,d,kind,mid,ver):
        ident=item_id(kind,mid,ver)
        if any(x["id"]==ident for x in d["items"]):return
        if len(d["items"])==MAX_ITEMS:
            old=next((i for i,x in enumerate(d["items"]) if x["read"]),None)
            if old is None:
                # Never silently clear existing unread records due to the cap.
                d["overflow"]=min(MAX_OVERFLOW,d["overflow"]+1);return
            d["items"].pop(old)
        d["items"].append({"id":ident,"kind":kind,"module":mid,"version":ver,"at":now(),"read":False})
    def record_catalog(self,view):
        """Host-only projection of actual successful metadata reads. First baseline silent."""
        if type(view) is not dict or view.get("ok") is not True or view.get("private") is not False or not _matches(COMMIT,view.get("commit")):return
        entries=view.get("entries");need(type(entries) is list and len(entries)<=MAX_RETAINED)
        keys=[]
        for x in entries:
            need(type(x) is dict and _matches(MID,x.get("id")) and _matches(VER,x.get("version")) and _matches(HASH,x.get("sha256")) and type(x.get("size")) is int and 0<x["size"]<=32768)
            keys.append(module_key(x["id"],x["version"]))
        need(len(set(keys))==len(keys))
        first=view.get("firstParty");first_keys=None
        if type(first) is dict and first.get("status") in ("verified","absent"):
            offers=first.get("offers");need(type(offers) is list and len(offers)<=1)
            first_keys=[]
            for x in offers:
                need(type(x) is dict and x.get("id")==PET_ID and x.get("version")==PET_VERSION and x.get("manifestHash")==PINS["first-party-package.json"][1] and x.get("commit")==view["commit"])
                first_keys.append(module_key(PET_ID,PET_VERSION))
            need((first["status"]=="verified")==bool(first_keys))
        with self.guard,self._lock():
            d=self._load();old=_dump(d)
            for field,baseline,new,bound in (("catalog_known","catalog_baseline",keys,MAX_RETAINED),("first_known","first_baseline",first_keys,32)):
                if new is None:continue
                known=set(d[field]);combined=known|set(new);need(len(combined)<=bound)
                if d[baseline]:
                    for k in sorted(set(new)-known):
                        mid,ver=key_parts(k);self._append(d,"module",mid,ver)
                d[baseline]=True;d[field]=sorted(combined)
            if _dump(d)!=old:self._write(d)
    def check_release(self):
        # Save the attempt before the public network read; no restart/request storm.
        with self.guard,self._lock():
            d=self._load();t=now()
            if not self._due(d,t):return self.status()
            d.update(release_attempt=t,release_error="unavailable");self._write(d)
        ver=None;err=None
        try:
            ver=self.reader();need(ver is None or _matches(VER,ver))
        except NotificationError as exc:
            err=str(exc) if str(exc) in ERRORS else "invalid-metadata"
        except Exception:err="unavailable"
        with self.guard,self._lock():
            d=self._load()
            if d["release_attempt"]!=t:return self.status()
            d["release_error"]=err
            if err is None:
                d["release_success"]=max(d["release_success"],t)
                old=version(d["release_max"])
                if ver is not None and version(ver)>self.current and (old is None or version(ver)>old):
                    self._append(d,"release",None,ver);d["release_max"]=ver
            self._write(d)
        return self.status()
    def mark_read(self,ids,overflow=0):
        need(type(ids) is list and len(ids)<=MAX_ITEMS and all(type(x) is str and 0<len(x)<=100 for x in ids)
             and len(set(ids))==len(ids) and type(overflow) is int and 0<=overflow<=MAX_OVERFLOW)
        with self.guard,self._lock():
            d=self._load();keys=set(ids);need(keys<={x["id"] for x in d["items"]})
            for x in d["items"]:
                if x["id"] in keys:x["read"]=True
            d["overflow"]=max(0,d["overflow"]-overflow)
            self._write(d)
        return self.status()

def register_notifications(app,hub):
    store=getattr(hub,"hub_notifications",None)
    def error(detail,code=409):return JSONResponse({"detail":detail},status_code=code,headers={"Cache-Control":"no-store"})
    def local(request,owner):
        if _local_origin(request,hub,owner=owner) is None:return False
        keys=request.headers.getlist("x-hub-key")
        return len(keys)==1 and hub.check_key(keys[0])
    async def body(request):
        need(request.headers.get("content-type","").split(";",1)[0].strip().lower()=="application/json")
        raw=bytearray()
        async for chunk in request.stream():
            raw.extend(chunk);need(len(raw)<=16*1024)
        return _loads(bytes(raw),16*1024)
    @app.get("/api/hub/notifications")
    def status(request:Request):
        if not local(request,False):return error("Local owner required",403)
        if store is None:return error("Notifications unavailable",404)
        return JSONResponse(store.status(),headers={"Cache-Control":"no-store"})
    @app.post("/api/hub/notifications/release/check")
    async def release_check(request:Request):
        if not local(request,True):return error("Local owner required",403)
        if store is None:return error("Notifications unavailable",404)
        try:
            need(await body(request)=={})
            return JSONResponse(await run_in_threadpool(store.check_release),headers={"Cache-Control":"no-store"})
        except Exception:return error("Release metadata unavailable")
    @app.post("/api/hub/notifications/read")
    async def mark_read(request:Request):
        if not local(request,True):return error("Local owner required",403)
        if store is None:return error("Notifications unavailable",404)
        try:
            obj=await body(request);need(type(obj) is dict and set(obj)=={"ids","overflow"})
            return JSONResponse(await run_in_threadpool(store.mark_read,obj["ids"],obj["overflow"]),headers={"Cache-Control":"no-store"})
        except Exception:return error("Notifications unchanged")
