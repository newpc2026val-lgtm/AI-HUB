"""Only the existing host-pinned Orbit release may be acquired from GitHub.
The remote index is an offer for compiled pins, not a source of executable trust.
The native registry still owns explicit install/enable/disable/uninstall.
"""
from __future__ import annotations
from pathlib import Path
import hashlib
import os
import secrets
import threading
import time
from module_catalog_remote import (CatalogError, COMMIT, REPO, _matches, _loads, _dump, _guard,
                                  _atomic, _bound_read, _profile_lock, _remote, require)
from pet_package import PET_ID, VERSION, PINS, PET_RECORD, _read_bundle, _status, _erase_owned, _target
PREFIX="catalog/first-party/"
MAX_META=8192
FRESH=900
RETRY=300
RATE_RETRY=3600
STATES={"verified","absent","unavailable","damaged","rate-limited"}
MANIFEST_HASH=PINS["first-party-package.json"][1]
TOTAL=sum(n for n,_ in PINS.values())
EXPECTED_INDEX={"schema":1,"packages":[{"id":PET_ID,"version":VERSION,"manifestHash":MANIFEST_HASH,
    "files":[{"name":name,"size":size,"sha256":digest} for name,(size,digest) in sorted(PINS.items())]}]}
EMPTY_INDEX={"schema":1,"packages":[]}

def _index(raw):
    data=_loads(raw,MAX_META)
    require(data==EXPECTED_INDEX or data==EMPTY_INDEX,"catalog-integrity")
    # Python bool is an int subclass: strict types in all numeric fields.
    require(type(data["schema"]) is int)
    if data==EXPECTED_INDEX:
        require(all(type(x["size"]) is int for x in data["packages"][0]["files"]))
    return data==EXPECTED_INDEX

