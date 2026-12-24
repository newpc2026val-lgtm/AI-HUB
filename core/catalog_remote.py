"""Explicit, read-only module catalog transport. No contact on import/startup and no credential discovery.

Default repository: the owner's AI-HUB. refresh() resolves main to one commit; fetch() uses that
exact commit even if main advances. This layer never installs, enables, imports or runs a module.
Credentials, if supplied by a native host, stay in the single same-origin HTTP request.
"""
from __future__ import annotations
import dataclasses
import hashlib
import hmac
import http.client
import json
import re
import socket
import ssl
from pathlib import PureWindowsPath
from . import registry

REPOSITORY = "newpc2026val-lgtm/AI-HUB"
HOST = "api.github.com"
BASE = "/repos/" + REPOSITORY
REF = BASE + "/git/ref/heads/main"
JSON_MEDIA = "application/vnd.github+json"
RAW_MEDIA = "application/vnd.github.raw+json"
INDEX_MAX = 64 * 1024
REF_MAX = 8 * 1024
PACKAGE_MAX = registry.LIMIT + 512
INDEX_ROWS = 512
COMMIT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
MODULE = re.compile(r"[a-z][a-z0-9-]{0,22}\.[a-z][a-z0-9-]{0,22}\Z")
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,3})(?:\.(?:0|[1-9][0-9]{0,3})){2}\Z")
HASH = re.compile(r"[0-9a-f]{64}\Z")

class CatalogError(Exception):
    """Short stable UI error code; never includes request/response, URL or credentials."""

def require(ok, code):
    if not ok:
        raise CatalogError(code)

def _matches(x, pattern):
    return isinstance(x, str) and pattern.fullmatch(x) is not None

def _ver(v):
    return tuple(map(int,v.split(".")))

def _credential(s):
    require(s is None or (isinstance(s,str) and 0<len(s)<=1024 and all("!"<=c<="~" for c in s)),
            "invalid-credential")
    return s

def _same_origin_get(path, *, credential, accept, limit):
    # http.client deliberately does not auto-follow redirects or load browser/CLI auth, proxy creds or cookies.
    require(isinstance(path,str) and (path == REF or re.fullmatch(
        re.escape(BASE)+r"/contents/catalog/(?:index\.json|[a-z0-9][a-z0-9.\-]{0,75}\.(?:zip|json))\?ref=(?:[0-9a-f]{40}|[0-9a-f]{64})",path)),
        "invalid-api-path")
    require(accept in (JSON_MEDIA,RAW_MEDIA) and type(limit) is int and 0<limit<=INDEX_MAX, "transport-contract")
    hdr = {"User-Agent":"AI-Sync-Hub/modules", "Accept":accept, "Accept-Encoding":"identity",
           "X-GitHub-Api-Version":"2022-11-28"}
    if _credential(credential) is not None:
        hdr["Authorization"] = "Bearer "+credential
    conn = http.client.HTTPSConnection(HOST,timeout=12,context=ssl.create_default_context())
    try:
        conn.request("GET",path,headers=hdr)
        response=conn.getresponse()
        if response.status != 200:
            if 300<=response.status<400:
                raise CatalogError("redirect-refused")
            if response.status == 429 or (response.status==403 and response.getheader("X-RateLimit-Remaining")=="0"):
                raise CatalogError("rate-limited")
            raise CatalogError({401:"authentication-required",403:"not-authorized",404:"not-found-or-private",
                                409:"empty-or-conflicting-repository"}.get(response.status,"github-unavailable"))
        require(response.getheader("Content-Encoding","identity").lower()=="identity","unexpected-encoding")
        size=response.getheader("Content-Length")
        if size is not None:
            require(len(size)<12 and size.isascii() and size.isdecimal() and int(size)<=limit, "response-too-large")
        raw=response.read(limit+1)
        require(len(raw)<=limit and (size is None or int(size)==len(raw)),"incomplete-or-large-response")
        return raw
    except CatalogError:
        raise
    except (OSError,ssl.SSLError,socket.timeout,http.client.HTTPException,ValueError):
        raise CatalogError("connection-unavailable") from None
    finally:
        conn.close()
        hdr.pop("Authorization",None)

def _parse(raw, limit):
    require(isinstance(raw,bytes) and len(raw)<=limit,"invalid-response-body")
    try:
        return json.loads(raw.decode("utf8"),object_pairs_hook=registry.unique)
    except (UnicodeError, ValueError, RecursionError):
        raise CatalogError("invalid-json") from None

def _safe_name(mid, ver, filename):
    # A fixed historical name for each built-in package; future package filenames are deterministic.
    require(_matches(mid,MODULE) and not PureWindowsPath(mid).is_reserved() and mid.split(".")[0] not in ("core","system"),
            "invalid-module-id")
    require(_matches(ver,VERSION),"invalid-module-version")
    if mid=="demo.pulse" and isinstance(filename,str) and re.fullmatch(r"pulse-(0|[1-9][0-9]{0,2})\.zip",filename):
        return
    expected=(mid[4:] if mid.startswith("hub.") else mid)+"-"+ver+".zip"
    require(filename==expected,"invalid-module-file")

@dataclasses.dataclass(frozen=True)
class Entry:
    id: str
    version: str
    filename: str
    size: int
    sha256: str
    def __post_init__(self):
        _safe_name(self.id,self.version,self.filename)
        require(type(self.size) is int and 0<self.size<=PACKAGE_MAX,"invalid-package-size")
        require(_matches(self.sha256,HASH),"invalid-package-hash")

