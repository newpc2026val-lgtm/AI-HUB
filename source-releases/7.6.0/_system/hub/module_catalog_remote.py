"""Owner-initiated GitHub module catalogue; declarative data only.

No implicit account access: a trusted native caller may supply a credential
provider explicitly. A refresh reads one pinned commit from the configured
repository; downloads are immutable local candidates, not installs.
"""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import ssl
import stat
import tempfile
import threading
import time
from dataclasses import dataclass

HOST="api.github.com"
REPO="/repos/newpc2026val-lgtm/AI-HUB"
REF=REPO+"/git/ref/heads/main"
MAX_INDEX=256*1024
MAX_MANIFEST=32*1024
MAX_RETAINED=384
PUBLIC_REFRESH_FRESH=900  # successful metadata refresh: 15 minutes
PUBLIC_RETRY_OFFLINE=300 # failed read: 5 minutes
PUBLIC_RETRY_LIMIT=3600 # conservative unauthenticated API retry window
MID=re.compile(r"local\.[a-z][a-z0-9-]{0,39}\Z")
VER=re.compile(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}\Z")
HASH=re.compile(r"[a-f0-9]{64}\Z")
COMMIT=re.compile(r"[a-f0-9]{40}\Z")
PROFILE=re.compile(r"(?:[\w-][\w.-]{0,63})?\Z")
ERRORS=frozenset(("invalid-request","stale-revision","catalog-busy","catalog-unavailable","github-connection-needed",
                 "authentication-required","not-authorized","repository-unavailable","rate-limited",
                 "redirect-refused","catalog-index-missing","catalog-integrity","manifest-integrity","immutable-version",
                 "unlisted-module","metadata-damaged","local-conflict","too-many-packages"))
class CatalogError(ValueError):pass
def require(condition,error="catalog-integrity"):
    if not condition:raise CatalogError(error)
def _matches(pat,s):return type(s) is str and pat.fullmatch(s) is not None
def _unique(items):
    d={}
    for k,v in items:
        require(k not in d);d[k]=v
    return d
def _loads(raw,bound):
    require(type(raw) is bytes and len(raw)<=bound)
    try:return json.loads(raw.decode("utf-8"),object_pairs_hook=_unique,parse_constant=lambda _:require(False))
    except (UnicodeError,ValueError,RecursionError) as e:raise CatalogError("catalog-integrity") from None
def _dump(o):return json.dumps(o,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False).encode("ascii")
def _guard(path):
    p=Path(path)
    require(p.is_absolute() and ".." not in p.parts and all(":" not in x for x in p.parts[1:]),"local-conflict")
    for v in (*reversed(p.parents),p):
        try:s=v.lstat()
        except FileNotFoundError:continue
        require(not stat.S_ISLNK(s.st_mode) and not getattr(s,"st_file_attributes",0)&1024 and
                (stat.S_ISDIR(s.st_mode) or (stat.S_ISREG(s.st_mode) and s.st_nlink==1)),"local-conflict")
    return p
def _bound_read(p,limit):
    with _guard(p).open("rb") as f:bb=f.read(limit+1)
    require(len(bb)<=limit,"catalog-integrity");return bb
def _profile_lock(path):
    """Nonblocking OS lock shared between independent Hub instances."""
    import msvcrt
    @contextlib.contextmanager
    def take():
        handle=None
        try:
            # File is owned by this catalogue; a reparse point or alternate path is refused.
            handle=os.open(str(_guard(path)),os.O_RDWR|os.O_CREAT|getattr(os,"O_BINARY",0),0o600)
            if os.fstat(handle).st_size==0:os.write(handle,b"\0")
            os.lseek(handle,0,os.SEEK_SET)
            try:msvcrt.locking(handle,msvcrt.LK_NBLCK,1)
            except OSError:raise CatalogError("catalog-busy") from None
            try:yield
            finally:
                os.lseek(handle,0,os.SEEK_SET);msvcrt.locking(handle,msvcrt.LK_UNLCK,1)
        finally:
            if handle is not None:os.close(handle)
    return take()
