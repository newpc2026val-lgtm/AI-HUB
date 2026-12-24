"""Strict, offline migration of clean, known Hub-owned OpenCode SQLite profiles.
No provider credentials are read, migrated or searched on the computer. Only the
Hub's own already-quiescent generation can be inspected. Unknown formats stop.
"""
from __future__ import annotations
import contextlib
import hashlib
import json
import os
import re
import stat
import tempfile
import time
from pathlib import Path
from . import engine_updates as e

SCHEMA_DIGEST="f43cdc964ea71911710df50152df8ba1d0f45a97526224e24de6084e6c5c85a9"
DB_SUB=Path("XDG_DATA_HOME")/"opencode"/"opencode.db"
CFG="XDG_CONFIG_HOME/opencode/opencode.json"
EXPECTED_CFG={"update":"disable","share":"disabled","mcp":{},"permissions":[{"action":"*","resource":"*","effect":"deny"}]}
# Unknown account formats, active automation or resumable jobs must never be copied into a service probe.
EMPTY=("account","account_state","control_account","credential","env_secret","machine","automation","job","session_inbox","workspace","worktree","event")
# Live user-facing content must survive a trial launch on an independent throwaway generation.
CONTENT=("session_v2","session_message","session_part","session_asset","blob","blob_ref","blob_v2","blob_ref_v2",
         "codemode_repl_blob","codemode_repl_blob_ref","codemode_repl_session","instruction_blob",
         "instruction_entry","instruction_state","artifact","permission")
MAX_DB=512*1024**2
def reject(): raise e.UpdateError("profile-migration-required")
def need(val):
    if not val:reject()

PINNED_SQLITE={"_sqlite3.pyd":(109568,"32522deacceb37f36d31c5697922907be3275ae0ad9fa8386ab0413d8e7032b5"),
               "sqlite3.dll":(1607680,"9445110a4985c8bbfcacedc9211367d80ea82eaa1adb25fd5765e899da63b0c6")}
def sqlite_module(*,bundled_only=False):
    # Inspect before importing an optional native extension. Never activate an ambient
    # installation just because a file with this name was placed on a search path.
    from importlib.util import find_spec
    import sys
    if os.name!="nt":return None
    try:
        spec=find_spec("_sqlite3")
        if spec is None or not spec.origin:return None
        p=e.guard(Path(spec.origin).absolute());folder=p.parent
        runtime=e.guard(Path(sys.executable).absolute().parent)
        tests=Path(__file__).resolve().parents[1]/"tests"
        test_fixture=(not bundled_only and folder.parent==tests and folder.name.startswith("session-sqlite-fixture-")
                      and Path(sys.argv[0]).name=="test_engine_profile.py")
        if p.name.lower()!="_sqlite3.pyd" or (folder!=runtime and not test_fixture):return None
        pair=[e.guard(folder/k) for k in PINNED_SQLITE]
        if not all(f.is_file() for f in pair):return None
        # If the interpreter directory could shadow our test-only sqlite3.dll, require the same bytes.
        shadow=runtime/"sqlite3.dll"
        if folder!=runtime and shadow.exists():pair.append(e.guard(shadow))
        with _readonly_locks(pair):
            for f in pair:
                n,h=PINNED_SQLITE[f.name.lower()]
                if e.file_hash(f,n,n)!=h:return None
            import sqlite3
            return sqlite3 if sqlite3.sqlite_version_info==(3,53,1) else None
    except Exception:return None

def default_for(root):
    if os.name!="nt" or sqlite_module(bundled_only=True) is None:return None
    from .opencode import SignedOfflineRuntime
    check=getattr(SignedOfflineRuntime,"probe_migrated_profile",None)
    return HubProfileMigration(Path(root)/"runtime"/"engines"/"managed",check) if callable(check) else None

def _inventory(base):
    base=e.guard(base); need(base.is_dir())
    db=e.guard(base/DB_SUB);need(db.is_file() and 0<db.stat().st_size<=MAX_DB)
    maxitems=2048;n=0
    for parent,dirs,files in os.walk(base,followlinks=False):
        for name in dirs+files:
            n+=1;need(n<=maxitems)
            p=e.guard(Path(parent)/name)
            if p.is_dir():continue
            rel=p.relative_to(base).as_posix()
            if rel==CFG:
                need(p.stat().st_size<=1024)
                with p.open("rb") as fp:need(e.read_json(fp.read(1025))==EXPECTED_CFG)
            elif rel in (DB_SUB.as_posix(),DB_SUB.as_posix()+"-wal",DB_SUB.as_posix()+"-shm"):
                need(p.stat().st_size<=MAX_DB)
            elif re.fullmatch(r"TEMP/\.bun-[a-zA-Z0-9-]+\.dll",rel):pass
            elif re.fullmatch(r"XDG_DATA_HOME/opencode/log/[a-zA-Z0-9._-]+\.log",rel):pass
            else:reject() # includes auth.json, project config, custom commands, unknown loose attachments
    side=[p for p in (db,Path(str(db)+"-wal"),Path(str(db)+"-shm")) if p.is_file()]
    need(len(side) in (1,3) or side[-1].name.endswith("-shm"))
    return db,side

@contextlib.contextmanager
def _readonly_locks(paths):
    need(os.name=="nt")
    import _winapi
    handles=[]
    try:
        for p in paths:
            e.guard(p)
            handles.append(_winapi.CreateFile(str(p),0x80000000,1,0,3,0x80,0))
        yield
    finally:
        for h in reversed(handles):_winapi.CloseHandle(h)

