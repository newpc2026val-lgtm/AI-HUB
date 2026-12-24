"""Versioned offline cache for native Hub catalog actions. No network on import, status, read or install.
A resolver supplies a commit-pinned RemoteCatalog snapshot. Installed module state belongs to Registry.
The cache stores only public-format manifests/packages and commit identifiers, never account material.
"""
from __future__ import annotations
from pathlib import Path
import dataclasses
import hashlib
import json
import os
from . import registry
from . import catalog_remote as remote
from .engine_updates import gate, Busy

MAX_RECORD=600*1024
MAX_OBJECTS=2048

class CacheError(Exception):
    """Short safe message for a native UI."""

def check(ok,reason):
    if not ok:
        raise CacheError(reason)

def canonical(obj):
    return json.dumps(obj,ensure_ascii=True,allow_nan=False,separators=(",",":"),sort_keys=True).encode("ascii")

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def old_state():
    return {"format":1,"revision":0,"active":None,"previous":None,"inventory":None}

def merge_rows(builtins, cached):
    """Pure merge. An immutable built-in can never be silently replaced by another package."""
    rows={mid:dict(versions) for mid,versions in builtins.items()}
    for mid,versions in cached.items():
        target=rows.setdefault(mid,{})
        for version,raw in versions.items():
            check(version not in target or target[version]==raw,"module-conflict")
            target[version]=raw
    return rows