def _atomic(path,data):
    path=_guard(path)
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix=".registry-",delete=False) as f:
        temp=Path(f.name)
        try:f.write(data);f.flush();os.fsync(f.fileno())
        except BaseException:
            f.close();temp.unlink(missing_ok=True);raise
    try:os.replace(_guard(temp),_guard(path))
    finally:temp.unlink(missing_ok=True)


def _publish_candidate(src,dst):
    import time
    src=_guard(src);dst=_guard(dst)
    require(src.parent==dst.parent and src.name.startswith(".candidate-") and dst.name=="module.json","local-conflict")
    require(os.name=="nt","catalog-unavailable")
    pauses=(.03,.06,.12,.24,.48)
    for i in range(len(pauses)+1):
        require(_guard(src).is_file() and not _guard(dst).exists(),"local-conflict")
        try:os.rename(src,dst);return
        except OSError as err:
            if getattr(err,"winerror",None) not in (5,32,33) or i==len(pauses) or _guard(dst).exists():
                raise
            time.sleep(pauses[i])

def _credential(x):
    require(x is None or (type(x) is str and 8<=len(x)<=1024 and x.isascii() and re.fullmatch(r"[A-Za-z0-9_.-]+",x)),
            "authentication-required")
    return x
def _remote(path,*,credential=None,limit=MAX_INDEX,accept="raw"):
    # Exactly these origin-relative requests. No redirect, proxy discovery, arbitrary path or cookies.
    first_party=bool(re.fullmatch(
        re.escape(REPO)+r"/contents/catalog/first-party/(?:index\.json|hub\.pet/1\.0\.0/(?:first-party-package\.json|orbit\.js|orbit\.css))\?ref=[a-f0-9]{40}",path))
    # First-party executable bytes are never fetched with a native token.
    require(not first_party or credential is None,"invalid-request")
    allowed=(first_party or path==REF or re.fullmatch(
        re.escape(REPO)+r"/contents/catalog/(?:index\.json|local\.[a-z][a-z0-9-]{0,39}/[0-9.]{5,23}/module\.json)\?ref=[a-f0-9]{40}",path))
    require(bool(allowed) and type(limit) is int and 0<limit<=MAX_INDEX and accept in ("raw","json"))
    token=_credential(credential); headers={"User-Agent":"AI-Sync-Hub-Rebuilt/modules",
        "Accept": "application/vnd.github.raw+json" if accept=="raw" else "application/vnd.github+json",
        "X-GitHub-Api-Version":"2022-11-28","Accept-Encoding":"identity"}
    if token is not None:headers["Authorization"]="Bearer "+token
    conn=None
    try:
        conn=http.client.HTTPSConnection(HOST,timeout=12,context=ssl.create_default_context())
        conn.request("GET",path,headers=headers);res=conn.getresponse()
        if res.status!=200:
            if 300<=res.status<400:raise CatalogError("redirect-refused")
            if res.status==429 or (res.status==403 and (res.getheader("X-RateLimit-Remaining")=="0"
                                                        or res.getheader("Retry-After") is not None)):
                raise CatalogError("rate-limited")
            raise CatalogError({401:"authentication-required",403:"not-authorized",404:"repository-unavailable"}.get(res.status,"catalog-unavailable"))
        require(res.getheader("Content-Encoding","identity").lower()=="identity")
        n=res.getheader("Content-Length")
        require(n is None or (n.isascii() and n.isdecimal() and len(n)<10 and int(n)<=limit))
        raw=res.read(limit+1);require(len(raw)<=limit and (n is None or int(n)==len(raw)))
        return raw
    except CatalogError:raise
    except Exception:raise CatalogError("catalog-unavailable") from None
    finally:
        if conn is not None:conn.close()
        headers.pop("Authorization",None)

@dataclass(frozen=True)
class Entry:
    id:str
    version:str
    path:str
    sha256:str
    size:int
    def __post_init__(self):
        require(_matches(MID,self.id) and _matches(VER,self.version) and _matches(HASH,self.sha256) and
                type(self.size) is int and 0<self.size<=MAX_MANIFEST)
        require(self.path==f"catalog/{self.id}/{self.version}/module.json")
    def record(self):return {"id":self.id,"version":self.version,"path":self.path,"sha256":self.sha256,"size":self.size}