@dataclasses.dataclass(frozen=True)
class CatalogSnapshot:
    """Metadata only, safe for local persistence. No token, private headers, URLs, or package code."""
    commit: str
    entries: tuple[Entry,...]
    def __post_init__(self):
        require(_matches(self.commit,COMMIT),"invalid-commit")
        require(isinstance(self.entries,tuple) and len(self.entries)<=INDEX_ROWS and
                all(isinstance(e,Entry) for e in self.entries),"invalid-entries")
        require(len({(e.id,e.version) for e in self.entries})==len(self.entries) and
                len({e.filename for e in self.entries})==len(self.entries),"duplicate-entry")
    def get(self, mid, ver):
        for e in self.entries:
            if (e.id,e.version)==(mid,ver):
                return e
        raise CatalogError("package-not-in-snapshot")
    def versions(self, mid):
        return tuple(sorted((e.version for e in self.entries if e.id==mid),key=_ver))
    def changes_from(self, previous):
        """Retired entries are informational: never uninstall or downgrade a user's module."""
        require(isinstance(previous,CatalogSnapshot),"invalid-baseline")
        old={(e.id,e.version):e for e in previous.entries}
        new={(e.id,e.version):e for e in self.entries}
        require(all(old[k]==new[k] for k in old.keys() & new.keys()), "released-package-changed")
        return {"added":tuple(sorted(new.keys()-old.keys())), "retired":tuple(sorted(old.keys()-new.keys()))}

def _snapshot(commit, blob):
    index=_parse(blob,INDEX_MAX)
    require(type(index) is list and len(index)<=INDEX_ROWS,"invalid-index")
    rows=[]
    for i,row in enumerate(index):
        require(type(row) is dict,"invalid-entry")
        if set(row)=={"version","size","sha256"}:
            mid,filename="demo.pulse",f"pulse-{i}.zip"
        else:
            require(set(row)=={"id","file","version","size","sha256"},"invalid-entry")
            mid,filename=row["id"],row["file"]
        rows.append(Entry(mid,row["version"],filename,row["size"],row["sha256"]))
    return CatalogSnapshot(commit,tuple(rows))

class RemoteCatalog:
    """Host-only client. Transport injection is strictly a test hook, never controlled by a module."""
    def __init__(self, *, transport=_same_origin_get, package_format="sources"):
        require(package_format in ("sources","archive"),"transport-contract")
        self._transport=transport
        self._format=package_format  # Native project setting, never selected by a remote manifest.

    def _get(self,path,accept,limit,credential):
        _credential(credential)
        raw=self._transport(path,credential=credential,accept=accept,limit=limit)
        require(type(raw) is bytes and len(raw)<=limit,"invalid-response-body")
        return raw

    def refresh(self,credential=None,*,previous=None):
        """Only an explicit refresh does network I/O. An accessible GitHub account is needed for a private repo."""
        if previous is not None:
            require(isinstance(previous,CatalogSnapshot),"invalid-baseline")
        ref=_parse(self._get(REF,JSON_MEDIA,REF_MAX,credential),REF_MAX)
        require(type(ref) is dict and ref.get("ref")=="refs/heads/main" and type(ref.get("object")) is dict and
                ref["object"].get("type")=="commit" and _matches(ref["object"].get("sha"),COMMIT),"invalid-git-ref")
        commit=ref["object"]["sha"]
        if previous and previous.commit==commit:
            return previous
        snap=_snapshot(commit,self._get(BASE+"/contents/catalog/index.json?ref="+commit,RAW_MEDIA,INDEX_MAX,credential))
        if previous is not None:
            snap.changes_from(previous)
        return snap

    def fetch(self,snapshot,mid,version,credential=None):
        """Return verified canonical module.json bytes. No disk writes, install, enable or external redirects."""
        require(isinstance(snapshot,CatalogSnapshot),"invalid-snapshot")
        pin=snapshot.get(mid,version)
        if self._format=="sources":
            # The owner's private seed is source-only. Repack the byte-exact JSON, not parsed/reformatted JSON.
            pulse=re.fullmatch(r"pulse-(0|[1-9][0-9]{0,2})\.zip",pin.filename) if pin.id=="demo.pulse" else None
            source=("demo-"+str(int(pulse[1])+1)+".json") if pulse else pin.filename[:-4]+".json"
            manifest_raw=self._get(BASE+"/contents/catalog/"+source+"?ref="+snapshot.commit,RAW_MEDIA,registry.LIMIT,credential)
            try: raw=registry.pack(manifest_raw)
            except Exception: raise CatalogError("invalid-module-package") from None
        else:
            raw=self._get(BASE+"/contents/catalog/"+pin.filename+"?ref="+snapshot.commit,RAW_MEDIA,pin.size,credential)
        require(len(raw)==pin.size and hmac.compare_digest(hashlib.sha256(raw).hexdigest(),pin.sha256),"package-integrity")
        try:
            manifest_raw=registry.unpack(raw,pin.sha256)
            m=registry.manifest(manifest_raw)
        except Exception:
            raise CatalogError("invalid-module-package") from None
        require(m["id"]==pin.id and m["version"]==pin.version,"package-identity-mismatch")
        return manifest_raw