class ModuleCache:
    def __init__(self,root):
        self.root=registry.guard(Path(root))
        check(self.root!=registry.ROOT,"unsafe-cache-root")

    def _path(self,*parts):
        return registry.guard(self.root.joinpath(*parts))

    def _mkdir(self):
        for name in ("","objects","records"):
            self._path(name).mkdir(exist_ok=True,parents=True)

    def _read(self):
        p=self._path("active.json")
        if not p.exists(): return old_state()
        try:
            obj=registry.read_json(registry.bounded(p,1024))
            check(type(obj) is dict and set(obj)==set(old_state()) and obj["format"]==1 and
                  type(obj["revision"]) is int and obj["revision"]>=1,"cache-pointer")
            for key in ("active","previous","inventory"):
                value=obj[key]
                check((key=="previous" and value is None) or remote._matches(value,remote.HASH),"cache-pointer")
            return obj
        except (ValueError,OSError,RecursionError):
            raise CacheError("cache-pointer") from None

    def _blob(self,where,hash_,limit):
        check(remote._matches(hash_,remote.HASH),"object-hash")
        p=self._path(where,hash_+(".zip" if where=="objects" else ".json"))
        try:
            value=registry.bounded(p,limit)
        except (OSError,ValueError):
            raise CacheError("cached-file-unavailable") from None
        check(digest(value)==hash_,"cached-file-integrity")
        return value

    def _put(self,where,raw,limit):
        check(isinstance(raw,bytes) and 0<len(raw)<=limit,"cache-size")
        sha=digest(raw); p=self._path(where,sha+(".zip" if where=="objects" else ".json"))
        if p.exists():
            check(self._blob(where,sha,limit)==raw, "immutable-cache-conflict")
        else:
            registry.atomic(p,raw)
        return sha

    def _snapshot(self,state):
        if state["active"] is None:
            return None
        try:
            rec=registry.read_json(self._blob("records",state["active"],MAX_RECORD))
            check(type(rec) is dict and set(rec)=={"kind","commit","entries"} and
                  rec["kind"]=="catalog" and type(rec["entries"]) is list and len(rec["entries"])<=remote.INDEX_ROWS,"catalog-record")
            return remote.CatalogSnapshot(rec["commit"],tuple(remote.Entry(**r) for r in rec["entries"]))
        except (TypeError,ValueError,remote.CatalogError,RecursionError):
            raise CacheError("catalog-record") from None

    def _inventory(self,state):
        if state["inventory"] is None: return {}
        rows={}
        try:
            rec=registry.read_json(self._blob("records",state["inventory"],MAX_RECORD))
            check(type(rec) is dict and set(rec)=={"kind","entries"} and rec["kind"]=="retained" and
                  type(rec["entries"]) is list and len(rec["entries"])<=MAX_OBJECTS,"cache-inventory")
            for entry in rec["entries"]:
                check(type(entry) is dict and set(entry)=={"pin","commit"} and remote._matches(entry["commit"],remote.COMMIT),
                      "cache-inventory")
                pin=remote.Entry(**entry["pin"]); key=pin.id,pin.version
                check(key not in rows,"duplicate-cache-entry")
                rows[key]=(pin,entry["commit"])
            return rows
        except (TypeError,ValueError,remote.CatalogError,RecursionError):
            raise CacheError("cache-inventory") from None

    def snapshot(self):
        """Last selected metadata, usable offline without requesting a credential."""
        return self._snapshot(self._read())

    def status(self):
        state=self._read(); snap=self._snapshot(state); inventory=self._inventory(state)
        return {"revision":state["revision"],"commit":snap.commit if snap else None,
                "cached":len(inventory),"canRollbackCatalog":state["previous"] is not None}

    def catalog_view(self):
        """One immutable pointer read for UI; never network or credentials. Quarantine bad individual blobs."""
        s=self._read(); snap=self._snapshot(s); inventory=self._inventory(s)
        verified=set(); issues=[]
        for key,(pin,_) in inventory.items():
            try: self._manifest(pin)
            except CacheError:
                issues.append("cached-package-unavailable")
            else: verified.add(key)
        return {"revision":s["revision"],"commit":snap.commit if snap else None,
                "entries":[{"id":p.id,"version":p.version,"cached":(p.id,p.version) in verified}
                           for p in (snap.entries if snap else ())],
                "retained":len(verified),"canRollbackCatalog":s["previous"] is not None,
                "issues":sorted(set(issues))}


    def _manifest(self,pin):
        archive=self._blob("objects",pin.sha256,remote.PACKAGE_MAX)
        check(len(archive)==pin.size,"cache-package-size")
        try:
            raw=registry.unpack(archive,pin.sha256)
            m=registry.manifest(raw)
            check(m["id"]==pin.id and m["version"]==pin.version,"cache-package-identity")
        except (ValueError,OSError,KeyError,TypeError,RuntimeError):
            raise CacheError("cache-package-schema") from None
        return raw

    def get(self,mid,version):
        rows=self._inventory(self._read())
        check((mid,version) in rows, "package-not-cached")
        return self._manifest(rows[mid,version][0])

    def rows(self, *, on_issue=None):
        """Strict by default. A registry provider may quarantine a corrupt individual package and retain healthy ones."""
        inventory=self._inventory(self._read())
        out={}
        for (mid,ver),(pin,_) in inventory.items():
            try:
                raw=self._manifest(pin)
            except CacheError:
                if on_issue is None: raise
                on_issue("cached-package-unavailable")
                continue
            out.setdefault(mid,{})[ver]=raw
        return out

    def registry_source(self,local_catalog,*,on_issue=None):
        """Supply this callable to Registry(root,catalog_provider=...). Never contacts the remote."""
        def read():
            local=local_catalog()
            try:
                additional=self.rows(on_issue=on_issue or (lambda _code: None))
            except (CacheError,ValueError,OSError):
                if on_issue: on_issue("cache-unavailable")
                return local
            out={mid:dict(versions) for mid,versions in local.items()}
            for mid,versions in additional.items():
                dest=out.setdefault(mid,{})
                for v,raw in versions.items():
                    if v in dest and dest[v]!=raw:
                        if on_issue: on_issue("module-conflict")
                        continue
                    dest[v]=raw
            return out
        return read

    def _commit(self, old, snap, retained, *, previous=None):
        rec={"kind":"catalog","commit":snap.commit,"entries":[dataclasses.asdict(p) for p in snap.entries]}
        active=self._put("records",canonical(rec),MAX_RECORD)
        rows=[{"pin":dataclasses.asdict(pin),"commit":commit} for _,(pin,commit) in sorted(retained.items())]
        check(len(rows)<=MAX_OBJECTS,"cache-inventory-full")
        inv=self._put("records",canonical({"kind":"retained","entries":rows}),MAX_RECORD)
        if active==old["active"] and inv==old["inventory"]:
            return self.status()
        if previous is None:
            previous=old["active"] if active!=old["active"] else old["previous"]
        ptr={"format":1,"revision":old["revision"]+1,"active":active,"previous":previous,"inventory":inv}
        registry.atomic(self._path("active.json"),canonical(ptr))
        return self.status()

    def _check_snapshot(self,snap,old,retained):
        check(isinstance(snap,remote.CatalogSnapshot),"invalid-snapshot")
        prev=self._snapshot(old)
        if prev:
            if prev.commit==snap.commit:
                check(prev==snap,"commit-rewritten")
            else:
                try: snap.changes_from(prev)
                except remote.CatalogError: raise CacheError("released-package-changed") from None
        for pin in snap.entries:
            key=pin.id,pin.version
            check(key not in retained or retained[key][0]==pin,"retained-package-changed")

    def remember(self,snapshot, *, revision):
        """Cache a verified index for offline browsing; does not fetch any packages."""
        self._mkdir()
        try:
            with gate(self._path(".module-cache.lock")):
                old=self._read(); check(type(revision) is int and old["revision"]==revision,"stale-cache-revision")
                retained=self._inventory(old); self._check_snapshot(snapshot,old,retained)
                return self._commit(old,snapshot,retained)
        except Busy:
            raise CacheError("cache-busy") from None

    def stage(self,client,snapshot,mid,version,*,revision,credential=None):
        """Explicitly prepare ONE immutable package. A previously retained package is read offline.
        Caller performs any Registry install, enable or update as a *separate* operation.
        Never holds the commit lock while waiting for GitHub.
        """
        check(isinstance(snapshot,remote.CatalogSnapshot),"invalid-snapshot")
        pin=snapshot.get(mid,version); key=mid,version
        old=self._read(); check(type(revision) is int and old["revision"]==revision,"stale-cache-revision")
        retained=self._inventory(old); self._check_snapshot(snapshot,old,retained)
        if key in retained:
            raw=self._manifest(retained[key][0])
        else:
            raw=client.fetch(snapshot,mid,version,credential=credential)
        archive=registry.pack(raw)
        check(len(archive)==pin.size and digest(archive)==pin.sha256,"package-integrity")
        m=registry.manifest(raw); check(m["id"]==mid and m["version"]==version,"package-identity")
        self._mkdir()
        try:
            with gate(self._path(".module-cache.lock")):
                old=self._read(); check(old["revision"]==revision,"stale-cache-revision")
                retained=self._inventory(old); self._check_snapshot(snapshot,old,retained)
                self._put("objects",archive,remote.PACKAGE_MAX)
                retained.setdefault(key,(pin,snapshot.commit))
                return self._commit(old,snapshot,retained)
        except Busy:
            raise CacheError("cache-busy") from None

    def rollback_catalog(self,*,revision):
        """Restore the previous index. Retain every verified package and every installed data file."""
        self._mkdir()
        try:
            with gate(self._path(".module-cache.lock")):
                s=self._read()
                check(type(revision) is int and s["revision"]==revision,"stale-cache-revision")
                check(s["previous"] is not None,"no-previous-catalog")
                t=dict(s,revision=revision+1,active=s["previous"],previous=s["active"])
                self._snapshot(t); self._inventory(t)
                registry.atomic(self._path("active.json"),canonical(t))
                return self.status()
        except Busy:
            raise CacheError("cache-busy") from None