class PetRemoteCatalog:
    def __init__(self,root,*,private_root,transport=None):
        private=_guard(Path(private_root).absolute())
        self.root=_guard(Path(root).absolute())
        require(private.is_dir() and self.root!=private and self.root.is_relative_to(private),
                "local-conflict")
        self.meta=_guard(self.root/"offer.json");self.lock=_guard(self.root/".pet-catalog.lock")
        self.package_root=_guard(self.root/"packages");self.dest=_target(self.package_root)
        self.transport=transport or _remote
        self._thread=threading.Lock()
    def _read(self):
        try:
            if not _guard(self.meta).exists():return None
            d=_loads(_bound_read(self.meta,MAX_META),MAX_META)
            require(type(d) is dict and set(d)=={"schema","commit","checked","status","index"} and
                    type(d["schema"]) is int and d["schema"]==1 and _matches(COMMIT,d["commit"]) and
                    type(d["checked"]) is int and 0<=d["checked"]<=2**53 and d["status"] in STATES and
                    (_index(_dump(d["index"])) if d["status"]=="verified" else d["index"] is None))
            return d
        except (OSError,ValueError,TypeError):return {"status":"damaged"}
    def _due(self,d,commit):
        if d is None:return True
        if d.get("commit")!=commit:return True
        delay=RATE_RETRY if d["status"]=="rate-limited" else FRESH if d["status"] in ("verified","absent") else RETRY
        return int(time.time())>=d["checked"]+delay
    def status(self,commit,*,allow_offer=True):
        if not _matches(COMMIT,commit) or not allow_offer:
            return {"status":"unavailable","autoEligible":False,"offers":[]}
        d=self._read()
        if d is None or d.get("commit")!=commit:
            return {"status":"unchecked" if d is None or d.get("status")!="damaged" else "damaged",
                    "autoEligible":True,"offers":[]}
        state=d["status"];offers=[]
        if state=="verified":
            offers=[{"id":PET_ID,"version":VERSION,"commit":commit,"manifestHash":MANIFEST_HASH,"size":TOTAL,
                "title":PET_RECORD["manifest"]["title"],"description":PET_RECORD["manifest"]["description"],
                "downloaded":_status(self.dest)=="valid"}]
        return {"status":state,"autoEligible":self._due(d,commit),"offers":offers}
    def refresh(self,commit,*,force=False):
        """One bounded metadata-only read from a commit already verified by the declarative catalog."""
        if not _matches(COMMIT,commit):return self.status(commit)
        if not self._thread.acquire(blocking=False):return self.status(commit)
        try:
            # Refuse unsafe local path before issuing any network request.
            _guard(self.root);self.root.mkdir(exist_ok=True,parents=True);_guard(self.meta)
            with _profile_lock(self.lock):
                d=self._read()
                if not self._due(d,commit) and (not force or d.get("status")=="rate-limited"):
                    return self.status(commit)
                now=int(time.time())
                stamp={"schema":1,"commit":commit,"checked":now,"status":"unavailable","index":None}
                # Atomic attempt reservation prevents automatic restart storms.
                _atomic(self.meta,_dump(stamp))
                try:
                    raw=self.transport(REPO+"/contents/"+PREFIX+"index.json?ref="+commit,
                                       credential=None,limit=MAX_META,accept="raw")
                    present=_index(raw);stamp.update(status="verified" if present else "absent",
                                                     index=EXPECTED_INDEX if present else None)
                except CatalogError as exc:
                    stamp["status"]={"repository-unavailable":"absent","rate-limited":"rate-limited",
                        "catalog-integrity":"damaged","redirect-refused":"damaged"}.get(str(exc),"unavailable")
                except Exception:stamp["status"]="unavailable"
                _atomic(self.meta,_dump(stamp))
                return self.status(commit)
        except (OSError,ValueError,TypeError):
            return {"status":"damaged","autoEligible":False,"offers":[]}
        finally:self._thread.release()
    def download(self,body,commit):
        """Explicit owner-selected offer; no URLs, arbitrary package IDs, or filesystem paths."""
        require(type(body) is dict and set(body)=={"confirm","id","version","commit","manifestHash"} and
                body["confirm"] is True and body["id"]==PET_ID and body["version"]==VERSION and
                _matches(COMMIT,commit) and body["commit"]==commit and body["manifestHash"]==MANIFEST_HASH,
                "invalid-request")
        require(self._thread.acquire(blocking=False),"catalog-busy")
        try:
            _guard(self.root);require(self.root.is_dir(),"unlisted-module")
            with _profile_lock(self.lock):
                status=self.status(commit)
                require(status["status"]=="verified" and len(status["offers"])==1,"unlisted-module")
                state=_status(self.dest)
                if state=="valid":return self.package_root
                require(state=="absent","manifest-integrity")
                raw={}
                for name,(size,digest) in PINS.items():
                    data=self.transport(REPO+"/contents/"+PREFIX+PET_ID+"/"+VERSION+"/"+name+"?ref="+commit,
                                        credential=None,limit=size,accept="raw")
                    require(type(data) is bytes and len(data)==size and hashlib.sha256(data).hexdigest()==digest,
                            "manifest-integrity")
                    raw[name]=data
                parent=_guard(self.dest.parent);parent.mkdir(parents=True,exist_ok=True);_guard(parent)
                stage=parent/(".pet-stage-"+secrets.token_hex(12));stage.mkdir()
                try:
                    for name,data in raw.items():
                        with (stage/name).open("xb") as stream:
                            stream.write(data);stream.flush();os.fsync(stream.fileno())
                    _read_bundle(stage)
                    require(not os.path.lexists(_guard(self.dest)),"local-conflict")
                    os.rename(stage,self.dest)
                finally:
                    if os.path.lexists(stage):_erase_owned(stage,partial=True)
                _read_bundle(self.dest)
                return self.package_root
        except CatalogError:raise
        except Exception:raise CatalogError("manifest-integrity") from None
        finally:self._thread.release()
