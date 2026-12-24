"""Private draft cache for an explicitly chosen Hub project. No provider or project I/O.

Only this Hub runtime is read/written. Windows DPAPI is used with CurrentUser:
the bundled Python deliberately lacks ctypes, so the fixed system PowerShell helper
accepts only base64 on stdin, exposes no keys/files, and runs in a hidden window.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from core.opencode import EngineError, check
from core.registry import bounded, guard

OPS = {"readDraft", "saveDraft", "dropDraft", "rememberSession"}
_ID = re.compile(r"^[A-Za-z0-9_-]{1,180}$")
_FILE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_MAX_DISK = 3520 * 1024
_PS = (
    "$ErrorActionPreference='Stop';Add-Type -AssemblyName System.Security;"
    "$b=[Convert]::FromBase64String([Console]::In.ReadToEnd());"
    "$r=[Security.Cryptography.ProtectedData]::{method}"
    "($b,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser);"
    "[Console]::Out.Write([Convert]::ToBase64String($r))"
)


def _protect(raw, write):
    check(os.name == "nt" and len(raw) <= _MAX_DISK, "draft-private-storage")
    exe = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        p = subprocess.run(
            [str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
             _PS.format(method="Protect" if write else "Unprotect")],
            input=base64.b64encode(raw), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            check=True, timeout=12, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        result=base64.b64decode(p.stdout,validate=True)
        check(0 < len(result) <= _MAX_DISK, "draft-private-storage")
        return result
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        raise EngineError("draft-private-storage") from None


def _ok_id(v,pattern):
    return isinstance(v,str) and pattern.fullmatch(v) is not None


def _filename(v):
    return (isinstance(v,str) and 0<len(v)<=96 and v.lower().endswith((".txt",".md"))
            and not re.search(r"[/\\:\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]",v))


def _descriptor(value):
    check(isinstance(value,dict) and set(value)=={"id","name","size"},"draft-attachment")
    k,n,z=value["id"],value["name"],value["size"]
    check(_ok_id(k,_FILE) and _filename(n) and type(z) is int and 0<=z<=12000,"draft-attachment")
    return {"id":k,"name":n,"size":z}


def _loc(bridge):
    hashed=hashlib.sha256(os.path.normcase(str(bridge._workspace_path)).encode("utf-8")).hexdigest()
    return guard(bridge.root/"runtime"/"chat-drafts"/(hashed+".bin"))


def _load(bridge):
    path=_loc(bridge)
    cache=getattr(bridge,"_local_draft_cache",None)
    if cache and cache[0]==path: return path,cache[1]
    db={"version":1,"last":None,"rows":{}}
    if path.exists():
        try:
            db=json.loads(_protect(bounded(path,_MAX_DISK),False))
            check(type(db) is dict and db.get("version")==1 and isinstance(db.get("rows"),dict)
                  and len(db["rows"])<=48,"draft-private-storage")
        except (ValueError,TypeError,UnicodeError,KeyError):
            raise EngineError("draft-private-storage") from None
    bridge._local_draft_cache=(path,db)
    return path,db


def _commit(bridge,path,data):
    raw=json.dumps(data,ensure_ascii=False,separators=(",",":")).encode("utf-8")
    check(len(raw)<_MAX_DISK-4096,"draft-storage-full")
    protected=_protect(raw,True)
    guard(path.parent).mkdir(parents=True,exist_ok=True)
    name=None
    try:
        with tempfile.NamedTemporaryFile(dir=guard(path.parent),prefix="draft-",suffix=".tmp",delete=False) as f:
            name=Path(f.name);f.write(protected);f.flush();os.fsync(f.fileno())
        os.replace(guard(name),guard(path))
        bridge._local_draft_cache=(path,data)
    finally:
        if name is not None:
            try: guard(name).unlink(missing_ok=True)
            except OSError: pass


def _home(bridge,event):
    op=event["op"]
    check(set(event)==({"op"} if op=="readHomeDraft" else {"op","text"}),"draft-input")
    path=guard(bridge.root/"runtime/chat-drafts"/"home.bin")
    if op=="readHomeDraft":
        if not path.exists(): return {"text":""}
        try:
            body=json.loads(_protect(bounded(path,24000),False))
            check(type(body) is dict and set(body)=={"version","text"} and body["version"]==1 and
                  type(body["text"]) is str and len(body["text"])<=1600,"draft-private-storage")
            return {"text":body["text"]}
        except (ValueError,TypeError,UnicodeError,KeyError):
            raise EngineError("draft-private-storage") from None
    text=event["text"]
    check(type(text) is str and len(text)<=1600,"draft-input")
    # Preserve a malformed/unreadable existing cache rather than overwrite it.
    old=_home(bridge,{"op":"readHomeDraft"})
    if old["text"]!=text:
        cache=getattr(bridge,"_local_draft_cache",None)
        try: _commit(bridge,path,{"version":1,"text":text})
        finally: bridge._local_draft_cache=cache
    return {"saved":True}


def handle_draft(bridge,event):
    """Called under the Bridge lock. Opaque picker token guards against late cross-workspace writes."""
    op=event.get("op")
    if op in ("readHomeDraft","saveHomeDraft"):
        return _home(bridge,event)
    check(op in OPS and bridge.connected and bridge.engine=="opencode-workspace" and
          bridge._workspace_path is not None and bridge.workspace and
          event.get("workspaceId")==bridge.workspace["id"],"draft-scope")
    path,db=_load(bridge)
    rows=db["rows"]; sid=event.get("sid")
    check(sid is None or (_ok_id(sid,_ID) and sid in bridge.sessions),"draft-session")
    base={"op","workspaceId"}
    if op=="readDraft":
        if sid is None:
            check(set(event)==base,"draft-input")
            return {"selected":db.get("last") if db.get("last") in bridge.sessions else None}
        row=rows.get(sid,{"text":"","files":[],"copies":{}})
        if "fileId" in event:
            check(set(event)==base|{"sid","fileId"} and _ok_id(event["fileId"],_FILE),"draft-input")
            data=row["copies"].get(event["fileId"])
            check(isinstance(data,str),"draft-copy-missing")
            return {"copy64":data}
        check(set(event)==base|{"sid"},"draft-input")
        return {"text":row["text"],"files":[{**f,"stored":f["id"] in row["copies"]} for f in row["files"]]}
    check(sid is not None,"draft-session")
    # Small copy-on-write transaction; a refused/failed DPAPI or disk operation leaves memory and disk unchanged.
    updated=dict(db,rows=dict(rows));nextrows=updated["rows"]
    if op=="rememberSession":
        check(set(event)==base|{"sid"},"draft-input")
        if updated["last"]==sid: return {"saved":True}
        updated["last"]=sid
    elif op=="dropDraft":
        check(set(event)==base|{"sid"},"draft-input")
        nextrows.pop(sid,None)
        if updated["last"]==sid:updated["last"]=None
    elif event.get("kind")=="copy":
        check(set(event)==base|{"sid","kind","fileId","copy64","confirm"} and event["confirm"] is True
              and _ok_id(event["fileId"],_FILE),"draft-input")
        prev=nextrows.get(sid);fid=event["fileId"]
        check(prev and any(f["id"]==fid for f in prev["files"]),"draft-copy-missing")
        copied=event["copy64"]
        check(isinstance(copied,str) and len(copied)<=16000,"draft-copy-size")
        try:
            raw=base64.b64decode(copied,validate=True);body=raw.decode("utf-8")
        except (UnicodeError,ValueError):
            raise EngineError("draft-copy-text") from None
        check(len(raw)<=12000 and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]",body),"draft-copy-text")
        nextrows[sid]=dict(prev,copies={**prev["copies"],fid:copied})
    else:
        check(set(event)==base|{"sid","kind","text","files"} and event["kind"]=="state","draft-input")
        text=event["text"];files=event["files"]
        check(isinstance(text,str) and len(text)<=1600 and isinstance(files,list) and len(files)<=4,"draft-input")
        files=[_descriptor(f) for f in files]
        valid={f["id"] for f in files}
        check(len(valid)==len(files),"draft-attachment")
        prev=rows.get(sid,{"copies":{},"files":[]})
        same={f["id"] for f in files if f in prev["files"]}
        kept={k:v for k,v in prev["copies"].items() if k in same}
        if text or files:
            check(sid in rows or len(rows)<48,"draft-storage-full")
            nextrows[sid]={"text":text,"files":files,"copies":kept}
        else: nextrows.pop(sid,None)
        if nextrows==rows:return {"saved":True}
    _commit(bridge,path,updated)
    return {"saved":True}