def _access(con):
    schema=con.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name").fetchall()
    need(hashlib.sha256(repr(schema).encode()).hexdigest()==SCHEMA_DIGEST)
    # Explicitly count existence, never fetch or inspect a credential value.
    for t in EMPTY:need(con.execute("SELECT EXISTS(SELECT 1 FROM "+t+")").fetchone()==(0,))
    need(con.execute("SELECT EXISTS(SELECT 1 FROM kv WHERE key != 'project.icon.discovery_version')").fetchone()==(0,))
    need(con.execute("SELECT EXISTS(SELECT 1 FROM space WHERE space != '' OR key != 'epoch')").fetchone()==(0,))
    need(con.execute("SELECT EXISTS(SELECT 1 FROM session_v2 WHERE time_busy IS NOT NULL AND time_idle IS NULL)").fetchone()==(0,))
    need(con.execute("PRAGMA integrity_check(1)").fetchall()==[("ok",)])
    need(con.execute("PRAGMA foreign_key_check").fetchone() is None)

def _digest(con):
    h=hashlib.sha256()
    for t in CONTENT:
        cols=con.execute("PRAGMA table_info("+t+")").fetchall()
        primary=[r[1] for r in sorted(cols,key=lambda r:r[5]) if r[5]]
        need(primary)
        h.update(t.encode()+b"\x00")
        q='SELECT * FROM "'+t+'" ORDER BY '+",".join('"'+k+'"' for k in primary)
        for row in con.execute(q):
            h.update(b"R")
            for val in row:
                if val is None: h.update(b"N"); continue
                if isinstance(val,bytes):kind=b"B";raw=val
                elif isinstance(val,str):kind=b"T";raw=val.encode()
                elif isinstance(val,int):kind=b"I";raw=str(val).encode()
                elif isinstance(val,float):kind=b"F";raw=val.hex().encode()
                else:reject()
                h.update(kind+len(raw).to_bytes(8,"big"));h.update(raw)
    return h.digest()

@contextlib.contextmanager
def _db(raw):
    sqlite=sqlite_module();need(sqlite is not None)
    conn=sqlite.connect(e.guard(raw).as_uri()+"?mode=ro&cache=private",uri=True,timeout=0,isolation_level=None)
    try:
        conn.setlimit(sqlite.SQLITE_LIMIT_LENGTH,32*1024**2)
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("PRAGMA temp_store=MEMORY")
        end=time.monotonic()+60
        conn.set_progress_handler(lambda: 1 if time.monotonic()>end else 0,15000)
        yield conn
    finally:conn.close()

def _export(source,target):
    need(not e.guard(target).exists());db,side=_inventory(source)
    with _readonly_locks(side):
        with _db(db) as con:
            _access(con); witness=_digest(con)
            # SQLite reads the committed WAL as part of the snapshot. VACUUM INTO writes live rows
            # only; unlike a binary database copy it does not retain deleted pages or credential remnants.
            con.execute("VACUUM INTO ?",(str(target),))
    with _db(target) as check:
        _access(check);need(_digest(check)==witness)
    return witness

def _copy_clean(src,target):
    # The compacted database was already proven free of active credential/automation rows.
    need(not e.guard(target).exists())
    n=e.guard(src).stat().st_size;need(0<n<=MAX_DB)
    with src.open("rb") as a,target.open("xb") as b:h=e.stream(a,b,n,MAX_DB)
    need(e.file_hash(target,n,MAX_DB)==h)

class HubProfileMigration:
    def __init__(self,managed,probe):self.managed=e.guard(Path(managed));self.probe=probe
    def __call__(self,source,dest,old,new):
        try:return self._run(Path(source),Path(dest),old,new)
        except Exception:
            # Do not expose DB content, file names, account data or OS errors to the UI.
            raise e.UpdateError("profile-migration-required") from None
    def _run(self,source,dest,old,new):
        u=e.version(old);v=e.version(new)
        need(u[:2]==(2,6) and v>=u and v[0]==u[0] and sqlite_module() is not None and callable(self.probe))
        root=self.managed;source=e.guard(source);dest=e.guard(dest)
        baseinit=source==root.parent/"hub-workspace-profile"
        if baseinit:
            need(old==new and dest.name=="hub-workspace-profile")
            target=dest
        else:
            need(source.parent==root/"profiles" and e.GEN.fullmatch(source.name) and
                 set(p.name for p in source.iterdir())=={"hub-workspace-profile"} and dest.name=="profile")
            source=e.guard(source/"hub-workspace-profile");target=e.guard(dest/"hub-workspace-profile")
        need(target.parent.name=="profile" and target.parent.parent.parent==root/"scratch" and
             target.parent.parent.name.startswith("migration-") and
             (not target.exists() or (target.is_dir() and next(target.iterdir(),None) is None)))
        if not target.exists():target.mkdir()
        target_db=e.guard(target/DB_SUB);target_db.parent.mkdir(parents=True)
        need(not target_db.exists())
        # Use the actual version-selected signed engine against a DISPOSABLE second copy. Its
        # first launch can update its own DB/cache; it cannot mutate the snapshot intended for activation.
        with tempfile.TemporaryDirectory(dir=e.guard(root/"scratch"),prefix="migration-") as tmp:
            probe_base=e.guard(Path(tmp)/"profile"/"hub-workspace-profile");q=e.guard(probe_base/DB_SUB)
            q.parent.mkdir(parents=True)
            compact=e.guard(Path(tmp)/"validated.db");witness=_export(source,compact);_copy_clean(compact,q)
            exe=e.guard(root/"slots"/new/"opencode.exe")
            need(self.probe(exe,probe_base,new) is True)
            db,side=_inventory(probe_base)
            with _readonly_locks(side),_db(db) as con:
                _access(con);need(_digest(con)==witness)
            # Publish into the otherwise empty, not-yet-selected destination only after all checks.
            try:_copy_clean(compact,target_db)
            except Exception:
                e.guard(target_db).unlink(missing_ok=True);raise
        return True