def _entries(rows,limit=MAX_RETAINED):
    require(type(rows) is list and len(rows)<=limit)
    entries=[]
    for row in rows:
        require(type(row) is dict and set(row)=={"id","version","path","sha256","size"})
        entries.append(Entry(**row))
    keys={(o.id,o.version) for o in entries}
    require(len(keys)==len(entries))
    return entries

def _fresh():
    return {"schema":1,"revision":0,"commit":None,"entries":[],"retained":[],"known":[]}
class ModuleCatalog:
    def __init__(self,root,profile="",*,state_dir=None,credential_provider=None,connection_ready=None,credential_epoch=None,credential_rejected=None,transport=None,private=True,validator=None,private_root=None,catalog_root=None):
        require(type(profile) is str and PROFILE.fullmatch(profile) and not profile.endswith("."),"metadata-damaged")
        self.root=_guard(Path(root).absolute())
        if private_root is None and catalog_root is None:
            self.packages=_guard(self.root/"Modules/catalog")
            self.state_dir=_guard(Path(state_dir).absolute()) if state_dir is not None else self.packages
            require(self.state_dir==self.root or self.state_dir.is_relative_to(self.root),"local-conflict")
        else:
            require(private_root is not None and catalog_root is not None and state_dir is not None,"local-conflict")
            private_data=_guard(Path(private_root).absolute())
            self.packages=_guard(Path(catalog_root).absolute())
            self.state_dir=_guard(Path(state_dir).absolute())
            require(private_data.is_dir() and not (private_data.is_relative_to(self.root) or
                    self.root.is_relative_to(private_data)) and all(
                    p!=private_data and p.is_relative_to(private_data) and
                    (not p.exists() or p.is_dir()) for p in (self.packages,self.state_dir)) and
                    not (self.packages.is_relative_to(self.state_dir) or
                         self.state_dir.is_relative_to(self.packages)),"local-conflict")
        self.meta=_guard(self.state_dir/(".catalog"+("."+profile if profile else "")+".json"))
        self.lock=_guard(self.packages/".catalog.lock")
        self.private=private is not False
        # A public catalog never retains nor invokes any credential callback.
        self.credential_provider=credential_provider if self.private else None
        self.connection_ready=connection_ready if self.private else None
        self.credential_epoch=credential_epoch if self.private else None
        self.credential_rejected=credential_rejected if self.private else None
        self.refresh_meta=_guard(self.state_dir/(self.meta.stem+".refresh.json"))
        self._auto_attempted=False
        self.transport=transport or _remote
        self.validator=validator
        self._thread=threading.Lock()
    def _validate(self,raw,e):
        require(type(raw) is bytes and len(raw)==e.size and hmac.compare_digest(hashlib.sha256(raw).hexdigest(),e.sha256),"manifest-integrity")
        try:
            validate=self.validator
            if validate is None:
                from hub_modules import validate_local_manifest
                validate=validate_local_manifest
            normalized=validate(raw,expected_id=e.id)
            require(type(normalized) is dict and normalized.get("id")==e.id and normalized.get("version")==e.version,"manifest-integrity")
        except Exception:raise CatalogError("manifest-integrity") from None
        return raw
    def _load(self):
        if not _guard(self.meta).exists():return _fresh()
        try:
            raw=_loads(_bound_read(self.meta,MAX_INDEX*4),MAX_INDEX*4)
            require(type(raw) is dict and set(raw)==set(_fresh()) and type(raw["schema"]) is int and raw["schema"]==1 and
                    type(raw["revision"]) is int and raw["revision"]>=0 and
                    (raw["commit"] is None or _matches(COMMIT,raw["commit"])))
            known={(e.id,e.version):e for e in _entries(raw["known"])}
            require(all(known.get((e.id,e.version))==e for e in _entries(raw["entries"])))
            require(raw["commit"] is not None or not raw["entries"])
            require(type(raw["retained"]) is list and len(raw["retained"])<=MAX_RETAINED)
            seen=set()
            for row in raw["retained"]:
                require(type(row) is dict and set(row)=={"entry","commit"} and _matches(COMMIT,row["commit"]))
                ent=_entries([row["entry"]])[0];key=(ent.id,ent.version)
                require(key not in seen and known.get(key)==ent);seen.add(key)
            return raw
        except Exception:raise CatalogError("metadata-damaged") from None
    def _destination(self,e):
        return _guard(self.packages/e.id/e.version/"module.json")
    def _candidate(self,s,mid,ver):
        for row in s["retained"]:
            e=_entries([row["entry"]])[0]
            if (mid,ver)==(e.id,e.version):return e,row["commit"]
        raise CatalogError("unlisted-module")
    def manifest(self,mid,ver):
        require(_matches(MID,mid) and _matches(VER,ver),"invalid-request")
        e,_=self._candidate(self._load(),mid,ver)
        try:return self._validate(_bound_read(self._destination(e),MAX_MANIFEST),e)
        except Exception:raise CatalogError("manifest-integrity") from None
    def rows(self):
        """Pure list of verified cached packages, for trusted registry only."""
        try:s=self._load()
        except CatalogError:return []
        return self._rows(s)
    def _rows(self,s):
        out=[]
        for row in s["retained"]:
            try:
                e=_entries([row["entry"]])[0]
                p=self._destination(e)
                self._validate(_bound_read(p,MAX_MANIFEST),e)
                out.append({"id":e.id,"version":e.version,"sha256":e.sha256,"commit":row["commit"],"path":str(p)})
            except Exception:continue
        return out
    def _ready(self):
        ready=callable(self.credential_provider)
        if ready and callable(self.connection_ready):
            try:ready=self.connection_ready() is True
            except Exception:ready=False
        return ready
    def _public_stamp(self):
        if not _guard(self.refresh_meta).exists():return {"schema":1,"attempt":0,"success":0,"error":None}
        try:
            d=_loads(_bound_read(self.refresh_meta,1024),1024)
            require(type(d) is dict and set(d)=={"schema","attempt","success","error"} and
                    type(d["schema"]) is int and d["schema"]==1 and
                    type(d["attempt"]) is int and type(d["success"]) is int and
                    0<=d["success"]<=d["attempt"]<=2**53 and
                    (d["error"] is None or d["error"] in ERRORS))
            return d
        except Exception:return None
    def _public_due(self,d,now=None):
        if d is None or self._auto_attempted:return False
        now=int(time.time()) if now is None else now
        delay=PUBLIC_RETRY_LIMIT if d["error"]=="rate-limited" else PUBLIC_RETRY_OFFLINE if d["error"] else PUBLIC_REFRESH_FRESH
        return d["attempt"]==0 or now>=d["attempt"]+delay
    def _public_status(self,view):
        d=self._public_stamp()
        view["autoEligible"]=self._public_due(d) and view["ok"] is True
        view["checkedAt"]=d["success"] if d else 0
        view["lastAttempt"]=d["attempt"] if d else 0
        if d is None:
            view.update(ok=False,error="metadata-damaged",autoEligible=False)
        elif d["error"]:
            view.update(ok=False,error=d["error"])
        return view
    def _public_refresh(self,s,auto):
        # Caller holds both process lock and guarded Windows profile lock.
        d=self._public_stamp();now=int(time.time())
        if auto and not self._public_due(d,now):return self.status()
        if d is not None and d["error"]=="rate-limited" and now<d["attempt"]+PUBLIC_RETRY_LIMIT:
            return self._error("rate-limited")
        if auto:self._auto_attempted=True
        success=min(now,d["success"]) if d else 0
        stamp={"schema":1,"attempt":now,"success":success,"error":"catalog-unavailable"}
        # Reserve the attempt before performing the HTTPS read. A crash cannot
        # cause an automatic request storm across app restarts.
        _atomic(self.refresh_meta,_dump(stamp))
        try:
            changed=self._refresh(s)
            if changed:
                s["revision"]+=1;_atomic(self.meta,_dump(s))
            stamp.update(success=now,error=None)
            _atomic(self.refresh_meta,_dump(stamp))
            return self.status()
        except CatalogError as exc:
            stamp["error"]=str(exc) if str(exc) in ERRORS else "catalog-unavailable"
            _atomic(self.refresh_meta,_dump(stamp))
            raise
    def status(self):
        label=("native" if self._ready() else "disconnected") if self.private else "public"
        try:
            s=self._load()
            kept={(r["id"],r["version"],r["sha256"]) for r in self._rows(s)}
            view={"ok":True,"error":None,"connection":label,"private":self.private,"revision":s["revision"],
                    "commit":s["commit"],"entries":[{"id":x["id"],"version":x["version"],"sha256":x["sha256"],
                    "size":x["size"],"cached":(x["id"],x["version"],x["sha256"]) in kept} for x in s["entries"]],
                    "retained":len(kept)}
            return view if self.private else self._public_status(view)
        except Exception:
            return {"ok":False,"error":"metadata-damaged","connection":label,"private":self.private,
                    "revision":0,"commit":None,"entries":[],"retained":0}
    def _error(self,reason):return {**self.status(),"ok":False,"error":reason if reason in ERRORS else "catalog-unavailable"}
    def _auth(self):
        # Called only following an explicit native-owner operation, not even on status/rows.
        if not self.private:return None,None
        require(callable(self.credential_provider),"github-connection-needed")
        if callable(self.connection_ready):require(self.connection_ready() is True,"github-connection-needed")
        epoch=self.credential_epoch() if callable(self.credential_epoch) else None
        try:token=_credential(self.credential_provider())
        except Exception:raise CatalogError("authentication-required") from None
        require(token is not None,"github-connection-needed")
        if epoch is not None:require(self.credential_epoch()==epoch,"github-connection-needed")
        return token,epoch
    def _current(self,token,epoch):
        if epoch is not None:require(self.credential_epoch()==epoch,"github-connection-needed")
        if token is not None and callable(self.connection_ready):
            require(self.connection_ready() is True,"github-connection-needed")
            current=_credential(self.credential_provider())
            require(current is not None and hmac.compare_digest(current,token),"github-connection-needed")
    def _fetch(self,path,lease,limit,accept="raw"):
        token,epoch=lease
        self._current(token,epoch)
        try:raw=self.transport(path,credential=token,limit=limit,accept=accept)
        except CatalogError as exc:
            # Only a definitive HTTP 401 invalidates this exact native credential.
            # A repository/permission/rate-limit or connectivity failure must not log the owner out.
            if str(exc)=="authentication-required" and token is not None and callable(self.credential_rejected):
                self.credential_rejected(token,epoch)
            raise
        except Exception:raise CatalogError("catalog-unavailable") from None
        self._current(token,epoch)  # User may disconnect while waiting for the final response.
        require(type(raw) is bytes and len(raw)<=limit)
        return raw
    def _refresh(self,s):
        lease=self._auth()
        ref=_loads(self._fetch(REF,lease,MAX_INDEX,"json"),MAX_INDEX)
        require(type(ref) is dict and ref.get("ref")=="refs/heads/main" and type(ref.get("object")) is dict and
                ref["object"].get("type")=="commit" and _matches(COMMIT,ref["object"].get("sha")))
        commit=ref["object"]["sha"]
        if commit==s["commit"]:return False
        try:index=_loads(self._fetch(REPO+"/contents/catalog/index.json?ref="+commit,lease,MAX_INDEX),MAX_INDEX)
        except CatalogError as exc:
            if not self.private and str(exc)=="repository-unavailable":raise CatalogError("catalog-index-missing") from None
            raise
        require(type(index) is dict and set(index)=={"schema","modules"} and type(index["schema"]) is int and index["schema"]==1)
        entries=_entries(index["modules"])
        # Existing versions are never rewritten even when removed upstream.
        trust={}
        # A withdrawn but un-downloaded previous pin must remain immutable too.
        for x in s["retained"]:
            p=_entries([x["entry"]])[0];trust[(p.id,p.version)]=p
        for p in _entries(s["known"]):
            old=trust.get((p.id,p.version));require(old is None or p==old,"immutable-version");trust[(p.id,p.version)]=p
        for p in entries:
            old=trust.get((p.id,p.version));require(old is None or p==old,"immutable-version");trust[(p.id,p.version)]=p
        require(len(trust)<=MAX_RETAINED,"too-many-packages")
        s.update(commit=commit,entries=[p.record() for p in entries],known=[p.record() for p in trust.values()]);return True
    def _download(self,s,mid,ver):
        p=next((p for p in _entries(s["entries"]) if (p.id,p.version)==(mid,ver)),None)
        require(p is not None,"unlisted-module")
        known=next((row for row in s["retained"] if row["entry"]["id"]==mid and row["entry"]["version"]==ver),None)
        if known is not None:
            require(known["entry"]==p.record(),"immutable-version")
            # Existing files must always verify; never replace corruption or a conflicting path.
            # If the file was removed, explicit Download may restore its exact immutable bytes.
            try:
                self._validate(_bound_read(self._destination(p),MAX_MANIFEST),p)
                return False
            except FileNotFoundError:pass
            except (OSError,CatalogError):raise CatalogError("manifest-integrity") from None
        else:
            require(len(s["retained"])<MAX_RETAINED,"too-many-packages")
        lease=self._auth()
        raw=self._validate(self._fetch(REPO+"/contents/"+p.path+"?ref="+s["commit"],lease,p.size),p)
        dst=self._destination(p)
        if dst.exists():
            require(_bound_read(dst,MAX_MANIFEST)==raw,"local-conflict")
        else:
            dst.parent.mkdir(exist_ok=True,parents=True)
            # A rejected partial write has no authority: metadata is committed separately.
            # Windows os.rename must never replace a concurrently created package.
            tmp=None
            try:
                with tempfile.NamedTemporaryFile(dir=dst.parent,prefix=".candidate-",delete=False) as f:
                    tmp=Path(f.name);f.write(raw);f.flush();os.fsync(f.fileno())
                _publish_candidate(tmp,dst)
            finally:
                if tmp is not None:tmp.unlink(missing_ok=True)
            self._validate(_bound_read(dst,MAX_MANIFEST),p)
        if known is None:s["retained"].append({"entry":p.record(),"commit":s["commit"]})
        else:known["commit"]=s["commit"]
        return True
    def action(self,req):
        if type(req) is not dict:return self._error("invalid-request")
        op=req.get("op");rev=req.get("revision")
        expected={"op","revision"} if op in ("refresh","auto-refresh") else {"op","revision","id","version"} if op=="download" else None
        if expected is None or set(req)!=expected or type(rev) is not int or rev<0:return self._error("invalid-request")
        if op=="auto-refresh" and self.private:return self._error("invalid-request")
        if op=="download" and not (_matches(MID,req["id"]) and _matches(VER,req["version"])):return self._error("invalid-request")
        if not self._thread.acquire(blocking=False):return self._error("catalog-busy")
        try:
            s=self._load();require(rev==s["revision"],"stale-revision")
            # Disconnected requests never initialize a network session or retrieve credentials.
            if self.private and not self._ready():
                if op=="refresh":return self._error("github-connection-needed")
                if not any(x["entry"]["id"]==req["id"] and x["entry"]["version"]==req["version"] for x in s["retained"]):
                    return self._error("github-connection-needed")
            self.packages.mkdir(parents=True,exist_ok=True);self.state_dir.mkdir(exist_ok=True,parents=True)
            with _profile_lock(self.lock):
                s=self._load();require(rev==s["revision"],"stale-revision")
                if not self.private and op in ("refresh","auto-refresh"):
                    return self._public_refresh(s,op=="auto-refresh")
                changed=self._refresh(s) if op=="refresh" else self._download(s,req["id"],req["version"])
                if changed:
                    s["revision"]+=1;_atomic(self.meta,_dump(s))
                return self.status()
        except CatalogError as e:return self._error(str(e))
        except Exception:return self._error("catalog-unavailable")
        finally:self._thread.release()
